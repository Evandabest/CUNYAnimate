import pytest

from cunyanimate_api import AppConfig, create_app

TOKEN = "test-token-not-a-secret"


@pytest.fixture
def config(tmp_path):
    return AppConfig(local_token=TOKEN, app_data_dir=tmp_path / "appdata", port=0)


@pytest.fixture
def app(config):
    return create_app(config)


@pytest.fixture
def client(app):
    return app.test_client()


# The newest migration number; tests compare against it instead of a literal (Wave 07 adds migrations).
from cunyanimate_api.db import MIGRATIONS_DIR as _MIGRATIONS  # noqa: E402

LATEST_SCHEMA = max(int(path.name.split("_", 1)[0]) for path in _MIGRATIONS.glob("*.sql"))
