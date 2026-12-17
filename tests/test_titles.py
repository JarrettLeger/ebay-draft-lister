import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.compat import build_title, legacy_title
from backend.models import issues
from test_app import imported


CARD = dict(player='Estêvão Willian', year=2026, set_name='Topps Merlin Collections UEFA Champions League',
            parallel='Pink', card_number='35', print_run=250, is_rookie=True, team='Chelsea FC')


def test_numbered_card_keeps_run_and_identity_within_limit():
    title = build_title(CARD)
    assert len(title) <= 80
    for expected in ('Estêvão Willian', '2026', 'Topps Merlin', 'Pink', '/250', 'RC', '#35'):
        assert expected in title


@pytest.mark.parametrize('player,set_name,parallel', [
    ('Player', 'Set ' * 100, 'Purple'),
    ('Player ' * 100, 'Set', 'Parallel ' * 100),
    ('X' * 200, 'Set', 'Gold'),
])
def test_print_run_survives_extreme_field_lengths(player, set_name, parallel):
    title = build_title(CARD | dict(player=player, set_name=set_name, parallel=parallel))
    assert len(title) <= 80 and '/250' in title


def test_no_invented_run_and_no_duplicate_run():
    assert '/250' not in build_title(CARD | {'print_run': None})
    assert build_title(CARD | {'parallel': 'Pink /250'}).count('/250') == 1


def test_legacy_generated_title_updates_on_save_but_custom_copy_is_preserved(tmp_path):
    client = TestClient(create_app(tmp_path))
    card = imported(client)[0]
    listing = card['listing'] | CARD | {'title': legacy_title(CARD), 'description': 'Custom description'}
    # A legacy stored listing has the old title even though its run is known.
    import sqlite3, json
    with sqlite3.connect(tmp_path / 'inventory.sqlite3') as conn:
        card['listing'] = listing
        conn.execute('UPDATE cards SET payload=? WHERE id=?', (json.dumps(card), card['id']))
    path = '/api/cards/' + card['id']
    updated = client.put(path, json=listing | {'reviewed': True}).json()
    assert '/250' in updated['listing']['title'] and not updated['listing']['reviewed']
    changed = client.put(path, json=updated['listing'] | {'print_run': 99}).json()
    assert '/99' in changed['listing']['title'] and '/250' not in changed['listing']['title']
    manual = client.put(path, json=changed['listing'] | {'title': 'My own title'}).json()
    assert manual['listing']['title'] == 'My own title'
    assert 'Include /99 in the listing title' in manual['issues']
    assert not manual['auto_title']


def test_title_preview_does_not_save_or_clear_manual_edits(tmp_path):
    client = TestClient(create_app(tmp_path))
    card = imported(client)[0]
    result = client.post('/api/title', json=card['listing'] | CARD)
    assert result.status_code == 200 and '/250' in result.json()['title']
    assert client.get('/api/cards').json()[0]['listing']['title'] == ''


def test_insert_is_separate_from_generic_parallel_and_survives_long_set():
    from backend.descriptions import build_description
    card = CARD | {'player': 'Christian Kofane', 'insert_name': "Merlin's Gamers", 'parallel': 'Common', 'card_number': 'MG-7', 'print_run': None}
    title = build_title(card)
    assert len(title) <= 80 and "Merlin's Gamers" in title and 'Common' not in title
    description = build_description(card)
    assert "Insert / subset: Merlin's Gamers" in description
    assert 'Common Parallel' not in description
    assert 'rare' not in description.lower() and 'case hit' not in description.lower()


def test_insert_and_print_run_survive_together():
    title = build_title(CARD | {'set_name': 'Topps Merlin Collections UEFA Club Competitions Champions League', 'insert_name': "Merlin's Gamers"})
    assert len(title) <= 80 and '/250' in title and "Merlin's Gamers" in title
    repeated = build_title(CARD | {'set_name': "Topps Merlin Collections UEFA Merlin's Gamers", 'insert_name': "Merlin's Gamers"})
    assert repeated.count("Merlin's Gamers") == 1 and '/250' in repeated


def test_existing_listing_normalizes_insert_and_accepts_manual_correction(tmp_path):
    client = TestClient(create_app(tmp_path))
    card = imported(client)[0]
    listing = card['listing'] | CARD | {'title': build_title(CARD)}
    saved = client.put('/api/cards/' + card['id'], json=listing).json()
    changed = client.put('/api/cards/' + card['id'], json=saved['listing'] | {'insert_name': 'Gamer'}).json()
    assert 'Gamer' in changed['listing']['title']
    assert 'Gamer' in changed['listing']['description']
