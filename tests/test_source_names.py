from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend import source_names
from test_sync_settings import photo


@pytest.fixture
def inventory(tmp_path, monkeypatch):
    source = tmp_path / 'source'
    source.mkdir()
    photo(source / 'IMG_1_front.jpg')
    photo(source / 'IMG_1_back.jpg', 'blue')
    root = tmp_path / 'app'
    client = TestClient(create_app(root))
    client.put('/api/config', json={'source_folder': str(source)})
    client.post('/api/sync', json={'pairing': 'named'})
    card = client.get('/api/cards').json()[0]
    fields = dict(player='Jane Player', year=2026, set_name='Test Set', team='Team', parallel='', card_number='1', print_run=None,
                  is_rookie=False, is_auto=False, is_relic=False, images_match=True, warnings=[])
    monkeypatch.setattr('backend.services.extract', lambda paths: (fields.copy(), {}))
    return client, source, root, card


def test_identification_renames_originals_and_sync_does_not_reimport(inventory):
    client, source, root, card = inventory
    before = sorted(path.read_bytes() for path in source.glob('*.jpg'))
    response = client.post('/api/cards/' + card['id'] + '/extract')
    result = response.json()
    assert result['rename_warnings'] == []
    names = {p.name for p in source.glob('*.jpg')}
    base = f'Jane_Player_2026_Test_Set_{card["id"][:8]}'
    assert names == {base + '_front.jpg', base + '_back.jpg'}
    assert sorted(path.read_bytes() for path in source.glob('*.jpg')) == before
    assert result['original'] == base + '_front.jpg'
    assert client.post('/api/sync', json={'pairing': 'named'}).json()['imported'] == 0
    assert len(client.get('/api/cards').json()) == 1
    assert len(list((root / 'photos').iterdir())) == 2
    assert client.post('/api/cards/' + card['id'] + '/rename-photos').json()['rename_warnings'] == []


def test_source_changes_and_collisions_are_preserved(inventory):
    client, source, _, card = inventory
    photo(source / 'IMG_1_front.jpg', 'yellow')
    occupied = source / f'Jane_Player_2026_Test_Set_{card["id"][:8]}_back.jpg'
    occupied.write_bytes(b'unrelated-file')
    result = client.post('/api/cards/' + card['id'] + '/extract').json()
    assert len(result['rename_warnings']) == 2
    assert occupied.read_bytes() == b'unrelated-file'
    assert (source / 'IMG_1_front.jpg').exists() and (source / 'IMG_1_back.jpg').exists()
    assert result['listing']['player'] == 'Jane Player'  # Rename failures do not lose extraction.


def test_interrupted_rename_recovers_and_cannot_duplicate_on_sync(inventory, monkeypatch):
    client, source, root, card = inventory
    actual = source_names.move_no_replace
    def interrupted(origin, target):
        actual(origin, target)
        raise OSError('simulated crash after rename')
    monkeypatch.setattr(source_names, 'move_no_replace', interrupted)
    result = client.post('/api/cards/' + card['id'] + '/extract').json()
    assert len(result['rename_warnings']) == 2
    assert client.post('/api/sync', json={'pairing': 'named'}).json()['imported'] == 0
    monkeypatch.setattr(source_names, 'move_no_replace', actual)
    restarted = TestClient(create_app(root))
    retried = restarted.post('/api/cards/' + card['id'] + '/rename-photos').json()
    assert retried['rename_warnings'] == []
    assert len(list(source.glob('*.jpg'))) == 2


def test_export_moves_renamed_files_to_listed_only_after_csv_saved(inventory, monkeypatch):
    client, source, root, card = inventory
    identified = client.post('/api/cards/' + card['id'] + '/extract').json()
    listing = identified['listing'] | {'price': '12.50', 'reviewed': True}
    client.put('/api/cards/' + card['id'], json=listing)
    monkeypatch.setattr('backend.services.upload', lambda path: 'https://example.com/photo.jpg')
    client.post('/api/cards/' + card['id'] + '/upload')
    response = client.post('/api/export', json={'ids': [card['id']]})
    assert response.status_code == 200 and response.headers['X-Archive-Warnings'] == '0'
    assert len(list((source / 'Listed').glob('*.jpg'))) == 2
    assert not list(source.glob('*.jpg')) and not (source / 'Done').exists()
    assert len(list((root / 'exports').glob('*.csv'))) == 1
