import copy

from backend.app import create_app
from fastapi.testclient import TestClient
from test_app import imported


def test_preflight_explains_storage_capacity_without_reserving_or_exporting(tmp_path,monkeypatch):
    client=TestClient(create_app(tmp_path));card=imported(client)[0]
    listing=card['listing']|dict(player='Player',set_name='Set',title='Player Set',description='See photos',reviewed=True)
    client.put('/api/cards/'+card['id'],json=listing)
    monkeypatch.setattr('backend.services.upload',lambda path:'https://res.cloudinary.com/test/photo.jpg')
    client.post('/api/cards/'+card['id']+'/upload')
    # Configure only the isolated app; the workbook reader is mocked.
    book=dict(path=str(tmp_path/'fake.xlsx'),digest='a'*64,records={f'B01-R3-D04-{i:03}':{} for i in range(1,26)},owners={},sections=['B01-R3-D04'],blanks=list(range(9,1009)))
    monkeypatch.setattr('backend.inventory_tracker.snapshot',lambda path:copy.deepcopy(book))
    monkeypatch.setattr('backend.app.tracker_snapshot',lambda path:copy.deepcopy(book))
    assert client.post('/api/tracker/config',json={'enabled':True,'workbook':str(tmp_path/'fake.xlsx'),'start_section':'B01-R3-D04'}).status_code==200
    import json
    config=tmp_path/'inventory-tracker.json';values=json.loads(config.read_text());values.update(installed_sections=['B01-R3-D04'],allocation_sections=['B01-R3-D04'],next_divider='B01-R1-D05');config.write_text(json.dumps(values))
    client=TestClient(create_app(tmp_path))
    check=client.post('/api/export/check',json={'ids':[card['id']]}).json()
    assert not check['ready'] and check['kind']=='storage' and 'B01-R1-D05' in check['message']
    assert not (tmp_path/'exports').exists()
    assert client.get('/api/cards').json()[0]['state']=='ready'
    assert client.get('/api/tracker').json()['assigned']==0


def test_preflight_reports_listing_checks_and_ready_cards(tmp_path,monkeypatch):
    client=TestClient(create_app(tmp_path));card=imported(client)[0]
    check=client.post('/api/export/check',json={'ids':[card['id']]}).json()
    assert not check['ready'] and check['kind']=='listing'
    assert 'Upload all photos' in check['cards'][0]['issues']
    client.put('/api/cards/'+card['id'],json=card['listing']|dict(player='Player',set_name='Set',title='Player Set',description='See photos',reviewed=True))
    monkeypatch.setattr('backend.services.upload',lambda path:'https://res.cloudinary.com/test/photo.jpg')
    client.post('/api/cards/'+card['id']+'/upload')
    assert client.post('/api/export/check',json={'ids':[card['id']]}).json()['ready']
    assert not (tmp_path/'exports').exists()
