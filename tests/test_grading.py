import csv
import io

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.compat import build_title, HEADER_ROW
from backend.descriptions import build_description
from backend.inventory_tracker import allocate, TrackerError
from backend.models import Listing, issues
from test_app import imported


def psa(**changes):
    return Listing(player='Ollie Watkins',set_name='2024-25 Topps Chrome UCC',insert_name='Golazo',
                   card_number='GZ-18',is_graded=True,grading_company='PSA',grade='9',
                   certification_number='0012345678',**changes).model_dump(mode='json')


def test_psa_title_reserves_grade_and_description_preserves_certification():
    item=psa();item['title']=build_title(item)
    assert 'PSA 9' in item['title'] and 'Golazo' in item['title'] and len(item['title'])<=80
    assert item['condition_id']=='2750'
    assert '0012345678' in build_description(item) and 'Grading: PSA 9' in build_description(item)
    item.update(player='Very Long Player Name '*20,set_name='Very Long Set '*20,print_run=250)
    title=build_title(item)
    assert len(title)<=80 and 'PSA 9' in title and '/250' in title
    item.update(title=title,description='See photos',reviewed=True)
    assert not issues({'listing':item,'front_url':'https://photo','back':None})
    item['certification_number']=''
    assert any('certification' in issue for issue in issues({'listing':item,'front_url':'https://photo','back':None}))


def test_graded_csv_uses_descriptors_and_raw_csv_header_stays_unchanged(tmp_path,monkeypatch):
    client=TestClient(create_app(tmp_path));card=imported(client)[0]
    item=psa(reviewed=True);item.update(title=build_title(item),description=build_description(item))
    assert client.put('/api/cards/'+card['id'],json=item).status_code==200
    monkeypatch.setattr('backend.services.upload',lambda path:'https://res.cloudinary.com/test/card.jpg')
    client.post('/api/cards/'+card['id']+'/upload')
    response=client.post('/api/export',json={'ids':[card['id']]})
    assert response.status_code==200
    lines=list(csv.reader(io.StringIO(response.text)));header=lines[4];row=lines[5]
    assert header[:11]==next(csv.reader([HEADER_ROW]))
    assert row[8]=='2750' and row[-3:]==['275010','275022','0012345678']
    assert 'PSA 9' in row[3] and '0012345678' in row[9]


def test_psa_requires_configured_graded_storage_and_never_reuses_old_slots():
    book=dict(records={'G01-001':{}},owners={},sections=['B01-R3-D04'],graded_sections=['G01'])
    card={'id':'new','listing':psa()}
    with pytest.raises(TrackerError,match='graded storage'):
        allocate([card],book,{},'B01-R3-D04')
    result=allocate([card],book,{'removed':{'sku':'G01-002'}},'B01-R3-D04','G01')
    assert result['new']['sku']=='G01-003'
    with pytest.raises(TrackerError,match='different storage type'):
        allocate([card],book,{'new':{'sku':'B01-R3-D04-001'}},'B01-R3-D04','G01')
