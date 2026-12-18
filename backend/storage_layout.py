"""Prepare six-divider rows while preserving existing card identities."""
import copy
import hashlib
import io
import os
from pathlib import Path
from uuid import uuid4

from openpyxl import load_workbook
from openpyxl.formula.translate import Translator
from openpyxl.worksheet.cell_range import CellRange

from .inventory_tracker import TrackerError, snapshot


def prepare_layout(path, root, config):
    path, root = Path(path), Path(root)
    lock = Path(str(path) + '.draft-lister.lock')
    temporary = path.with_name('.draft-lister-layout-' + uuid4().hex + '.xlsx')
    descriptor = None
    workbook = None
    try:
        try:
            descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise TrackerError('Tracker sync is already running. Retry layout setup later.') from None
        original = path.read_bytes()
        digest = hashlib.sha256(original).hexdigest()
        before = snapshot(path)
        box = config.get('physical_box', 'B01')
        rows, capacity = config['physical_rows'], config['dividers_per_row_capacity']
        desired = [f'{box}-R{row}-D{divider:02}' for row in range(1,rows+1) for divider in range(1,capacity+1)]
        removed = [section for section in before['sections'] if section.startswith(box+'-') and section not in desired]
        if any(sku.rsplit('-',1)[0] in removed for sku in before['records']):
            raise TrackerError('A removed planned section already has assigned cards. Existing SKUs were not changed.')
        workbook = load_workbook(io.BytesIO(original), rich_text=True, keep_links=True)
        sheet = workbook['Storage']
        tables = [sheet.tables[name] for name in sheet.tables if sheet.tables[name].ref.startswith('B8:')]
        if len(tables) != 1:
            raise TrackerError('Storage table layout changed; original left untouched.')
        table = tables[0]
        old_end = CellRange(table.ref).max_row
        originals = {}
        for row in range(9,old_end+1):
            name = sheet.cell(row,2).value
            if name:
                originals[name] = (row, [copy.copy(sheet.cell(row,col)) for col in range(2,12)], copy.copy(sheet.row_dimensions[row]))
        others = [name for name in originals if not name.startswith(box+'-')]
        names = desired + others
        if len(names) != len(set(names)):
            raise TrackerError('Storage sections are duplicated; original left untouched.')
        new_end = 8 + len(names)
        delta = new_end - old_end
        if delta < 0:
            raise TrackerError('Shrinking the prepared storage table is not supported.')
        if delta:
            last = sheet.max_row
            dimensions = {r:copy.copy(sheet.row_dimensions[r]) for r in range(old_end+1,last+1)}
            sheet.move_range(f'B{old_end+1}:K{last}', rows=delta, translate=True)
            for row, dimension in dimensions.items():
                dimension.index = row + delta
                sheet.row_dimensions[row+delta] = dimension
        template_name = next(name for name in originals if name.startswith(box+'-'))
        for row,name in enumerate(names,9):
            source_row, cells, dimension = originals.get(name, originals[template_name])
            dimension = copy.copy(dimension); dimension.index = row
            sheet.row_dimensions[row] = dimension
            for col, source in enumerate(cells,2):
                target = sheet.cell(row,col)
                target._style = copy.copy(source._style)
                target.alignment = copy.copy(source.alignment)
                target.protection = copy.copy(source.protection)
                value = source.value
                if source.data_type == 'f':
                    value = Translator(value,origin=source.coordinate).translate_formula(target.coordinate)
                target.value = value
            sheet.cell(row,2,name)
            if name not in originals:
                sheet.cell(row,3,25)
        table.ref = f'B8:K{new_end}'
        if table.autoFilter:
            table.autoFilter.ref = table.ref
        def expanded(ranges):
            result=[]
            for part in str(ranges).split():
                area=CellRange(part)
                if area.min_row>=9 and area.max_row==old_end:
                    area.max_row=new_end
                result.append(str(area))
            return ' '.join(result)
        for rule in sheet.data_validations.dataValidation:
            rule.sqref=expanded(rule.sqref)
        rules=[(str(item.sqref),[copy.copy(rule) for rule in sheet.conditional_formatting[item]]) for item in sheet.conditional_formatting]
        for ranges,_ in rules:
            del sheet.conditional_formatting[ranges]
        for ranges,items in rules:
            for rule in items:
                sheet.conditional_formatting.add(expanded(ranges),rule)
        for ws in workbook:
            for row in ws:
                for cell in row:
                    if cell.data_type=='f':
                        for prefix in ('Storage!', "'Storage'!"):
                            cell.value=cell.value.replace(f'{prefix}$B$9:$B${old_end}',f'{prefix}$B$9:$B${new_end}')
        installed=config['installed_sections']
        counts=[sum(section.startswith(f'{box}-R{row}-') for section in installed) for row in range(1,rows+1)]
        sheet['B5']=f'{box}: {rows} rows; up to {capacity} dividers per row; 25 raw cards per divider.'
        for row in range(new_end+1,sheet.max_row+1):
            cell=sheet.cell(row,2)
            if isinstance(cell.value,str) and '16 planned sections' in cell.value:
                cell.value='Only confirmed installed dividers are assigned by the app. Other sections are future plans.'
        if 'How to use' in workbook:
            workbook['How to use']['C17']=f'{box} has {rows} rows, with space for {capacity} dividers each. Installed dividers by row: '+', '.join(str(n) for n in counts)+'. Confirm each new physical divider in the app before using its SKUs.'
            workbook['How to use']['C15']='Storage includes planned sections. The app allocates only confirmed installed dividers. Add another box only after confirming its physical layout.'
        workbook.calculation.calcMode='auto';workbook.calculation.fullCalcOnLoad=True;workbook.calculation.forceFullCalc=True
        backups=root/'tracker-backups';backups.mkdir(parents=True,exist_ok=True)
        backup=backups/('layout-'+uuid4().hex+'.xlsx')
        with backup.open('xb') as output:
            output.write(original);output.flush();os.fsync(output.fileno())
        workbook.save(temporary);workbook.close();workbook=None
        after=snapshot(temporary)
        if set(after['records']) != set(before['records']):
            raise TrackerError('A card SKU changed during layout setup. Original left untouched.')
        for sku,record in before['records'].items():
            for col in ('B','C','D','E','H','I','J','K','L'):
                actual, expected=after['records'][sku].get(col,''),record.get(col,'')
                equal=float(actual or 0)==float(expected or 0) if col=='I' else actual==expected
                if not equal:
                    raise TrackerError('Card data changed during layout setup. Original left untouched.')
        if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise TrackerError('The tracker changed during layout setup. Retry.')
        os.replace(temporary,path)
        return str(backup)
    except PermissionError as exc:
        raise TrackerError('Close the tracker on both PCs before updating its storage layout.') from exc
    finally:
        if workbook:workbook.close()
        temporary.unlink(missing_ok=True)
        if descriptor is not None:
            os.close(descriptor);lock.unlink(missing_ok=True)
