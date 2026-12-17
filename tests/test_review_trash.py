import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.descriptions import build_description
from test_app import imported


def test_trash_roundtrip_preserves_photos_and_listing(tmp_path):
    client = TestClient(create_app(tmp_path))
    cards = imported(client, 2)
    ident = cards[0]['id']
    original = {p.name: p.read_bytes() for p in (tmp_path / 'photos').iterdir()}
    response = client.post('/api/trash/remove', json={'ids': [ident, ident]})
    assert response.json() == {'removed': 1}
    assert len(client.get('/api/cards').json()) == 1
    assert client.get('/api/trash').json()['count'] == 1
    client = TestClient(create_app(tmp_path))
    assert client.post('/api/trash/restore').json() == {'restored': 1}
    restored = {c['id']: c for c in client.get('/api/cards').json()}
    assert restored[ident] == cards[0]
    assert original == {p.name: p.read_bytes() for p in (tmp_path / 'photos').iterdir()}
    assert client.post('/api/trash/restore').json() == {'restored': 0}


@pytest.mark.parametrize('state', ['queued', 'processing', 'missing', 'changed'])
def test_remove_validates_all_before_deleting(tmp_path, state):
    client = TestClient(create_app(tmp_path))
    cards = imported(client, 2)
    ids = [c['id'] for c in cards]
    if state == 'missing':
        ids[1] = 'missing'
    elif state == 'changed':
        ids = ids[:1]
    else:
        with sqlite3.connect(tmp_path / 'inventory.sqlite3') as conn:
            changed = cards[1] | {'state': state}
            conn.execute('UPDATE cards SET payload=? WHERE id=?', (json.dumps(changed), ids[1]))
    result = client.post('/api/trash/remove', json={'ids': ids, 'all_cards': state == 'changed'})
    assert result.status_code == (404 if state == 'missing' else 409)
    assert len(client.get('/api/cards').json()) == 2
    assert client.get('/api/trash').json()['count'] == 0


def test_clear_inventory_and_sync_does_not_resurrect(tmp_path):
    root = tmp_path / 'app'
    source = tmp_path / 'source'
    source.mkdir()
    from test_app import image
    (source / 'front.jpg').write_bytes(image())
    client = TestClient(create_app(root))
    assert client.put('/api/config', json={'source_folder': str(source)}).status_code == 200
    assert client.post('/api/sync', json={'pairing': 'none'}).json()['imported'] == 1
    ids = [c['id'] for c in client.get('/api/cards').json()]
    assert client.post('/api/trash/remove', json={'ids': ids, 'all_cards': True}).json()['removed'] == 1
    assert client.get('/api/cards').json() == []
    assert client.post('/api/sync', json={'pairing': 'none'}).json()['skipped'] == 1
    assert (source / 'front.jpg').is_file()
    assert client.post('/api/trash/restore').json()['restored'] == 1


def test_descriptions_auto_refresh_but_preserve_manual_copy(tmp_path):
    client = TestClient(create_app(tmp_path))
    card = imported(client)[0]
    path = f"/api/cards/{card['id']}"
    first = client.put(path, json=card['listing'] | {'player': 'First Player'}).json()
    assert first['auto_description']
    assert first['listing']['description'] == build_description(first['listing'])
    second = client.put(path, json=first['listing'] | {'player': 'Second Player'}).json()
    assert 'Second Player' in second['listing']['description']
    manual = client.put(path, json=second['listing'] | {'description': 'My own selling copy.'}).json()
    changed = client.put(path, json=manual['listing'] | {'player': 'Third Player'}).json()
    assert changed['listing']['description'] == 'My own selling copy.'
    assert not changed['auto_description']
