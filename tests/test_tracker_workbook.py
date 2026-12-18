import hashlib

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.worksheet.datavalidation import DataValidation

from backend.inventory_tracker import write_workbook, TrackerError, snapshot


@pytest.fixture
def workbook_file(tmp_path):
    path = tmp_path / 'tracker.xlsx'
    book = Workbook()
    sheet = book.active
    sheet.title = 'Inventory'
    headers = ['SKU','Card / listing title','Filing','Listing','Next action','Section','eBay item number','Listed price ($)','Sold date','Notes','eBay SKU status','Record check']
    for col, text in enumerate(headers, 2):
        sheet.cell(8,col,text)
    sheet.freeze_panes = 'D9'
    sheet.column_dimensions['C'].width = 50
    sheet['C9'].font = Font(name='Arial', bold=True)
    for row in range(9, 50):
        sheet.cell(row,6,f'=IF(B{row}="","",IF(D{row}="Filed","Ready to sell","Label and file"))')
        sheet.cell(row,7,f'=IF(B{row}="","",LEFT(B{row},LEN(B{row})-4))')
        sheet.cell(row,13,f'=IF(B{row}="","",IF(H{row}="","Missing eBay item number","OK"))')
    validation = DataValidation(type='list', formula1='"Active,Sold - to ship,Shipped,Ended"')
    validation.add('E9:E1008')
    sheet.add_data_validation(validation)
    for col,value in {2:'B01-R3-D03-001',3:'Existing card',4:'Filed',5:'Active',8:'123456789012',9:12.5,11:'User note',12:'Saved'}.items():
        sheet.cell(9,col,value)
    storage = book.create_sheet('Storage')
    for row,section in enumerate(['B01-R3-D03','B01-R3-D04','B01-R4-D01'],9):
        storage.cell(row,2,section); storage.cell(row,3,25)
    book.save(path)
    return path


def payload(path, root, new=True):
    return dict(workbook=str(path), expected_hash=hashlib.sha256(path.read_bytes()).hexdigest(), backup=str(root/'backup.xlsx'),
                rows=[dict(row=10,new=new,card_id='a'*32,sku='B01-R3-D04-001',title='New card',price=None,legacy_label='old-label')])


def test_direct_update_preserves_records_formulas_layout_and_backup(workbook_file, tmp_path):
    original = workbook_file.read_bytes()
    result = write_workbook(payload(workbook_file,tmp_path), tmp_path)
    assert result['ok'] and (tmp_path/'backup.xlsx').read_bytes() == original
    saved = load_workbook(workbook_file)
    inv = saved['Inventory']
    assert inv['B10'].value == 'B01-R3-D04-001'
    assert inv['D10'].value == 'To file' and inv['E10'].value == 'Draft'
    assert inv['H10'].value is None and inv['I10'].value is None
    assert inv['L10'].value == 'Needs update'
    assert inv['C9'].value == 'Existing card' and inv['C9'].font.bold
    assert inv['H9'].value == '123456789012' and inv['I9'].value == 12.5 and inv['K9'].value == 'User note'
    assert inv.freeze_panes == 'D9' and inv.column_dimensions['C'].width == 50
    assert 'Draft' in inv.data_validations.dataValidation[0].formula1
    assert 'Draft - verify eBay SKU' in inv['M10'].value
    assert inv['G10'].value == '=IF(B10="","",LEFT(B10,LEN(B10)-4))'
    assert saved.calculation.fullCalcOnLoad
    saved.close()
    assert len(snapshot(workbook_file)['records']) == 2


def test_existing_live_status_price_notes_and_user_title_are_not_overwritten(workbook_file,tmp_path):
    write_workbook(payload(workbook_file,tmp_path),tmp_path)
    book = load_workbook(workbook_file)
    inv = book['Inventory']
    inv['D10']='Filed';inv['E10']='Active';inv['H10']='987654321000';inv['I10']=77.0;inv['L10']='Saved'
    inv['C10']='User edited live title';inv['K10']=inv['K10'].value+' User notes retained.'
    book.save(workbook_file);book.close()
    request=payload(workbook_file,tmp_path,new=False)
    request['backup']=str(tmp_path/'second-backup.xlsx')
    request['rows'][0].update(title='App title',price='1.50')
    write_workbook(request,tmp_path)
    book=load_workbook(workbook_file);inv=book['Inventory']
    assert [inv[f'{col}10'].value for col in ('C','D','E','H','I','L')]==['User edited live title','Filed','Active','987654321000',77,'Saved']
    assert inv['K10'].value.endswith('User notes retained.')
    book.close()


def test_changed_workbook_rejected_and_formula_like_titles_remain_text(workbook_file,tmp_path):
    request=payload(workbook_file,tmp_path)
    request['expected_hash']='stale'
    original=workbook_file.read_bytes()
    with pytest.raises(TrackerError,match='changed'):
        write_workbook(request,tmp_path)
    assert workbook_file.read_bytes()==original
    request=payload(workbook_file,tmp_path)
    request['rows'][0]['title']='=HYPERLINK("https://example.com")'
    write_workbook(request,tmp_path)
    book=load_workbook(workbook_file)
    assert book['Inventory']['C10'].data_type=='s'
    book.close()
