import os
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import app, ROOT


def test_default_app_import_cannot_open_live_inventory_or_credentials():
    data = Path(os.environ['LISTER_DATA_DIR']).resolve()
    assert data != (ROOT / 'data').resolve()
    assert data.name.startswith('ebay-lister-tests-')
    client = TestClient(app)
    assert client.get('/api/cards').json() == []
    config = client.get('/api/config').json()
    assert config['openai'] is False and config['claude'] is False
    assert config['cloudinary'] is False
