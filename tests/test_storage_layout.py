import sqlite3

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.table import Table

from backend.inventory_tracker import InventoryTracker, TrackerError, snapshot
from backend.storage_layout import prepare_layout


@pytest.fixture
def layout(tmp_path):
    path=tmp_path/'layout.xlsx'
    wb=Workbook();inv=wb.active;inv.title='Inventory'
    headers=['SKU','Card / listing title','Filing','Listing','Next action','Section','eBay item number','Listed price ($)','Sold date','Notes','eBay SKU status','Record check']
    for column,value in enumerate(headers,2):inv.cell(8,column,value)
    for slot in range(1,26):
        row=8+slot
        inv.cell(row,2,f'B01-R3-D04-{slot:03}');inv.cell(row,3,'Existing card');inv.cell(row,4,'Filed');inv.cell(row,5,'Active')
        inv.cell(row,7,f'=LEFT(B{row},LEN(B{row})-4)')
        inv.cell(row,13,f'=IF(COUNTIFS(Storage!$B$9:$B$25,G{row})=0,"Unknown","OK")')
    inv['B34']='G01-001';inv['C34']='Graded card';inv['D34']='Filed';inv['E34']='Active'
    inv['G34']='=LEFT(B34,LEN(B34)-4)';inv['M34']='=IF(COUNTIFS(Storage!$B$9:$B$25,G34)=0,"Unknown","OK")'
    storage=wb.create_sheet('Storage')
    for col,name in enumerate(['Section','Capacity','Assigned','Filed','To file','Missing','Sold','Shipped','Unused','Progress'],2):storage.cell(8,col,name)
    sections=[f'B01-R{r}-D{d:02}' for r in range(1,5) for d in range(1,5)]+['G01']
    for row,section in enumerate(sections,9):
        storage.cell(row,2,section)
        if section!='G01':storage.cell(row,3,25)
        storage.cell(row,4,f'=COUNTIFS(Inventory!$G$9:$G$1008,B{row})')
    storage.add_table(Table(displayName='StorageTable',ref='B8:K25'))
    storage['B28']='Boxes have 16 planned sections each.'
    wb.create_sheet('How to use')['C17']='Four dividers per row.'
    wb.save(path)
    tracker=InventoryTracker(tmp_path,lambda:sqlite3.connect(tmp_path/'inventory.sqlite3'))
    tracker.configure(True,str(path),'B01-R3-D04')
    tracker.config.update(physical_box='B01',physical_rows=3,dividers_per_row_capacity=6,
        installed_sections=[f'B01-R{r}-D{d:02}' for r in range(1,4) for d in range(1,5)],
        allocation_sections=['B01-R3-D04'],next_divider='B01-R1-D05')
    return path,tracker,tmp_path


def test_layout_keeps_existing_skus_and_extends_graded_section_lookup(layout):
    path,tracker,root=layout
    original=snapshot(path)
    prepare_layout(path,root,tracker.config)
    result=snapshot(path)
    assert set(result['records'])==set(original['records'])
    assert len([s for s in result['sections'] if s.startswith('B01-')])==18
    assert not any(s.startswith('B01-R4-') for s in result['sections'])
    wb=load_workbook(path)
    assert wb['Storage'].tables['StorageTable'].ref=='B8:K27'
    assert 'Storage!$B$9:$B$27' in wb['Inventory']['M34'].value
    assert '6 dividers' in wb['How to use']['C17'].value
    assert '16 planned sections' not in str(wb['Storage']['B30'].value)
    wb.close()


def test_installation_requires_new_physical_divider_before_allocation(layout):
    _,tracker,_=layout
    with pytest.raises(TrackerError,match='installed divider'):
        tracker.plan([{'id':'first'}])
    first=tracker.install_next_divider()
    assert first['installed']=='B01-R1-D05'
    _,assigned=tracker.plan([{'id':f'new-{n}'} for n in range(25)])
    assert list(assigned.values())[0]['sku']=='B01-R1-D05-001'
    assert list(assigned.values())[-1]['sku']=='B01-R1-D05-025'
    with pytest.raises(TrackerError,match='installed divider'):
        tracker.plan([{'id':'next'}])
    assert tracker.install_next_divider()['installed']=='B01-R1-D06'
    _,assigned=tracker.plan([{'id':'next'}])
    assert assigned['next']['sku']=='B01-R1-D06-001'
    assert tracker.config['next_divider']=='B01-R2-D05'


def test_assigned_row_four_cannot_be_removed(layout):
    path,tracker,root=layout
    wb=load_workbook(path);inv=wb['Inventory'];inv['B35']='B01-R4-D01-001';inv['C35']='Existing row four card';wb.save(path);wb.close()
    original=path.read_bytes()
    with pytest.raises(TrackerError,match='already has assigned'):
        prepare_layout(path,root,tracker.config)
    assert path.read_bytes()==original
