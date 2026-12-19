"""Manual stock management backed by the existing inventory workbook."""
import hashlib
import io
import os
import re
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.utils.datetime import from_excel

from .inventory_tracker import TrackerError, snapshot


def sold_date(value):
    if not value:
        return ''
    try:
        return from_excel(float(value)).date().isoformat()
    except (ValueError, TypeError, OverflowError, AttributeError):
        return str(value)[:10]


def rows(book):
    result = []
    for sku, record in book['records'].items():
        match = re.fullmatch(r'B(\d+)-R(\d+)-D(\d+)-(\d+)', sku)
        location = (f'Box {int(match[1])} · Row {int(match[2])} · Divider {int(match[3])} · Slot {int(match[4])}'
                    if match else 'Graded storage '+sku.rsplit('-',1)[0]+' · Slot '+sku.rsplit('-',1)[-1])
        result.append(dict(sku=sku,title=record.get('C',''),filing=record.get('D',''),status=record.get('E',''),
                           item_number=record.get('H',''),listed_price=record.get('I',''),sold_date=sold_date(record.get('J','')),
                           notes=record.get('K',''),sku_status=record.get('L',''),location=location))
    return result


def update(path, root, sku, expected, changes):
    path = Path(path)
    lock = Path(str(path)+'.draft-lister.lock')
    temporary = path.with_name('.draft-lister-stock-'+uuid4().hex+'.xlsx')
    handle = workbook = verified = None
    try:
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise TrackerError('Tracker update is already running. Try again later.') from None
        original = path.read_bytes()
        if hashlib.sha256(original).hexdigest()!=expected:
            raise TrackerError('Inventory changed on another screen or in Excel. Refresh before saving.')
        book = snapshot(path)
        if sku not in book['records']:
            raise TrackerError('Storage SKU not found. Refresh inventory.')
        with ZipFile(io.BytesIO(original)) as package:
            if any(n.startswith(('xl/slicer','xl/activeX','xl/pivot','customXml/','xl/vbaProject','xl/connections')) for n in package.namelist()):
                raise TrackerError('Workbook has unsupported Excel features. No changes saved.')
        workbook = load_workbook(io.BytesIO(original), keep_links=True, rich_text=True)
        sheet = workbook['Inventory']
        if sheet.protection.sheet:
            raise TrackerError('Inventory sheet is protected. No changes saved.')
        row = book['records'][sku]['row']
        mapping = {'filing':4,'status':5,'item_number':8,'listed_price':9,'sold_date':10,'sku_status':12}
        allowed = {('Inventory',row,mapping[k]) for k in changes}
        before = {(s.title,c.row,c.column):c.value for s in workbook for line in s for c in line
                  if c.value is not None and (s.title,c.row,c.column) not in allowed}
        layout = {s.title:(s.freeze_panes,str(s.merged_cells),{n:s.tables[n].ref for n in s.tables}) for s in workbook}
        for key,value in changes.items():
            cell = sheet.cell(row,mapping[key])
            if key=='sold_date':
                cell.value = datetime.fromisoformat(value) if value else None
                if value: cell.number_format='yyyy-mm-dd'
            elif key=='listed_price':cell.value=float(value) if value is not None else None
            else:
                cell.value=str(value);cell.data_type='s'
        workbook.calculation.calcMode='auto';workbook.calculation.fullCalcOnLoad=True;workbook.calculation.forceFullCalc=True
        backups=Path(root)/'tracker-backups';backups.mkdir(exist_ok=True)
        backup=backups/('stock-'+uuid4().hex+'.xlsx')
        with backup.open('xb') as output:output.write(original);output.flush();os.fsync(output.fileno())
        workbook.save(temporary);workbook.close();workbook=None
        verified=load_workbook(temporary,keep_links=True,rich_text=True)
        for (name,r,c),value in before.items():
            if verified[name].cell(r,c).value!=value:raise TrackerError('Unrelated inventory changed. Original left untouched.')
        for name,expected_layout in layout.items():
            s=verified[name]
            if (s.freeze_panes,str(s.merged_cells),{n:s.tables[n].ref for n in s.tables})!=expected_layout:
                raise TrackerError('Workbook layout changed. Original left untouched.')
        for key,value in changes.items():
            actual=verified['Inventory'].cell(row,mapping[key]).value
            expected_value=datetime.fromisoformat(value) if key=='sold_date' and value else (None if key=='sold_date' else float(value) if key=='listed_price' and value is not None else value)
            if actual!=expected_value and not (actual is None and expected_value==''):
                raise TrackerError('Stock update could not be verified. Original left untouched.')
        verified.close();verified=None
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:
            raise TrackerError('Workbook changed while saving. Refresh and retry.')
        with temporary.open('r+b') as output:os.fsync(output.fileno())
        os.replace(temporary,path)
        return str(backup)
    except PermissionError as exc:
        raise TrackerError('Close the tracker in Excel on both PCs and check NAS access before saving.') from exc
    finally:
        if workbook:workbook.close()
        if verified:verified.close()
        temporary.unlink(missing_ok=True)
        if handle is not None:os.close(handle);lock.unlink(missing_ok=True)
