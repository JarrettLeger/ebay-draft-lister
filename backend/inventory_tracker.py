"""Storage SKU allocation and format-preserving XLSX updates for the existing tracker."""
import hashlib
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile
from uuid import uuid4

NS = {'s': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
DEFAULT_PATH = r'Z:\Match Day Cards\Inventory\Matchdaycards-Inventory-Tracker.xlsx'
DEFAULT_SECTION = 'B01-R3-D04'
SECTION = re.compile(r'^B\d{2}-R\d+-D\d{2}$')
MARKER = re.compile(r'Draft Lister: ([0-9a-f]{32})')


class TrackerError(ValueError):
    pass


def snapshot(path):
    """Read values without changing the workbook. Saving uses a staged, verified XLSX update."""
    path = Path(path)
    try:
        raw = path.read_bytes()
        import io
        with ZipFile(io.BytesIO(raw)) as package:
            strings = []
            if 'xl/sharedStrings.xml' in package.namelist():
                strings = [''.join(t.text or '' for t in item.findall('.//s:t', NS))
                           for item in ET.fromstring(package.read('xl/sharedStrings.xml'))]
            relationships = {item.attrib['Id']: item.attrib['Target'] for item in ET.fromstring(package.read('xl/_rels/workbook.xml.rels'))}
            sheets = {}
            for sheet in ET.fromstring(package.read('xl/workbook.xml')).find('s:sheets', NS):
                target = relationships[sheet.attrib['{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id']]
                target = target.lstrip('/') if target.startswith('/') else 'xl/' + target
                data = {}
                for row in ET.fromstring(package.read(target)).findall('s:sheetData/s:row', NS):
                    cells = {}
                    for cell in row.findall('s:c', NS):
                        value = cell.find('s:v', NS)
                        value = value.text if value is not None else ''.join(t.text or '' for t in cell.findall('.//s:t', NS))
                        if cell.attrib.get('t') == 's' and value is not None:
                            value = strings[int(value)]
                        cells[re.sub(r'\d+', '', cell.attrib['r'])] = value or ''
                    data[int(row.attrib['r'])] = cells
                sheets[sheet.attrib['name']] = data
        inv, storage = sheets['Inventory'], sheets['Storage']
        expected = {'B': 'SKU', 'C': 'Card / listing title', 'D': 'Filing', 'E': 'Listing', 'K': 'Notes', 'L': 'eBay SKU status'}
        if any(inv.get(8, {}).get(col) != value for col, value in expected.items()):
            raise TrackerError('Tracker columns changed. Check the Inventory headers before syncing.')
        records, owners = {}, {}
        for row, cells in inv.items():
            sku = cells.get('B', '').strip()
            if row < 9 or not sku:
                continue
            if sku in records:
                raise TrackerError('Duplicate SKU in tracker: ' + sku)
            records[sku] = {'row': row, **cells}
            marker = MARKER.search(cells.get('K', ''))
            if marker:
                ident = marker.group(1)
                if ident in owners:
                    raise TrackerError('A Draft Lister card appears twice in the tracker.')
                owners[ident] = sku
        sections = []
        for row, cells in sorted(storage.items()):
            name = cells.get('B', '')
            if row >= 9 and SECTION.fullmatch(name):
                if float(cells.get('C') or 0) != 25:
                    raise TrackerError('Each raw-card divider must have capacity 25: ' + name)
                sections.append(name)
        if not sections or len(sections) != len(set(sections)):
            raise TrackerError('Storage sections are missing or duplicated.')
        for sku in records:
            if sku.startswith('B'):
                match = re.fullmatch(r'(B\d{2}-R\d+-D\d{2})-(\d{3})', sku)
                if not match or match[1] not in sections or not 1 <= int(match[2]) <= 25:
                    raise TrackerError('Tracker contains an invalid raw-card storage SKU: ' + sku)
        blanks = [row for row in range(9, 1009) if not inv.get(row, {}).get('B') and not any(inv.get(row, {}).get(col) for col in ('C', 'D', 'E', 'H', 'I', 'J', 'K', 'L'))]
        graded_sections = [cells['B'] for row,cells in sorted(storage.items()) if row>=9 and re.fullmatch(r'G\d{2}',cells.get('B',''))]
        return dict(path=str(path), digest=hashlib.sha256(raw).hexdigest(), records=records,
                    owners=owners, sections=sections, graded_sections=graded_sections, blanks=blanks)
    except TrackerError:
        raise
    except Exception as exc:
        raise TrackerError('Cannot read the inventory tracker. Check the Z: drive and workbook path.') from exc


def allocate(cards, book, reserved, start_section, graded_section=''):
    if start_section not in book['sections']:
        raise TrackerError('Starting divider is not in the tracker Storage sheet.')
    used = set(book['records']) | {row['sku'] for row in reserved.values()}
    available = (f'{section}-{slot:03}' for section in book['sections'][book['sections'].index(start_section):]
                 for slot in range(1, 26) if f'{section}-{slot:03}' not in used)
    result = {}
    graded_slots = [int(s.rsplit('-',1)[1]) for s in used if graded_section and re.fullmatch(re.escape(graded_section)+r'-\d{3}',s)]
    graded_available = iter(range(max(graded_slots,default=0)+1,1000))
    for card in cards:
        ident = card['id']
        prior = reserved.get(ident)
        if prior:
            sku = prior['sku']
            if book['owners'].get(ident, sku) != sku:
                raise TrackerError('Stored SKU differs from the workbook for this card. Resolve it before export.')
        elif ident in book['owners']:
            sku = book['owners'][ident]
        else:
            if card.get('listing',{}).get('is_graded'):
                if not graded_section or graded_section not in book.get('graded_sections',[]):
                    raise TrackerError('Choose an existing graded storage section in Storage & SKUs before exporting PSA slabs.')
                slot = next(graded_available,None)
                if slot is None:raise TrackerError('Graded SKU numbering is full. Configure another physical graded section.')
                sku = f'{graded_section}-{slot:03}'
            else:
                sku = next(available, None)
            if not sku:
                if book.get('installed_only'):
                    raise TrackerError('No installed divider slots remain from the chosen starting point. Add and configure a physical divider before exporting new cards.')
                raise TrackerError('All prepared storage dividers are assigned. Add storage before exporting.')
        existing = book['records'].get(sku)
        if 'listing' in card and bool(card['listing'].get('is_graded')) != sku.startswith('G'):
            raise TrackerError('This permanent SKU uses a different storage type. Resolve the raw/graded storage location before exporting; it will not be renumbered automatically.')
        if existing and book['owners'].get(ident) != sku:
            raise TrackerError('Reserved SKU is already used by another tracker item: ' + sku)
        section, slot = sku.rsplit('-', 1)
        result[ident] = dict(prior or {}, card_id=ident, sku=sku, section=section, slot=int(slot),
                            legacy_label=(prior or {}).get('legacy_label', ident if card.get('last_export_id') else ''),
                            assigned_at=(prior or {}).get('assigned_at', datetime.now(timezone.utc).isoformat()))
    return result


def write_workbook(payload, root):
    """Update only mapped inputs, staging and checking the result before replacement."""
    import io
    from openpyxl import load_workbook
    path = Path(payload['workbook'])
    lock_path = Path(str(path) + '.draft-lister.lock')
    temporary = path.with_name('.draft-lister-' + uuid4().hex + '.xlsx')
    handle = None
    workbook = verified = None
    try:
        try:
            handle = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise TrackerError('Tracker sync is already running, or a previous sync lock needs checking.') from None
        os.write(handle, json.dumps({'pid': os.getpid(), 'job': temporary.name}).encode())
        original = path.read_bytes()
        if hashlib.sha256(original).hexdigest() != payload['expected_hash']:
            raise TrackerError('The tracker changed. Retry to read its latest rows before exporting.')
        with ZipFile(io.BytesIO(original)) as package:
            unsupported = ('xl/slicer', 'xl/activeX', 'xl/pivot', 'customXml/', 'xl/vbaProject', 'xl/connections')
            if any(name.startswith(unsupported) for name in package.namelist()):
                raise TrackerError('This tracker contains unsupported Excel features. No changes saved.')
        workbook = load_workbook(io.BytesIO(original), keep_links=True, rich_text=True)
        sheet = workbook['Inventory']
        if sheet.protection.sheet:
            raise TrackerError('The Inventory sheet is protected. No changes saved.')
        allowed = set()
        for entry in payload['rows']:
            row = entry['row']
            if not 9 <= row <= 1008:
                raise TrackerError('No prepared inventory rows remain.')
            if entry['new']:
                if any(sheet.cell(row, col).value not in (None, '') for col in (2,3,4,5,8,9,10,11,12)):
                    raise TrackerError('An inventory row is no longer empty. Retry sync.')
                for col in (6,7,13):
                    if not str(sheet.cell(row,col).value or '').startswith('='):
                        raise TrackerError('A prepared tracker formula is missing. No changes saved.')
                allowed.update(('Inventory', row, col) for col in (2,3,4,5,6,9,11,12,13))
            else:
                if sheet.cell(row,2).value != entry['sku'] or ('Draft Lister: ' + entry['card_id']) not in str(sheet.cell(row,11).value):
                    raise TrackerError('The assigned SKU belongs to a different tracker record.')
                if sheet.cell(row,5).value == 'Draft':
                    allowed.update(('Inventory', row, col) for col in (3,9))
        before = {(s.title,c.row,c.column): c.value for s in workbook for row in s for c in row
                  if c.value is not None and (s.title,c.row,c.column) not in allowed}
        layout = {s.title: (s.freeze_panes, str(s.merged_cells), {name:s.tables[name].ref for name in s.tables}) for s in workbook}
        validations = [dv for dv in sheet.data_validations.dataValidation if 'E9' in dv]
        if len(validations) != 1 or validations[0].type != 'list':
            raise TrackerError('Listing status dropdown changed. No changes saved.')
        validation = validations[0]
        choices = (validation.formula1 or '').strip('"')
        if choices.startswith('='):
            raise TrackerError('Listing status uses an unsupported external list. No changes saved.')
        if 'Draft' not in choices.split(','):
            validation.formula1 = '"Draft,' + choices + '"'
        def text(row, column, value):
            cell = sheet.cell(row,column)
            cell.value = str(value)
            cell.data_type = 's'  # Entered text can never become an Excel formula.
        for entry in payload['rows']:
            row = entry['row']
            if entry['new']:
                formula_f, formula_m = sheet.cell(row,6).value, sheet.cell(row,13).value
                token = f'IF(H{row}="","Missing eBay item number",'
                if token not in formula_m:
                    raise TrackerError('Tracker record-check formula changed. No changes saved.')
                text(row,2,entry['sku']); text(row,3,entry['title'])
                text(row,4,'To file'); text(row,5,'Draft'); text(row,12,'Needs update')
                notes = 'Draft Lister: ' + entry['card_id'] + '. Draft exported; verify eBay Custom label before marking Saved.'
                if entry.get('legacy_label'):
                    notes += ' Previous Custom label: ' + entry['legacy_label'] + '.'
                text(row,11,notes)
                sheet.cell(row,6).value = f'=IF(AND(B{row}<>"",E{row}="Draft"),IF(D{row}="To file","Label and file; finish draft","Finish draft in eBay"),{formula_f[1:]})'
                sheet.cell(row,13).value = formula_m.replace(token, f'IF(E{row}="Draft","Draft - verify eBay SKU",' + token, 1) + ')'
            elif sheet.cell(row,5).value == 'Draft':
                text(row,3,entry['title'])
            if entry.get('price') is not None and sheet.cell(row,5).value == 'Draft':
                sheet.cell(row,9).value = float(entry['price'])
        workbook.calculation.calcMode = 'auto'
        workbook.calculation.fullCalcOnLoad = True
        workbook.calculation.forceFullCalc = True
        backup = Path(payload['backup'])
        with backup.open('xb') as output:
            output.write(original); output.flush(); os.fsync(output.fileno())
        workbook.save(temporary)
        workbook.close(); workbook = None
        verified = load_workbook(temporary, keep_links=True, rich_text=True)
        for (name,row,col), value in before.items():
            if verified[name].cell(row,col).value != value:
                raise TrackerError('An unrelated workbook cell changed; original tracker left untouched.')
        for name, expected in layout.items():
            s = verified[name]
            if (s.freeze_panes,str(s.merged_cells),{n:s.tables[n].ref for n in s.tables}) != expected:
                raise TrackerError('Workbook layout changed; original tracker left untouched.')
        verified.close(); verified = None
        saved = snapshot(temporary)
        if any(saved['owners'].get(row['card_id']) != row['sku'] for row in payload['rows']):
            raise TrackerError('Tracker SKU verification failed; original left untouched.')
        with temporary.open('r+b') as output:
            os.fsync(output.fileno())
        if hashlib.sha256(path.read_bytes()).hexdigest() != payload['expected_hash']:
            raise TrackerError('The tracker changed while preparing the update. Retry sync.')
        os.replace(temporary, path)
        return dict(ok=True, updated=len(payload['rows']), backup=str(backup))
    except TrackerError:
        raise
    except PermissionError as exc:
        raise TrackerError('Cannot save the tracker. Close it on both PCs and check the Z: drive permissions. No photos were moved.') from exc
    except Exception as exc:
        raise TrackerError('Could not save and verify the tracker. Original photos were not moved; check the drive and retry.') from exc
    finally:
        if workbook is not None: workbook.close()
        if verified is not None: verified.close()
        temporary.unlink(missing_ok=True)
        if handle is not None:
            os.close(handle)
            lock_path.unlink(missing_ok=True)


class InventoryTracker:
    def __init__(self, root, connect):
        self.root, self.connect = Path(root), connect
        self.path = self.root / 'inventory-tracker.json'
        self.config = json.loads(self.path.read_text('utf-8')) if self.path.exists() else dict(enabled=False, workbook=DEFAULT_PATH, start_section=DEFAULT_SECTION)
        with connect() as conn:
            conn.execute('CREATE TABLE IF NOT EXISTS storage_assignments (card_id TEXT PRIMARY KEY, sku TEXT UNIQUE NOT NULL, payload TEXT NOT NULL)')

    def assignments(self):
        with self.connect() as conn:
            return {row[0]: json.loads(row[1]) for row in conn.execute('SELECT card_id,payload FROM storage_assignments')}

    def assignment(self, ident):
        with self.connect() as conn:
            row = conn.execute('SELECT payload FROM storage_assignments WHERE card_id=?', (ident,)).fetchone()
        return json.loads(row[0]) if row else None

    def configure(self, enabled, workbook, start_section, graded_section=None):
        existing = self.assignments()
        if existing and str(Path(workbook).resolve()).casefold() != str(Path(self.config['workbook']).resolve()).casefold():
            raise TrackerError('This inventory already has assigned SKUs. Keep its existing tracker workbook.')
        if enabled:
            book = snapshot(workbook)
            if start_section not in book['sections']:
                raise TrackerError('Choose a starting divider from the tracker Storage sheet.')
            if self.config.get('installed_sections') and start_section not in self.config['installed_sections']:
                raise TrackerError('Choose an installed starting divider. Planned sections are not physical storage yet.')
            if graded_section and graded_section not in book.get('graded_sections',[]):
                raise TrackerError('Choose a graded section already present in the Storage sheet.')
        config = dict(self.config, enabled=enabled, workbook=workbook, start_section=start_section)
        if graded_section is not None:config['graded_section']=graded_section
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(config), encoding='utf-8')
        temporary.replace(self.path)
        self.config = config

    def allocation_book(self, book):
        installed = self.config.get('installed_sections')
        if installed is None:
            return book
        if not installed or len(installed) != len(set(installed)) or any(section not in book['sections'] for section in installed):
            raise TrackerError('Installed storage sections do not match the workbook. Check the physical layout.')
        order = self.config.get('allocation_sections') or [section for section in book['sections'] if section in installed]
        if len(order) != len(set(order)) or any(section not in installed for section in order):
            raise TrackerError('Allocation order contains an uninstalled divider. Check the physical layout.')
        return dict(book, sections=order, installed_only=True)

    def install_next_divider(self):
        from .storage_layout import prepare_layout
        if not self.config['enabled']:
            raise TrackerError('Connect the tracker before adding a physical divider.')
        config = dict(self.config)
        rows, capacity = config.get('physical_rows'), config.get('dividers_per_row_capacity')
        if not rows or not capacity:
            raise TrackerError('Confirm the box layout before adding dividers.')
        box = config.get('physical_box', 'B01')
        installed = list(config.get('installed_sections') or [])
        order = [f'{box}-R{row}-D{divider:02}' for row in range(1,rows+1) for divider in range(1,capacity+1)]
        target = next((section for section in order if section not in installed), None)
        if not target:
            raise TrackerError('All dividers in this box are already installed. Configure the next physical box first.')
        installed.append(target)
        config.update(installed_sections=installed,
                      allocation_sections=list(config.get('allocation_sections') or [config['start_section']])+[target],
                      next_divider=next((section for section in order if section not in installed), None))
        backup = prepare_layout(config['workbook'], self.root, config)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(config), encoding='utf-8');temporary.replace(self.path)
        self.config = config
        return {'installed': target, 'backup': backup}

    def plan(self, cards):
        book = snapshot(self.config['workbook'])
        reserved = self.assignments()
        planned = allocate(cards, self.allocation_book(book), reserved, self.config['start_section'], self.config.get('graded_section',''))
        needed = sum(row['sku'] not in book['records'] for row in planned.values())
        if needed > len(book['blanks']):
            raise TrackerError('The tracker has no prepared blank inventory rows left.')
        # Reserving permanently before a write makes retries and interrupted exports stable.
        with self.connect() as conn:
            for row in planned.values():
                conn.execute('INSERT INTO storage_assignments VALUES (?,?,?) ON CONFLICT(card_id) DO UPDATE SET payload=excluded.payload',
                             (row['card_id'], row['sku'], json.dumps(row)))
        return book, planned

    def apply(self, cards, book, planned, export_id):
        rows, blanks = [], iter(book['blanks'])
        for card in cards:
            assignment = planned[card['id']]
            record = book['records'].get(assignment['sku'])
            rows.append(dict(row=record['row'] if record else next(blanks), new=not bool(record),
                             card_id=card['id'], sku=assignment['sku'], title=card['listing']['title'],
                             price=card['listing'].get('price'), legacy_label=assignment['legacy_label']))
        backups = self.root / 'tracker-backups'
        backups.mkdir(exist_ok=True)
        result = write_workbook(dict(workbook=book['path'], expected_hash=book['digest'], rows=rows,
            backup=str((backups / f'{export_id}-{uuid4().hex[:8]}.xlsx').resolve())), self.root)
        verified = snapshot(book['path'])
        for card in cards:
            ident = card['id']
            if verified['owners'].get(ident) != planned[ident]['sku']:
                raise TrackerError('Tracker save could not be verified. Retry sync before exporting.')
        with self.connect() as conn:
            for row in planned.values():
                row.update(synced_at=datetime.now(timezone.utc).isoformat(), last_export_id=export_id)
                conn.execute('UPDATE storage_assignments SET payload=? WHERE card_id=?', (json.dumps(row), row['card_id']))
        return result
