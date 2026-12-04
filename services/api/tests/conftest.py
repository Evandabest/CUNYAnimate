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
