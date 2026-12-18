import copy
import csv
import io

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.inventory_tracker import allocate, TrackerError
from test_app import imported


def book():
    return dict(path='tracker.xlsx', digest='test-digest', records={}, owners={},
                sections=['B01-R3-D03', 'B01-R3-D04', 'B01-R4-D01'], blanks=list(range(9, 1009)))


def test_new_divider_and_rollover_never_fill_previous_section():
    cards = [{'id': f'{n:032x}'} for n in range(1, 27)]
    result = list(allocate(cards, book(), {}, 'B01-R3-D04').values())
    assert result[0]['sku'] == 'B01-R3-D04-001'
    assert result[24]['sku'] == 'B01-R3-D04-025'
    assert result[25]['sku'] == 'B01-R4-D01-001'


def test_existing_workbook_skus_and_retired_reservations_stay_used():
    source = book()
    source['records']['B01-R3-D04-001'] = {'row': 9, 'E': 'Shipped'}
    result = allocate([{'id': 'new-card'}], source, {'removed-card': {'sku': 'B01-R3-D04-002'}}, 'B01-R3-D04')
    assert result['new-card']['sku'] == 'B01-R3-D04-003'


def test_conflicts_and_capacity_fail_instead_of_reassigning_skus():
    source = book()
    source['records']['B01-R3-D04-001'] = {'row': 9}
    with pytest.raises(TrackerError, match='already used'):
        allocate([{'id': 'card'}], source, {'card': {'sku': 'B01-R3-D04-001'}}, 'B01-R3-D04')
    source['records'] = {f'{section}-{slot:03}': {} for section in source['sections'] for slot in range(1, 26)}
    with pytest.raises(TrackerError, match='All prepared'):
        allocate([{'id': 'card'}], source, {}, 'B01-R3-D04')


def test_planned_row_four_cannot_be_used_until_physically_installed():
    source = book()
    source['sections'] = ['B01-R3-D04']
    source['installed_only'] = True
    source['records'] = {f'B01-R3-D04-{slot:03}': {} for slot in range(1,26)}
    with pytest.raises(TrackerError, match='installed divider'):
        allocate([{'id': 'new-card'}], source, {}, 'B01-R3-D04')


@pytest.fixture
def tracked(tmp_path, monkeypatch):
    current = book()
    calls = []
    monkeypatch.setattr('backend.inventory_tracker.snapshot', lambda path: copy.deepcopy(current))
    monkeypatch.setattr('backend.app.tracker_snapshot', lambda path: copy.deepcopy(current))
    def write(payload, root):
        calls.append(payload)
        for row in payload['rows']:
            current['records'][row['sku']] = dict(row=row['row'], K='Draft Lister: ' + row['card_id'])
            current['owners'][row['card_id']] = row['sku']
            if row['row'] in current['blanks']:
                current['blanks'].remove(row['row'])
        return {'ok': True}
    monkeypatch.setattr('backend.inventory_tracker.write_workbook', write)
    monkeypatch.setattr('backend.services.upload', lambda path: 'https://example.com/photo.jpg')
    client = TestClient(create_app(tmp_path))
    return client, current, calls


def ready_cards(client, count):
    cards = imported(client, count)
    for index, card in enumerate(cards):
        client.put('/api/cards/' + card['id'], json=card['listing'] | dict(player=f'Player {index}', set_name='Set',
            title=f'Player {index} Set', description='See photos', reviewed=True))
        client.post('/api/cards/' + card['id'] + '/upload')
    return cards


def connect(client):
    response = client.post('/api/tracker/config', json={'enabled': True, 'workbook': 'tracker.xlsx', 'start_section': 'B01-R3-D04'})
    assert response.status_code == 200, response.text


def test_export_uses_storage_custom_labels_and_tracker_once(tracked):
    client, current, calls = tracked
    cards = ready_cards(client, 26)
    connect(client)
    ids = [card['id'] for card in cards]
    response = client.post('/api/export', json={'ids': ids})
    assert response.status_code == 200, response.text
    rows = list(csv.reader(io.StringIO(response.text)))[5:]
    assert rows[0][1] == 'B01-R3-D04-001' and rows[24][1] == 'B01-R3-D04-025' and rows[25][1] == 'B01-R4-D01-001'
    assert len(current['records']) == 26
    assert client.post('/api/export', json={'ids': ids}).status_code == 200
    assert len(current['records']) == 26 and not any(row['new'] for row in calls[-1]['rows'])
    saved = {card['id']: card for card in client.get('/api/cards').json()}
    assert saved[ids[0]]['storage_sku'] == rows[0][1]
    assert saved[ids[25]]['storage_slot'] == 1


def test_tracker_failure_keeps_photos_and_reservations_recoverable(tracked, monkeypatch):
    client, current, calls = tracked
    cards = ready_cards(client, 1)
    connect(client)
    from backend import inventory_tracker
    actual = inventory_tracker.write_workbook
    monkeypatch.setattr(inventory_tracker, 'write_workbook', lambda *args: (_ for _ in ()).throw(TrackerError('Tracker is open')))
    moved = []
    monkeypatch.setattr('backend.app.archive_card', lambda *args: moved.append(True) or [])
    response = client.post('/api/export', json={'ids': [cards[0]['id']]})
    assert response.status_code == 409 and 'no originals moved' in response.json()['detail']
    assert not moved and client.get('/api/cards').json()[0]['state'] == 'ready'
    reserved = client.get('/api/cards').json()[0]['storage_sku']
    monkeypatch.setattr(inventory_tracker, 'write_workbook', actual)
    assert client.post('/api/export', json={'ids': [cards[0]['id']]}).status_code == 200
    assert calls[-1]['rows'][0]['sku'] == reserved


def test_registration_preserves_old_csv_and_online_label_mapping(tracked):
    client, current, calls = tracked
    cards = ready_cards(client, 2)
    ids = [card['id'] for card in cards]
    original = client.post('/api/export', json={'ids': ids})
    export_id = original.headers['X-Export-ID']
    connect(client)
    response = client.post('/api/tracker/register-exported', json={'ids': ids})
    assert response.status_code == 200 and response.json()['registered'] == 2
    assert client.get('/api/exports/' + export_id).content == original.content
    mapping = list(csv.reader(io.StringIO(client.get('/api/tracker/sku-map').text)))
    assert {row[4] for row in mapping[1:]} == set(ids)
    assert all(card['state'] == 'exported' for card in client.get('/api/cards').json())
    assert not client.get('/api/tracker').json()['unregistered_ids']
    assert client.post('/api/tracker/register-exported', json={'ids': ids}).status_code == 200
    assert len(current['records']) == 2


def test_trashing_cards_does_not_free_their_storage_skus(tracked):
    client, _, _ = tracked
    first = ready_cards(client, 1)[0]
    connect(client)
    assert client.post('/api/export', json={'ids': [first['id']]}).status_code == 200
    assert client.post('/api/trash/remove', json={'ids': [first['id']]}).status_code == 200
    second = ready_cards(client, 1)[0]
    response = client.post('/api/export', json={'ids': [second['id']]})
    assert response.status_code == 200
    assert 'B01-R3-D04-002' in response.text
