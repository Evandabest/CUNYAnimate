import sqlite3
import threading

import pytest
from werkzeug.serving import make_server

from cunyanimate_api import AppConfig, ConfigError, create_app
from cunyanimate_api.config import default_app_data_dir
from cunyanimate_api.db import run_migrations

from .conftest import LATEST_SCHEMA, TOKEN


def assert_error_shape(resp, status, code):
    assert resp.status_code == status
    assert resp.is_json
    body = resp.get_json()
    assert set(body) == {"error"}
    assert body["error"]["code"] == code
    assert isinstance(body["error"]["message"], str) and body["error"]["message"]
    assert body["error"]["request_id"] == resp.headers["X-Request-ID"]


def test_health_ready_fields_only(client):
    resp = client.get("/v1/health")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ready", "contract_version": "1.0.0", "schema_version": LATEST_SCHEMA}
    assert resp.headers["X-Request-ID"]


def test_binds_loopback(app):
    server = make_server("127.0.0.1", 0, app)
    try:
        assert server.server_address[0] == "127.0.0.1"
    finally:
        server.server_close()


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.5", "::", ""])
def test_non_loopback_host_rejected(tmp_path, host):
    with pytest.raises(ConfigError):
        AppConfig(local_token="t", app_data_dir=tmp_path, host=host)


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost"])
def test_loopback_hosts_allowed(tmp_path, host):
    assert AppConfig(local_token="t", app_data_dir=tmp_path, host=host).host == host


def test_token_not_in_repr(config):
    assert TOKEN not in repr(config)


def test_protected_route_missing_token(client):
    assert_error_shape(client.get("/v1/fixture/ping"), 401, "unauthorized")


@pytest.mark.parametrize("header", ["Bearer wrong", "Basic " + TOKEN, TOKEN, "Bearer "])
def test_protected_route_bad_token(client, header):
    assert_error_shape(client.get("/v1/fixture/ping", headers={"Authorization": header}), 401, "unauthorized")


def test_protected_route_valid_token(client):
    resp = client.get("/v1/fixture/ping", headers={"Authorization": f"Bearer {TOKEN}"})
    assert resp.status_code == 200
    assert resp.get_json() == {"contract_version": "1.0.0", "fixture": "ping", "ok": True}


def test_unknown_route_404(client):
    assert_error_shape(client.get("/v1/nope"), 404, "not_found")


def test_method_not_allowed_405(client):
    assert_error_shape(client.post("/v1/health"), 405, "method_not_allowed")


def test_unhandled_exception_500(config):
    app = create_app(config)

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret detail")

    resp = app.test_client().get("/boom")
    assert_error_shape(resp, 500, "internal_error")
    assert "secret detail" not in resp.get_data(as_text=True)


def _seed_rows(db_path):
    conn = sqlite3.connect(db_path)
    try:
        return (
            conn.execute("SELECT version FROM schema_migrations").fetchall(),
            conn.execute("SELECT key, value FROM service_meta").fetchall(),
        )
    finally:
        conn.close()


def test_restart_reuses_database(config):
    create_app(config)
    first = _seed_rows(config.db_path)
    app2 = create_app(config)
    assert _seed_rows(config.db_path) == first == ([(v,) for v in range(1, LATEST_SCHEMA + 1)], [("seed", "v1")])
    assert app2.test_client().get("/v1/health").get_json()["schema_version"] == LATEST_SCHEMA


def test_concurrent_migrations_single_version(tmp_path):
    db_path = tmp_path / "data" / "c.db"
    barrier = threading.Barrier(4)
    results, errors = [], []

    def work():
        try:
            barrier.wait()
            results.append(run_migrations(db_path))
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=work) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors
    assert results == [LATEST_SCHEMA] * 4
    assert _seed_rows(db_path) == ([(v,) for v in range(1, LATEST_SCHEMA + 1)], [("seed", "v1")])


def test_default_app_data_dir_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("CUNYANIMATE_APP_DATA", str(tmp_path / "x"))
    assert default_app_data_dir() == tmp_path / "x"
    monkeypatch.delenv("CUNYANIMATE_APP_DATA")
    assert default_app_data_dir().name == "CUNYAnimate-dev"
