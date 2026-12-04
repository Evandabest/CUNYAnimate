"""Shared fixtures for the CA-503 suite: profiles, two accounts with overlapping IDs, spy worker.

Profiles: `clean` is an empty app-data directory. `schema3` is a Wave 03 database (migrations
up to 3) that already holds the indexed synthetic stack PDF for account A. Set CA503_PROFILE to
run one profile only; the default runs both. The profile switch lives only in the CA-503 tests
because older tests assert empty-database counts.
"""

import copy
import io
import os
import sqlite3
from contextlib import contextmanager

import pytest

from cunyanimate_api import AppConfig, create_app, db as dbmod, ingest
from cunyanimate_api.fake_worker import FakeWorker

from .conftest import TOKEN
from .pdf_factory import make_pdf
from .test_documents import AUTH, activate, meta, post
from .test_jobs import build, hdr, media_dirs, new_job, query, run_in_thread, join, status, submit, video_count  # noqa: F401
from .test_previews import FIXTURE, preview, seed

PROFILES = [os.environ["CA503_PROFILE"]] if os.environ.get("CA503_PROFILE") else ["clean", "schema3"]

# Markers that must never appear in an error body, diagnostic event or log line.
QUESTION = FIXTURE["question"]
EXCERPT_MARKER = FIXTURE["documents"]["stack-lecture"]["pages"][2][:40]
B_MARKER = "BRAVOMARKER"
SCOPE_A, SCOPE_B = "scope-1", "scope-B-secret"


@contextmanager
def _wave3_migrations():
    real = dbmod._pending_files
    dbmod._pending_files = lambda: [(v, p) for v, p in real() if v <= 3]
    try:
        yield
    finally:
        dbmod._pending_files = real


def build_schema3_profile(cfg: AppConfig) -> None:
    cfg.app_data_dir.mkdir(parents=True, exist_ok=True)
    with _wave3_migrations():
        assert dbmod.run_migrations(cfg.db_path) == 3
    ingest.tmp_dir(cfg)
    spec = FIXTURE["documents"]["stack-lecture"]
    result = ingest.ingest_pdf(cfg, meta(doc="stack-lecture", rev=spec["revision"]), io.BytesIO(make_pdf(spec["pages"])))
    assert result["outcome"] == "indexed"


@pytest.fixture(params=PROFILES)
def profile(request):
    return request.param


@pytest.fixture
def cfg(profile, tmp_path):
    cfg = AppConfig(local_token=TOKEN, app_data_dir=tmp_path / "appdata", port=0)
    if profile == "schema3":
        build_schema3_profile(cfg)
    return cfg


class SpyWorker(FakeWorker):
    """Fake worker that keeps what the service handed it, so handoffs can be asserted."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.seen = []

    def run(self, ctx):
        self.seen.append({"snapshot": copy.deepcopy(ctx.snapshot), "links": dict(ctx.origin_links)})
        return super().run(ctx)


def docs_for_b():
    """Account B holds the same course, document ID and revision as A, with different page text."""
    docs = copy.deepcopy(FIXTURE["documents"])
    docs["stack-lecture"]["pages"][2] += " " + B_MARKER
    return docs


@pytest.fixture
def svc(cfg):
    """Service with account A active and the stack PDF indexed. Yields (app, client, manager, worker)."""
    app, client, manager, worker = build(cfg, SpyWorker())
    activate(client, "acct-1", SCOPE_A)
    seed(client, scope=SCOPE_A)
    yield app, client, manager, worker
    manager.shutdown()


@pytest.fixture
def svc2(svc):
    """Account B active on the same course ID, document ID and revision as A."""
    app, client, manager, worker = svc
    activate(client, "acct-2", SCOPE_B)
    seed(client, account="acct-2", scope=SCOPE_B, docs=docs_for_b())
    return svc


def finish_job(client, manager, scope=SCOPE_A):
    """Create a job from a fresh preview and run it in the calling thread. Returns (job_id, video)."""
    job_id = new_job(client, scope=scope)
    assert manager.run_one() is True
    assert status(client, job_id, scope).get_json()["state"] == "completed"
    video = client.get("/v1/videos", headers=hdr(scope)).get_json()["videos"][0]
    return job_id, video


def rows(cfg, sql, args=()):
    conn = sqlite3.connect(cfg.db_path)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()
