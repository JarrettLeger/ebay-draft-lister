import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.home_access import home_ip
from test_app import imported


@pytest.fixture
def host(tmp_path, monkeypatch):
    app = create_app(tmp_path)
    sharing = app.state.home_access
    # TLS startup is tested separately; these tests exercise the actual auth wrapper.
    monkeypatch.setattr(sharing, 'start', lambda: None)
    sharing.configure('192.168.20.10', 'home-password-for-tests')
    remote = TestClient(sharing, base_url=sharing.url, client=('192.168.20.12', 1234))
    return app, sharing, remote


def login(remote):
    return remote.post('/login', data={'password': 'home-password-for-tests'},
                       headers={'Origin': 'https://192.168.20.10:8766'}, follow_redirects=False)


def test_login_and_shared_inventory_are_protected(host):
    app, sharing, remote = host
    local = TestClient(app)
    card = imported(local)[0]
    assert remote.get('/api/cards').status_code == 401
    assert remote.get('/api/photos/' + card['front']).status_code == 401
    assert remote.get('/').status_code == 200  # Redirects to login.
    response = login(remote)
    assert response.status_code == 303
    assert 'Secure' in response.headers['set-cookie'] and 'HttpOnly' in response.headers['set-cookie']
    assert 'SameSite=strict' in response.headers['set-cookie']
    assert remote.get('/api/cards').json()[0]['id'] == card['id']
    assert remote.get('/api/config').json()['remote']
    assert remote.put('/api/config', json={}, headers={'Origin': sharing.url}).status_code == 403
    assert remote.post('/api/sharing/disable', headers={'Origin': sharing.url}).status_code == 403
    assert remote.get('/api/sharing/laptop-kit').status_code == 403
    assert remote.get('/openapi.json').status_code == 403
    assert remote.post('/logout', headers={'Origin': sharing.url}, follow_redirects=False).status_code == 303
    assert remote.get('/api/cards').status_code == 401


def test_remote_save_detects_conflict_and_preserves_desktop_edits(host):
    app, sharing, remote = host
    local = TestClient(app)
    card = imported(local)[0]
    assert login(remote).status_code == 303
    body = card['listing'] | {'description': 'Manual copy'}
    assert remote.put('/api/cards/' + card['id'], json=body, headers={'Origin': sharing.url}).status_code == 409
    local.put('/api/cards/' + card['id'], json=body | {'player': 'Desktop Edit'})
    headers = {'Origin': sharing.url, 'If-Match': card['revision']}
    assert remote.put('/api/cards/' + card['id'], json=body, headers=headers).status_code == 409
    current = remote.get('/api/cards').json()[0]
    headers['If-Match'] = current['revision']
    assert remote.put('/api/cards/' + card['id'], json=current['listing'] | {'team': 'Laptop Edit'}, headers=headers).status_code == 200
    saved = local.get('/api/cards').json()[0]['listing']
    assert saved['player'] == 'Desktop Edit' and saved['team'] == 'Laptop Edit'


def test_foreign_origins_public_clients_and_wrong_hosts_rejected(host):
    _, sharing, remote = host
    assert remote.post('/login', data={'password': 'home-password-for-tests'}).status_code == 403
    assert remote.post('/login', data={}, headers={'Origin': 'https://evil.example'}).status_code == 403
    assert remote.get('/login', headers={'Host': 'evil.example'}).status_code == 403
    public = TestClient(sharing, base_url=sharing.url, client=('8.8.8.8', 1234))
    assert public.get('/login').status_code == 403
    http = TestClient(sharing, base_url='http://192.168.20.10:8766', client=('192.168.20.12', 1234))
    assert http.get('/login').status_code == 403


def test_bad_passwords_are_rate_limited_and_disable_revokes_sessions(host):
    _, sharing, remote = host
    assert login(remote).status_code == 303
    for _ in range(4):
        assert remote.post('/login', data={'password': 'wrong'}, headers={'Origin': sharing.url}).status_code == 401
    assert remote.post('/login', data={'password': 'wrong'}, headers={'Origin': sharing.url}).status_code == 429
    sharing.stop(disable=True)
    assert remote.get('/api/cards').status_code == 403
    assert login(remote).status_code == 403


def test_laptop_kit_contains_public_certificate_only(host):
    _, sharing, _ = host
    with zipfile.ZipFile(io.BytesIO(sharing.kit())) as package:
        assert set(package.namelist()) == {'eBay-Lister-Home.cer', 'setup-laptop.ps1', 'Setup laptop.cmd', 'READ ME.txt'}
        assert sharing.values['fingerprint'].encode() in package.read('setup-laptop.ps1')
        contents = b''.join(package.read(name) for name in package.namelist())
        assert b'PRIVATE KEY' not in contents and b'home-password-for-tests' not in contents
        assert b'password_hash' not in contents and b'key_password' not in contents
    saved = json.loads(sharing.path.read_text())
    assert 'home-password-for-tests' not in json.dumps(saved)
    assert b'ENCRYPTED PRIVATE KEY' in (sharing.root / 'host.key').read_bytes()


def test_password_change_reuses_certificate_but_damaged_key_can_repair(host):
    _, sharing, _ = host
    original = sharing.values['fingerprint']
    sharing.sessions['old-session'] = 99999999999
    sharing.configure('192.168.20.10', 'replacement-home-password')
    assert sharing.values['fingerprint'] == original
    assert not sharing.sessions
    (sharing.root / 'host.key').write_bytes(b'corrupted test key')
    sharing.configure('192.168.20.10', 'replacement-home-password')
    assert sharing.values['fingerprint'] != original


@pytest.mark.parametrize('value', ['0.0.0.0', '127.0.0.1', '8.8.8.8', 'localhost', '::1', '169.254.1.1'])
def test_host_address_must_be_private_ipv4(value):
    with pytest.raises(ValueError):
        home_ip(value)
