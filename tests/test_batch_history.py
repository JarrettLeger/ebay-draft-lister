import json
import sqlite3

from fastapi.testclient import TestClient

from backend.app import create_app
from test_app import imported


def export_card(client, monkeypatch, player):
    card = imported(client)[0]
    listing = card['listing'] | dict(player=player, set_name='Test set', title=player+' Test set',
                                    description='See photos', reviewed=True)
    assert client.put('/api/cards/'+card['id'], json=listing).status_code == 200
    monkeypatch.setattr('backend.services.upload', lambda path: 'https://res.cloudinary.com/test/card.jpg')
    assert client.post('/api/cards/'+card['id']+'/upload').status_code == 200
    response = client.post('/api/export', json={'ids':[card['id']]})
    assert response.status_code == 200
    return card['id'], response.headers['X-Export-ID'], response.content


def test_history_survives_new_batch_trash_restart_and_preserves_original_csv(tmp_path, monkeypatch):
    client = TestClient(create_app(tmp_path))
    first, batch_id, original = export_card(client, monkeypatch, 'First player')
    second, second_batch, _ = export_card(client, monkeypatch, 'Second player')
    assert first != second and batch_id != second_batch
    listing = client.get('/api/cards').json()[1]['listing'] | {'title':'Changed later'}
    assert client.put('/api/cards/'+first, json=listing).status_code == 200
    assert client.post('/api/trash/remove', json={'ids':[first]}).status_code == 200
    client = TestClient(create_app(tmp_path))
    summary = client.get('/api/batches').json()
    assert len(summary) == 2 and all(b['count']==1 and b['csv_available'] for b in summary)
    saved = client.get('/api/batches/'+batch_id).json()
    assert saved['cards'][0]['listing']['title'] == 'First player Test set'
    assert saved['cards'][0]['state'] == 'exported' and not saved['reconstructed']
    assert client.get('/api/exports/'+batch_id).content == original
    photo = saved['cards'][0]['front']
    assert client.get('/api/photos/'+photo).status_code == 200
    assert client.get('/api/batches/missing').status_code == 404


def test_old_export_history_is_recovered_once_without_creating_csv_or_moving_photos(tmp_path):
    client = TestClient(create_app(tmp_path))
    card = imported(client)[0]
    ident = 'a'*32
    card.update(state='exported', last_export_id=ident)
    with sqlite3.connect(tmp_path/'inventory.sqlite3') as conn:
        conn.execute('UPDATE cards SET payload=? WHERE id=?', (json.dumps(card),card['id']))
    client = TestClient(create_app(tmp_path))
    summary = client.get('/api/batches').json()
    assert len(summary)==1 and summary[0]['reconstructed'] and not summary[0]['csv_available']
    assert summary[0]['created_at'] is None
    assert client.get('/api/batches/'+ident).json()['cards'][0]['id']==card['id']
    assert not (tmp_path/'exports').exists()
    assert len(list((tmp_path/'photos').iterdir()))==1
    client = TestClient(create_app(tmp_path))
    assert len(client.get('/api/batches').json())==1
