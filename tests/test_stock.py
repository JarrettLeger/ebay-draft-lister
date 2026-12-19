import hashlib
import json

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.app import create_app
from backend.inventory_tracker import TrackerError, snapshot
from backend.stock import rows, update
from test_tracker_workbook import workbook_file


def test_sold_and_shipped_preserve_storage_identity_formulas_and_backups(workbook_file,tmp_path):
    original=workbook_file.read_bytes();book=snapshot(workbook_file)
    assert 'Row 3' in rows(book)[0]['location']
    changes=dict(filing='Filed',status='Sold - to ship',item_number='123456789012',listed_price='12.50',sold_date='2026-12-19',sku_status='Saved')
    backup=update(workbook_file,tmp_path,'B01-R3-D03-001',book['digest'],changes)
    assert __import__('pathlib').Path(backup).read_bytes()==original
    after=snapshot(workbook_file)
    record=rows(after)[0]
    assert record['status']=='Sold - to ship' and record['sold_date']=='2026-12-19'
    assert record['sku']=='B01-R3-D03-001' and record['notes']=='User note'
    with pytest.raises(TrackerError,match='changed'):
        update(workbook_file,tmp_path,record['sku'],book['digest'],changes)
    changes['status']='Shipped';update(workbook_file,tmp_path,record['sku'],after['digest'],changes)
    wb=load_workbook(workbook_file)
    assert wb['Inventory']['G9'].value.startswith('=') and wb['Inventory']['C9'].font.bold
    assert wb['Inventory']['E9'].value=='Shipped' and wb['Inventory']['B9'].value==record['sku']
    wb.close()


def test_stock_api_reads_legacy_cards_and_requires_actual_sale_date(workbook_file,tmp_path):
    root=tmp_path/'app';root.mkdir()
    (root/'inventory-tracker.json').write_text(json.dumps(dict(enabled=True,workbook=str(workbook_file),start_section='B01-R3-D04')))
    client=TestClient(create_app(root))
    data=client.get('/api/stock').json()
    assert len(data['records'])==1 and data['records'][0]['title']=='Existing card'
    body=dict(revision=data['revision'],filing='Filed',status='Sold - to ship',item_number='123456789012',listed_price='12.50',sku_status='Saved')
    assert client.put('/api/stock/B01-R3-D03-001',json=body).status_code==422
    body['sold_date']='2026-12-19'
    saved=client.put('/api/stock/B01-R3-D03-001',json=body)
    assert saved.status_code==200 and saved.json()['records'][0]['status']=='Sold - to ship'
    assert client.put('/api/stock/B01-R3-D03-001',json=body).status_code==409
    body['revision']=saved.json()['revision'];body['item_number']='=BAD()'
    assert client.put('/api/stock/B01-R3-D03-001',json=body).status_code==422
