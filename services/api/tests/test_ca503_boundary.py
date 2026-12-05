"""CA-503: loopback service boundary. Authentication, account scope, host binding, safe errors."""

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from cunyanimate_api import AppConfig, create_app, previews
from cunyanimate_api.config import ConfigError

from .ca503_support import (EXCERPT_MARKER, QUESTION, SCOPE_A, SCOPE_B, SpyWorker, build, cfg, finish_job,  # noqa: F401
                            profile, svc, svc2)
from .conftest import TOKEN
from .pdf_factory import make_pdf
from .test_contracts import REGISTRY, SCHEMAS
from .test_documents import AUTH, activate, meta

ERROR_V = Draft202012Validator(SCHEMAS["service-error"], registry=REGISTRY)
API_DIR = Path(__file__).resolve().parents[1]

# One valid request per route, so a rejection is caused by the boundary and not by a bad body.
PREVIEW_BODY = {"contract_version": "1.0.0", "course_id": "course-1", "question": QUESTION}


def _upload():
    return {"metadata": json.dumps(meta()), "file": (io.BytesIO(make_pdf(["page one text"])), "x.pdf", "application/pdf")}


REQUESTS = {
    "fixture_ping": ("GET", "/v1/fixture/ping", {}),
    "account_scope": ("POST", "/v1/account-scope", {"json": {
        "contract_version": "1.0.0", "action": "activate", "account_id": "acct-9", "scope_token": "scope-9"}}),
    "documents": ("POST", "/v1/documents", {"data": "upload", "content_type": "multipart/form-data"}),
    "indexed_documents": ("GET", "/v1/documents?course_id=course-1", {}),
    "create_preview": ("POST", "/v1/previews", {"json": PREVIEW_BODY}),
    "source_cache": ("POST", "/v1/source-cache", {"json": {"contract_version": "1.0.0", "action": "clear"}}),
    "create_job": ("POST", "/v1/jobs", {"json": {"contract_version": "1.0.0", "preview_id": "p-none"}}),
    "get_job": ("GET", "/v1/jobs/j-none", {}),
    "cancel_job": ("POST", "/v1/jobs/j-none/cancel", {}),
    "retry_job": ("POST", "/v1/jobs/j-none/retry", {}),
    "list_videos": ("GET", "/v1/videos", {}),
    "get_video": ("GET", "/v1/videos/v-none", {}),
    "video_media": ("GET", "/v1/videos/v-none/media/video", {}),
    "delete_video": ("DELETE", "/v1/videos/v-none", {}),
    "rename_video": ("PATCH", "/v1/videos/v-none", {"json": {"contract_version": "1.0.0", "title": "New"}}),
    "get_study": ("GET", "/v1/videos/v-none/study/notes", {}),
    "study_pdf": ("GET", "/v1/videos/v-none/study/notes/pdf", {}),
    "write_study": ("POST", "/v1/videos/v-none/study", {"json": {"contract_version": "1.0.0", "kind": "notes"}}),
}
# Routes that read the account scope header. The others only need the bearer token (or nothing).
SCOPED = {name for name in REQUESTS if name not in ("fixture_ping", "account_scope")}


def send(client, name, headers):
    method, path, kw = REQUESTS[name]
    kw = dict(kw)
    if kw.get("data") == "upload":
        kw["data"] = _upload()
    return client.open(path, method=method, headers=headers, **kw)


def assert_safe(resp, cfg=None, extra=()):
    """The body is a contract error with no token, scope token, question, excerpt, path or exception text."""
    text = resp.get_data(as_text=True)
    ERROR_V.validate(resp.get_json())
    forbidden = [TOKEN, SCOPE_A, SCOPE_B, QUESTION, EXCERPT_MARKER, "Traceback", "sqlite", ".py", "/private", "/var/", "/tmp", *extra]
    if cfg is not None:
        forbidden.append(str(cfg.app_data_dir))
    for item in forbidden:
        assert item not in text, item


def test_every_route_is_covered(svc):
    app = svc[0]
    endpoints = {r.endpoint for r in app.url_map.iter_rules() if r.endpoint not in ("static", "health")}
    assert endpoints == set(REQUESTS)


@pytest.mark.parametrize("header", [
    pytest.param(None, id="missing"),
    pytest.param("", id="empty"),
    pytest.param("Bearer", id="no-token"),
    pytest.param("Bearer ", id="blank-token"),
    pytest.param("Bearer wrong-token", id="wrong-token"),
    pytest.param(f"Bearer {TOKEN}x", id="token-plus-suffix"),
    pytest.param(f"Bearer {TOKEN[:-1]}", id="token-minus-char"),
    pytest.param(f"bearer {TOKEN}", id="lowercase-scheme"),
    pytest.param(f"Basic {TOKEN}", id="wrong-scheme-basic"),
    pytest.param(f"Token {TOKEN}", id="wrong-scheme-token"),
    pytest.param(TOKEN, id="no-scheme"),
    pytest.param(f"Bearer  {TOKEN}", id="double-space"),
    pytest.param(f"Bearer {TOKEN.upper()}", id="wrong-case"),
])
def test_bad_credentials_get_401_on_every_route(svc, cfg, header):
    app, client, manager, worker = svc
    for name in REQUESTS:
        headers = {"X-Account-Scope": SCOPE_A}  # a valid scope never substitutes for the token
        if header is not None:
            headers["Authorization"] = header
        resp = send(client, name, headers)
        assert resp.status_code == 401, (name, resp.status_code)
        assert resp.get_json()["error"]["code"] == "unauthorized"
        assert_safe(resp, cfg)


def test_bad_credentials_do_not_change_state(svc, cfg):
    app, client, manager, worker = svc
    before = svc[2].library.list("acct-1"), manager.scopes.active_accounts()
    for name in REQUESTS:
        send(client, name, {"Authorization": "Bearer nope", "X-Account-Scope": SCOPE_A})
    assert (manager.library.list("acct-1"), manager.scopes.active_accounts()) == before


@pytest.mark.parametrize("scope", [None, "", "unknown-scope", SCOPE_A + "x", SCOPE_A.upper()],
                         ids=["missing", "empty", "unknown", "suffix", "case"])
def test_missing_or_invalid_scope_gets_403_on_every_scoped_route(svc, cfg, scope):
    app, client, manager, worker = svc
    for name in sorted(SCOPED):
        headers = dict(AUTH)
        if scope is not None:
            headers["X-Account-Scope"] = scope
        resp = send(client, name, headers)
        assert resp.status_code == 403, (name, resp.status_code)
        assert resp.get_json()["error"]["code"] == "account_scope_inactive", name
        assert_safe(resp, cfg)


def test_invalidated_scope_gets_403_on_every_scoped_route_and_old_token_stays_dead(svc, cfg):
    app, client, manager, worker = svc
    for reason in ("sign_out", "session_expired", "account_switch", "shutdown"):
        client.post("/v1/account-scope", headers=AUTH, json={
            "contract_version": "1.0.0", "action": "activate", "account_id": "acct-1", "scope_token": SCOPE_A})
        client.post("/v1/account-scope", headers=AUTH, json={
            "contract_version": "1.0.0", "action": "invalidate", "account_id": "acct-1", "reason": reason})
        for name in sorted(SCOPED):
            resp = send(client, name, {**AUTH, "X-Account-Scope": SCOPE_A})
            assert resp.status_code == 403, (reason, name)
            assert resp.get_json()["error"]["code"] == "account_scope_inactive"
            assert_safe(resp, cfg)


def test_scope_of_another_account_is_never_accepted_for_foreign_resources(svc2, cfg):
    app, client, manager, worker = svc2
    # Account B's valid scope cannot upload a document claimed for account A.
    r = client.post("/v1/documents", headers={**AUTH, "X-Account-Scope": SCOPE_B}, data={
        "metadata": json.dumps(meta(account="acct-1", doc="stack-lecture")),
        "file": (io.BytesIO(make_pdf(["x"])), "x.pdf", "application/pdf")}, content_type="multipart/form-data")
    assert r.status_code == 403 and r.get_json()["error"]["code"] == "account_scope_mismatch"
    assert_safe(r, cfg)
    # A scope token cannot be re-bound to another account.
    r = client.post("/v1/account-scope", headers=AUTH, json={
        "contract_version": "1.0.0", "action": "activate", "account_id": "acct-2", "scope_token": SCOPE_A})
    assert r.status_code == 403 and r.get_json()["error"]["code"] == "account_scope_mismatch"
    assert_safe(r, cfg)
    assert manager.scopes.account_for(SCOPE_A) == "acct-1"


@pytest.mark.parametrize("body", [
    None, [], {}, {"contract_version": "9.9.9", "action": "activate", "account_id": "a", "scope_token": "t"},
    {"contract_version": "1.0.0", "action": "activate", "account_id": "", "scope_token": "t"},
    {"contract_version": "1.0.0", "action": "activate", "account_id": "a", "scope_token": ""},
    {"contract_version": "1.0.0", "action": "activate", "account_id": "a", "scope_token": "t", "extra": 1},
    {"contract_version": "1.0.0", "action": "invalidate", "account_id": "a", "reason": "because"},
    {"contract_version": "1.0.0", "action": "wipe", "account_id": "a"},
    {"contract_version": "1.0.0", "action": "activate", "account_id": 5, "scope_token": "t"},
])
def test_account_scope_rejects_malformed_bodies_safely(svc, cfg, body):
    app, client, manager, worker = svc
    resp = client.post("/v1/account-scope", headers=AUTH, json=body) if body is not None else \
        client.post("/v1/account-scope", headers=AUTH, data="not json", content_type="application/json")
    assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "invalid_request"
    assert_safe(resp, cfg)
    assert manager.scopes.active_accounts() == ["acct-1"]


@pytest.mark.parametrize("host", ["0.0.0.0", "::", "192.168.1.20", "10.0.0.5", "example.com", "localhost.evil.test",
                                  "127.0.0.1.evil.test", "", "LOCALHOST"])
def test_non_loopback_host_is_refused(tmp_path, host):
    with pytest.raises(ConfigError):
        AppConfig(local_token=TOKEN, app_data_dir=tmp_path, host=host)


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost"])
def test_loopback_hosts_are_accepted(tmp_path, host):
    assert AppConfig(local_token=TOKEN, app_data_dir=tmp_path, host=host).host == host


def test_launch_with_non_loopback_host_exits_without_listening_or_leaking_the_token(tmp_path):
    env = {**os.environ, "CUNYANIMATE_HOST": "0.0.0.0", "CUNYANIMATE_LOCAL_TOKEN": TOKEN,
           "CUNYANIMATE_APP_DATA": str(tmp_path / "data"), "CUNYANIMATE_PORT": "0"}
    done = subprocess.run([sys.executable, "-m", "cunyanimate_api"], cwd=API_DIR, env=env,
                          capture_output=True, text=True, timeout=30)
    assert done.returncode != 0
    assert "listening" not in done.stdout
    assert TOKEN not in done.stdout + done.stderr
    assert not (tmp_path / "data").exists()  # refused before any profile data was created


def test_config_repr_hides_the_token(tmp_path):
    assert TOKEN not in repr(AppConfig(local_token=TOKEN, app_data_dir=tmp_path))


def test_foreign_host_header_still_needs_the_token(svc):
    """There is no Host allowlist (open question). The bearer token is the control."""
    client = svc[1]
    assert client.get("/v1/videos", headers={"Host": "attacker.example", "X-Account-Scope": SCOPE_A}).status_code == 401
    health = client.get("/v1/health", headers={"Host": "attacker.example"}).get_json()
    assert set(health) == {"status", "contract_version", "schema_version"}


def test_error_bodies_never_contain_paths_questions_excerpts_or_tokens(svc2, cfg):
    app, client, manager, worker = svc2
    a = {**AUTH, "X-Account-Scope": SCOPE_A}
    pid = client.post("/v1/previews", headers=a, json=PREVIEW_BODY).get_json()["preview_id"]
    job_id = client.post("/v1/jobs", headers=a, json={"contract_version": "1.0.0", "preview_id": pid}).get_json()["job_id"]
    manager.run_one()
    video_id = client.get("/v1/videos", headers=a).get_json()["videos"][0]["video_id"]
    b = {**AUTH, "X-Account-Scope": SCOPE_B}
    cases = [
        client.get(f"/v1/jobs/{job_id}", headers=b),
        client.post(f"/v1/jobs/{job_id}/cancel", headers=b),
        client.post(f"/v1/jobs/{job_id}/retry", headers=b),
        client.get(f"/v1/videos/{video_id}", headers=b),
        client.get(f"/v1/videos/{video_id}/media/video", headers=b),
        client.delete(f"/v1/videos/{video_id}", headers=b),
        client.post("/v1/jobs", headers=b, json={"contract_version": "1.0.0", "preview_id": pid}),
        client.post(f"/v1/jobs/{job_id}/cancel", headers=a),  # already finished
        client.get(f"/v1/videos/{video_id}/media/source", headers=a),
        client.get(f"/v1/videos/{video_id}/media/..%2F..%2Fcunyanimate.db", headers=a),
        client.post("/v1/previews", headers=a, json={**PREVIEW_BODY, "question": "zzzzqqqq nothing matches"}),
        client.post("/v1/previews", headers=a, json={**PREVIEW_BODY, "unknown": 1}),
        client.post("/v1/previews", headers=a, data="{", content_type="application/json"),
        client.post("/v1/jobs", headers=a, json={"contract_version": "1.0.0", "preview_id": ["x"]}),
        client.get("/v1/no-such-route", headers=a),
        client.put("/v1/videos", headers=a),
    ]
    for resp in cases:
        assert resp.status_code >= 400
        assert_safe(resp, cfg, extra=("BRAVOMARKER",))


def test_unhandled_exception_returns_a_generic_error(svc, cfg, monkeypatch):
    app, client, manager, worker = svc
    leak = f"{cfg.app_data_dir}/secret.db {QUESTION} {EXCERPT_MARKER} {TOKEN} {SCOPE_A}"

    def boom(*args, **kwargs):
        raise RuntimeError(leak)

    monkeypatch.setattr(previews, "create_preview", boom)
    resp = client.post("/v1/previews", headers={**AUTH, "X-Account-Scope": SCOPE_A}, json=PREVIEW_BODY)
    assert resp.status_code == 500 and resp.get_json()["error"]["code"] == "internal_error"
    assert_safe(resp, cfg)
    assert resp.headers["X-Request-ID"] == resp.get_json()["error"]["request_id"]


def test_oversized_upload_is_refused_without_echoing_content(svc, cfg):
    app, client, manager, worker = svc
    small = AppConfig(local_token=TOKEN, app_data_dir=cfg.app_data_dir, port=0, max_pdf_bytes=2048)
    client2 = create_app(small).test_client()
    activate(client2, "acct-1", SCOPE_A)
    resp = client2.post("/v1/documents", headers={**AUTH, "X-Account-Scope": SCOPE_A}, data={
        "metadata": json.dumps(meta()), "file": (io.BytesIO(b"%PDF-" + b"x" * 400_000), "x.pdf", "application/pdf")},
        content_type="multipart/form-data")
    assert resp.status_code == 413 and resp.get_json()["error"]["code"] == "pdf_too_large"
    assert_safe(resp, cfg)
