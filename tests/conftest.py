"""Keep collection-time backend imports away from live inventory and credentials."""
import gc
import os
from pathlib import Path
import tempfile


_test_data = None
_previous = {}


def pytest_configure(config):
    global _test_data
    # backend.app creates its default app during import, before ordinary fixtures run.
    _test_data = tempfile.TemporaryDirectory(prefix='ebay-lister-tests-', ignore_cleanup_errors=True)
    values = {
        'LISTER_DATA_DIR': str(Path(_test_data.name).resolve()),
        'LISTER_AI_PROVIDER': 'openai',
        'OPENAI_API_KEY': '',
        'ANTHROPIC_API_KEY': '',
        'CLOUDINARY_CLOUD_NAME': '',
        'CLOUDINARY_UPLOAD_PRESET': '',
        'OPENAI_MODEL': 'gpt-4.1-mini',
        'ANTHROPIC_MODEL': 'claude-sonnet-4-6',
    }
    for key, value in values.items():
        _previous[key] = os.environ.get(key)
        os.environ[key] = value


def pytest_unconfigure(config):
    for key, value in _previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    gc.collect()
    if _test_data:
        _test_data.cleanup()
