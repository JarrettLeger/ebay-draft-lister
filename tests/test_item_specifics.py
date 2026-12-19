import csv
import io

from fastapi.testclient import TestClient
from backend.app import create_app
from backend.item_specifics import resolved,values,COLUMNS
from test_app import imported


def test_known_specifics_preserve_season_and_do_not_invent_country():
    item=dict(player='Player',set_name='2024-25 Topps Chrome UEFA Champions League',year=2024,team='Club',parallel='Blue',card_number='9',is_rookie=True,is_auto=False,print_run=150)
    result=resolved(item)
    assert result['sport']=='Soccer' and result['manufacturer']=='Topps' and result['season']=='2024-25'
    assert result['league']=='UEFA Champions League' and result['country_of_origin']==''
    cells=dict(zip(COLUMNS,values(item,{'default_card_condition':'Near Mint or Better'})))
    assert cells['CD:Card Condition - (ID: 40001)']=='400010'
    assert cells['C:Features']=='Rookie|Serial Numbered' and cells['C:Autographed']=='No'
    assert resolved(dict(set_name='Mystery',year=2024))['season']==''
    assert values(item|{'is_graded':True},{'default_card_condition':'Near Mint or Better'})[14]==''


def test_export_policies_specifics_and_condition_are_saved_and_used(tmp_path,monkeypatch):
    client=TestClient(create_app(tmp_path))
    settings={'shipping_policy':'Cards Under $20 - Standard Envelope','payment_policy':'Standard Payments - Immediate Payment Required','default_card_condition':'Near Mint or Better'}
    assert client.put('/api/config',json=settings).status_code==200
    client=TestClient(create_app(tmp_path))
    assert client.get('/api/config').json()['shipping_policy']==settings['shipping_policy']
    card=imported(client)[0];listing=card['listing']|dict(player='Player',set_name='2024-25 Topps UEFA Champions League',title='Player Topps',description='See photos',reviewed=True,team='Club',card_number='9',parallel='Blue')
    client.put('/api/cards/'+card['id'],json=listing)
    monkeypatch.setattr('backend.services.upload',lambda path:'https://res.cloudinary.com/test/card.jpg')
    client.post('/api/cards/'+card['id']+'/upload')
    response=client.post('/api/export',json={'ids':[card['id']]})
    assert response.status_code==200
    rows=list(csv.reader(io.StringIO(response.text)));row=dict(zip(rows[4],rows[5]))
    assert row['C:Player/Athlete']=='Player' and row['C:Season']=='2024-25'
    assert row['Shipping profile name']==settings['shipping_policy'] and row['Payment profile name']==settings['payment_policy']
    assert row['Condition ID']=='4000' and row['CD:Card Condition - (ID: 40001)']=='400010'
    assert row['C:Country of Origin']=='' and row['Price']==''
