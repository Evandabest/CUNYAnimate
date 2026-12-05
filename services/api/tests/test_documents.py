import io
import json
import sqlite3
from pathlib import Path

import pytest

from cunyanimate_api import AppConfig, create_app, ingest
from cunyanimate_api.ingest import search

from .conftest import LATEST_SCHEMA, TOKEN
from .pdf_factory import make_encrypted_pdf, make_pdf

AUTH = {"Authorization": f"Bearer {TOKEN}"}
FIXTURE_META = json.loads(
    (Path(__file__).resolve().parents[3] / "packages/contracts/fixtures/v1/valid/source-metadata-basic.json").read_text()
)
SECRET_TEXT = "ZEBRAQUOKKA"


def meta(account="acct-1", course="course-1", doc="doc-1", rev="rev-1"):
    m = dict(FIXTURE_META)
    m.update(account_id=account, course_id=course, document_id=doc, source_revision=rev)
    m.pop("size_bytes", None)
    return m


def activate(client, account="acct-1", token="scope-1"):
    r = client.post(
        "/v1/account-scope", headers=AUTH,
        json={"contract_version": "1.0.0", "action": "activate", "account_id": account, "scope_token": token},
    )
    assert r.status_code == 200


def post(client, pdf, m=None, scope="scope-1", auth=True, metadata_raw=None):
    headers = dict(AUTH) if auth else {}
    if scope:
        headers["X-Account-Scope"] = scope
    data = {"metadata": metadata_raw if metadata_raw is not None else json.dumps(m or meta())}
    if pdf is not None:
        data["file"] = (io.BytesIO(pdf), "x.pdf", "application/pdf")
    return client.post("/v1/documents", headers=headers, data=data, content_type="multipart/form-data")


def counts(config):
    conn = sqlite3.connect(config.db_path)
    try:
        return tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("documents", "revisions", "chunks"))
    finally:
        conn.close()


def tmp_files(config):
    return list((config.app_data_dir / "tmp").iterdir())


@pytest.fixture
def scoped(client):
    activate(client)
    return client


# ---- migration -------------------------------------------------------------

def test_migration_0002_creates_tables_and_fts(config, app):
    conn = sqlite3.connect(config.db_path)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert {"documents", "revisions", "chunks", "chunks_fts"} <= names
    assert conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == LATEST_SCHEMA
    conn.close()
    create_app(config)  # re-run is a no-op


# ---- auth and scope --------------------------------------------------------

def test_documents_requires_bearer_token(scoped):
    assert post(scoped, make_pdf(["a"]), auth=False).status_code == 401


def test_documents_requires_active_scope(client):
    r = post(client, make_pdf(["a"]))
    assert r.status_code == 403 and r.get_json()["error"]["code"] == "account_scope_inactive"


def test_scope_mismatch_and_invalidate(scoped):
    r = post(scoped, make_pdf(["a"]), m=meta(account="other"))
    assert r.get_json()["error"]["code"] == "account_scope_mismatch"
    scoped.post("/v1/account-scope", headers=AUTH, json={
        "contract_version": "1.0.0", "action": "invalidate", "account_id": "acct-1", "reason": "sign_out"})
    r = post(scoped, make_pdf(["a"]))
    assert r.get_json()["error"]["code"] == "account_scope_inactive"


def test_scope_endpoint_rejects_bad_body(client):
    r = client.post("/v1/account-scope", headers=AUTH, json={"action": "activate"})
    assert r.status_code == 400 and r.get_json()["error"]["code"] == "invalid_request"


@pytest.mark.parametrize("mutate", [
    lambda m: m.pop("course_id"),
    lambda m: m.update(document_id=""),
    lambda m: m.update(source_link="not a uri"),
    lambda m: m.update(extra="x"),
    lambda m: m.update(contract_version="2.0.0"),
])
def test_invalid_metadata_rejected_before_parsing(scoped, config, mutate):
    m = meta()
    mutate(m)
    r = post(scoped, make_pdf(["a"]), m=m)
    assert r.status_code == 400 and r.get_json()["error"]["code"] == "invalid_request"
    assert counts(config) == (0, 0, 0) and tmp_files(config) == []


def test_non_json_metadata_and_missing_file(scoped):
    assert post(scoped, make_pdf(["a"]), metadata_raw="{nope").get_json()["error"]["code"] == "invalid_request"
    assert post(scoped, None).get_json()["error"]["code"] == "invalid_request"


# ---- page provenance -------------------------------------------------------

def test_page_provenance(scoped, config):
    pdf = make_pdf(["Introduction to limits", f"The {SECRET_TEXT} theorem appears here"])
    r = post(scoped, pdf)
    body = r.get_json()
    assert r.status_code == 200
    assert body["outcome"] == "indexed" and body["source_revision"] == "rev-1"
    assert body["document_id"] == "doc-1" and body["page_count"] == 2 and len(body["content_hash"]) == 64
    hits = search(config.db_path, "acct-1", "course-1", SECRET_TEXT)
    assert len(hits) == 1
    assert (hits[0]["document_id"], hits[0]["source_revision"], hits[0]["page"]) == ("doc-1", "rev-1", 2)
    assert search(config.db_path, "acct-1", "course-1", "limits")[0]["page"] == 1


def test_fts_rowid_maps_to_chunk(scoped, config):
    post(scoped, make_pdf(["alpha beta", "gamma delta"]))
    conn = sqlite3.connect(config.db_path)
    rows = conn.execute("SELECT rowid FROM chunks_fts WHERE chunks_fts MATCH 'gamma'").fetchall()
    chunk = conn.execute("SELECT page, text FROM chunks WHERE id = ?", (rows[0][0],)).fetchone()
    assert chunk == (2, "gamma delta")


def test_chunks_never_cross_pages(tmp_path):
    small = AppConfig(local_token=TOKEN, app_data_dir=tmp_path / "d", port=0, chunk_chars=20)
    c = create_app(small).test_client()
    activate(c)
    post(c, make_pdf(["one two three four five six seven", "eight nine ten"]))
    conn = sqlite3.connect(small.db_path)
    rows = conn.execute("SELECT page, text FROM chunks ORDER BY page, chunk_index").fetchall()
    assert all(len(t) <= 20 for _, t in rows)
    assert {p for p, t in rows if "eight" in t} == {2}
    assert {p for p, t in rows if "one" in t} == {1}
    assert len(rows) >= 3


# ---- repeat ingestion ------------------------------------------------------

def test_repeat_identical_is_unchanged_without_new_chunks(scoped, config):
    pdf = make_pdf(["first page", "second page"])
    first = post(scoped, pdf).get_json()
    before = counts(config)
    second = post(scoped, pdf).get_json()
    assert second["outcome"] == "unchanged"
    assert second["content_hash"] == first["content_hash"] and second["source_revision"] == "rev-1"
    assert counts(config) == before


def test_changed_bytes_replace_searchable_revision(scoped, config):
    post(scoped, make_pdf(["old content", f"{SECRET_TEXT} lives here"]))
    r = post(scoped, make_pdf(["new content", "freshphrase on page two"]), m=meta(rev="rev-2"))
    assert r.get_json()["outcome"] == "updated" and r.get_json()["source_revision"] == "rev-2"
    assert search(config.db_path, "acct-1", "course-1", SECRET_TEXT) == []
    hit = search(config.db_path, "acct-1", "course-1", "freshphrase")[0]
    assert (hit["source_revision"], hit["page"]) == ("rev-2", 2)
    docs, revs, _ = counts(config)
    assert (docs, revs) == (1, 1)


def test_same_revision_id_with_different_bytes_conflicts(scoped, config):
    post(scoped, make_pdf(["alpha"]))
    r = post(scoped, make_pdf(["beta"]))
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "revision_conflict"
    assert search(config.db_path, "acct-1", "course-1", "alpha")


# ---- atomic update ---------------------------------------------------------

@pytest.mark.parametrize("stage", ["after_chunks", "after_pointer"])
def test_write_failure_keeps_previous_revision(scoped, config, monkeypatch, stage):
    post(scoped, make_pdf(["stable", "keepme phrase"]))
    before = counts(config)

    def boom(s):
        if s == stage:
            raise RuntimeError("injected")

    monkeypatch.setattr(ingest, "_fault_point", boom)
    r = post(scoped, make_pdf(["changed", "other words"]), m=meta(rev="rev-2"))
    assert r.status_code == 500 and r.get_json()["error"]["code"] == "internal_error"
    assert "injected" not in r.get_data(as_text=True)
    assert counts(config) == before
    hit = search(config.db_path, "acct-1", "course-1", "keepme")
    assert [(h["source_revision"], h["page"]) for h in hit] == [("rev-1", 2)]
    assert search(config.db_path, "acct-1", "course-1", "changed") == []
    assert tmp_files(config) == []
    monkeypatch.undo()
    assert post(scoped, make_pdf(["changed", "other words"]), m=meta(rev="rev-2")).get_json()["outcome"] == "updated"


def test_extraction_failure_keeps_previous_revision(scoped, config, monkeypatch):
    post(scoped, make_pdf(["stable", "keepme phrase"]))
    before = counts(config)
    real = ingest.extract_pages

    def fail(*a, **k):
        raise RuntimeError("parser exploded")

    monkeypatch.setattr(ingest, "extract_pages", fail)
    r = post(scoped, make_pdf(["changed"]), m=meta(rev="rev-2"))
    assert r.status_code == 500
    assert counts(config) == before and tmp_files(config) == []
    assert search(config.db_path, "acct-1", "course-1", "keepme")[0]["source_revision"] == "rev-1"


# ---- input failures --------------------------------------------------------

def assert_failure(r, status, code, config):
    assert r.status_code == status
    err = r.get_json()["error"]
    assert err["code"] == code and err["message"] and err["request_id"]
    text = r.get_data(as_text=True)
    assert SECRET_TEXT not in text and str(config.app_data_dir) not in text
    assert tmp_files(config) == []
    assert counts(config) == (0, 0, 0)


def test_malformed(scoped, config):
    assert_failure(post(scoped, b"%PDF-1.4\n garbage with no structure"), 422, "pdf_malformed", config)
    assert_failure(post(scoped, b"plain text, not a pdf"), 422, "pdf_malformed", config)
    assert_failure(post(scoped, b""), 422, "pdf_malformed", config)
    truncated = make_pdf([f"{SECRET_TEXT} page"])[:150]
    assert_failure(post(scoped, truncated), 422, "pdf_malformed", config)


def test_encrypted(scoped, config):
    assert_failure(post(scoped, make_encrypted_pdf([SECRET_TEXT])), 422, "pdf_encrypted", config)


def test_image_only(scoped, config):
    assert_failure(post(scoped, make_pdf(["", ""])), 422, "pdf_image_only", config)


def test_oversized_bytes(tmp_path):
    cfg = AppConfig(local_token=TOKEN, app_data_dir=tmp_path / "d", port=0, max_pdf_bytes=2000)
    c = create_app(cfg).test_client()
    activate(c)
    assert_failure(post(c, make_pdf([SECRET_TEXT + " " + "x " * 2000])), 413, "pdf_too_large", cfg)


def test_oversized_pages(tmp_path):
    cfg = AppConfig(local_token=TOKEN, app_data_dir=tmp_path / "d", port=0, max_pdf_pages=2)
    c = create_app(cfg).test_client()
    activate(c)
    assert_failure(post(c, make_pdf([SECRET_TEXT, "b", "c"])), 413, "pdf_too_many_pages", cfg)


def test_default_has_no_size_or_page_limit(tmp_path):
    cfg = AppConfig(local_token=TOKEN, app_data_dir=tmp_path / "d", port=0)
    assert cfg.max_pdf_bytes is None and cfg.max_pdf_pages is None
    c = create_app(cfg).test_client()
    assert c.application.config["MAX_CONTENT_LENGTH"] is None
    activate(c)
    # Larger than the former 300-page cap and far past the small caps tested above.
    r = post(c, make_pdf([f"slide {n} " + "x " * 400 for n in range(320)]))
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["page_count"] == 320


def test_failed_update_input_keeps_previous_revision(scoped, config):
    post(scoped, make_pdf(["good page", "keepme"]))
    r = post(scoped, b"%PDF-1.4 broken", m=meta(rev="rev-2"))
    assert r.status_code == 422
    assert search(config.db_path, "acct-1", "course-1", "keepme")[0]["source_revision"] == "rev-1"
    assert tmp_files(config) == []


def test_config_rejects_bad_limits(tmp_path):
    from cunyanimate_api import ConfigError
    with pytest.raises(ConfigError):
        AppConfig(local_token="t", app_data_dir=tmp_path, max_pdf_bytes=0)
    with pytest.raises(ConfigError):
        AppConfig(local_token="t", app_data_dir=tmp_path, max_pdf_pages=-1)


# ---- account isolation -----------------------------------------------------

def test_same_document_id_across_accounts_is_isolated(client, config):
    activate(client, "acct-1", "scope-1")
    activate(client, "acct-2", "scope-2")
    r1 = post(client, make_pdf(["alpha secretone"]), m=meta(account="acct-1"), scope="scope-1")
    r2 = post(client, make_pdf(["beta secrettwo"]), m=meta(account="acct-2"), scope="scope-2")
    assert r1.get_json()["outcome"] == r2.get_json()["outcome"] == "indexed"
    assert counts(config)[0] == 2
    assert search(config.db_path, "acct-1", "course-1", "secrettwo") == []
    assert search(config.db_path, "acct-2", "course-1", "secretone") == []
    assert search(config.db_path, "acct-1", "course-1", "secretone")
    # Account 2 cannot use account 1's scope token for its own documents.
    r = post(client, make_pdf(["x"]), m=meta(account="acct-2"), scope="scope-1")
    assert r.get_json()["error"]["code"] == "account_scope_mismatch"
    # Updating one account leaves the other intact.
    post(client, make_pdf(["gamma"]), m=meta(account="acct-1", rev="rev-2"), scope="scope-1")
    assert search(config.db_path, "acct-2", "course-1", "secrettwo")


def test_ordinary_pdf_sizes_are_not_rejected_by_the_form_parser(scoped):
    # Regression: MAX_FORM_MEMORY_SIZE=64 KiB tripped Werkzeug's multipart buffer on ~300 KB PDFs.
    for pages in (300, 900):
        pdf = make_pdf([f"slide {n} " + "x " * 400 for n in range(pages)])
        r = post(scoped, pdf, m=meta(doc=f"deck-{pages}"))
        assert r.status_code == 200, (len(pdf), r.get_json())


def test_oversized_metadata_field_is_rejected(scoped):
    r = post(scoped, make_pdf(["ok"]), metadata_raw="x" * (64 * 1024 + 1))
    assert r.status_code == 400 and r.get_json()["error"]["code"] == "invalid_request"
