"""CA-403: durable jobs, publication, recovery and library operations.

Tests are deterministic: they use events and barriers from the fake worker,
never sleeps. A job is driven with `manager.run_one()` in a thread the test
owns, or with real worker loops that the test waits on through
`manager.wait_terminal`.
"""

import json
import os
import sqlite3
import threading

import pytest
from jsonschema import Draft202012Validator, FormatChecker

import io

from cunyanimate_api import AppConfig, create_app, db as dbmod, ingest
from cunyanimate_api.fake_worker import FakeWorker
from cunyanimate_api.jobs import JobManager, STAGES

from .conftest import LATEST_SCHEMA, TOKEN
from .test_contracts import REGISTRY, SCHEMAS
from .pdf_factory import make_pdf
from .test_documents import AUTH, activate, meta, post
from .test_previews import FIXTURE, preview, seed

JOB_V = Draft202012Validator(SCHEMAS["job-status"], registry=REGISTRY, format_checker=FormatChecker())
OUT_V = Draft202012Validator(SCHEMAS["worker-output"], registry=REGISTRY)
ERROR_V = Draft202012Validator(SCHEMAS["service-error"], registry=REGISTRY)


class Crash(BaseException):
    """Stands in for a process death: nothing after it runs."""


def hdr(scope="scope-1"):
    return {**AUTH, "X-Account-Scope": scope}


def build(config, worker=None, **kw):
    worker = worker or FakeWorker()
    app = create_app(config, worker=worker, **kw)
    return app, app.test_client(), app.extensions["jobs"], worker


def query(config, sql, args=()):
    conn = sqlite3.connect(config.db_path)
    try:
        return conn.execute(sql, args).fetchall()
    finally:
        conn.close()


def submit(client, preview_id, scope="scope-1", **extra):
    return client.post("/v1/jobs", headers=hdr(scope),
                       json={"contract_version": "1.0.0", "preview_id": preview_id, **extra})


def status(client, job_id, scope="scope-1"):
    return client.get(f"/v1/jobs/{job_id}", headers=hdr(scope))


def new_job(client, scope="scope-1", **kw):
    pid = preview(client, scope=scope, **kw).get_json()["preview_id"]
    resp = submit(client, pid, scope)
    assert resp.status_code == 202, resp.get_json()
    return resp.get_json()["job_id"]


def run_in_thread(manager):
    thread = threading.Thread(target=manager.run_one)
    thread.start()
    return thread


def join(thread):
    thread.join(10)
    assert not thread.is_alive()


def stage_log(config, job_id):
    return [r[0] for r in query(config, "SELECT stage_detail FROM job_stage_log WHERE job_id = ? ORDER BY id", (job_id,))]


def media_dirs(config):
    root = config.media_dir
    return {name: sorted(p.name for p in (root / name).iterdir()) for name in ("videos", "staging", "work")}


def video_count(config):
    return query(config, "SELECT COUNT(*) FROM videos")[0][0]


@pytest.fixture
def env(config):
    app, client, manager, worker = build(config)
    activate(client)
    seed(client)
    yield app, client, manager, worker
    manager.shutdown()


@pytest.fixture
def two_accounts(env):
    app, client, manager, worker = env
    activate(client, "acct-2", "scope-2")
    seed(client, account="acct-2", scope="scope-2", course="course-2")
    return env


# ---- migration -----------------------------------------------------------------

def test_migration_0004_upgrades_schema_3_database(tmp_path):
    db_path = tmp_path / "old" / "cunyanimate.db"
    db_path.parent.mkdir()
    conn = sqlite3.connect(db_path, isolation_level=None)
    conn.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT)")
    for version, path in dbmod._pending_files():
        if version <= 3:
            for statement in dbmod._split_statements(path.read_text(encoding="utf-8")):
                conn.execute(statement)
            conn.execute("INSERT INTO schema_migrations VALUES (?, 'x')", (version,))
    conn.execute(
        "INSERT INTO previews VALUES ('p1','acct-1','course-1',NULL,'q','[]','2030-01-01T00:00:00+00:00',"
        "'2030-01-01T01:00:00+00:00',NULL)")
    conn.close()
    assert dbmod.run_migrations(db_path) == LATEST_SCHEMA
    assert dbmod.run_migrations(db_path) == LATEST_SCHEMA
    conn = sqlite3.connect(db_path)
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert {"jobs", "evidence_snapshots", "videos", "job_stage_log"} <= names
    assert conn.execute("SELECT preview_id FROM previews").fetchall() == [("p1",)]
    conn.close()


def test_schema_3_database_with_indexed_pdf_upgrades_and_generates(tmp_path, monkeypatch):
    cfg = AppConfig(local_token=TOKEN, app_data_dir=tmp_path / "wave3", port=0)
    cfg.app_data_dir.mkdir()
    real = dbmod._pending_files
    monkeypatch.setattr(dbmod, "_pending_files", lambda: [(v, p) for v, p in real() if v <= 3])
    assert dbmod.run_migrations(cfg.db_path) == 3  # a Wave 03 database
    ingest.tmp_dir(cfg)
    spec = FIXTURE["documents"]["stack-lecture"]
    result = ingest.ingest_pdf(cfg, meta(doc="stack-lecture", rev=spec["revision"]), io.BytesIO(make_pdf(spec["pages"])))
    assert result["outcome"] == "indexed"
    monkeypatch.undo()

    app, client, manager, _ = build(cfg)  # upgrades to 4 and reconciles an empty store
    assert client.get("/v1/health").get_json()["schema_version"] == LATEST_SCHEMA
    activate(client)
    new_job(client)
    manager.run_one()
    video = client.get("/v1/videos", headers=hdr()).get_json()["videos"][0]
    assert any(x["document_id"] == "stack-lecture" and x["page"] == 3 and x["source_revision"] == spec["revision"]
               for x in video["sources"])


# ---- queue and progress ----------------------------------------------------------

def test_job_id_returned_before_worker_starts_and_progress_is_persisted(env, config):
    app, client, manager, worker = env
    worker.block_at = "timing"
    job_id = new_job(client)
    body = status(client, job_id).get_json()
    JOB_V.validate(body)
    assert body["state"] == "queued" and body["stage"] is None and body["attempt"] == 1
    assert worker.calls == 0 and not worker.entered.is_set()

    thread = run_in_thread(manager)
    assert worker.entered.wait(10)
    body = status(client, job_id).get_json()
    JOB_V.validate(body)
    assert body["state"] == "running" and body["stage"] == "synthesis"  # timing maps to synthesis
    assert query(config, "SELECT stage_detail FROM jobs WHERE job_id = ?", (job_id,)) == [("timing",)]
    assert stage_log(config, job_id) == ["planning", "synthesis", "timing"]

    worker.release.set()
    join(thread)
    body = status(client, job_id).get_json()
    JOB_V.validate(body)
    assert body["state"] == "completed" and body["stage"] is None
    assert stage_log(config, job_id) == list(STAGES)
    assert video_count(config) == 1


def test_progress_survives_reopening_the_service(env, config):
    app, client, manager, worker = env
    worker.block_at = "rendering"
    job_id = new_job(client)
    thread = run_in_thread(manager)
    assert worker.entered.wait(10)

    app2, client2, manager2, _ = build(config)  # reopen on the same data directory
    activate(client2)
    body = status(client2, job_id).get_json()
    JOB_V.validate(body)
    assert body["state"] == "failed" and body["stage"] == "rendering"
    assert body["error"]["code"] == "job_interrupted"
    assert stage_log(config, job_id) == ["planning", "synthesis", "timing", "rendering"]

    worker.release.set()  # the old run finishes late: its result must not be accepted
    join(thread)
    assert status(client2, job_id).get_json()["state"] == "failed"
    assert video_count(config) == 0 and media_dirs(config)["videos"] == []


def test_end_to_end_with_worker_loops_and_library(config):
    app, client, manager, worker = build(config, start_workers=True)
    try:
        activate(client)
        seed(client)
        job_id = new_job(client)
        done = manager.wait_terminal("acct-1", job_id)
        assert done["state"] == "completed"
        videos = client.get("/v1/videos", headers=hdr()).get_json()["videos"]
        assert len(videos) == 1 and videos[0]["job_id"] == job_id
        video = videos[0]
        assert {(s["document_id"], s["page"]) for s in video["sources"]} >= {("stack-lecture", 3)}
        assert all(s["origin_link"] and s["source_revision"] for s in video["sources"])
        assert client.get(f"/v1/videos/{video['video_id']}", headers=hdr()).get_json() == {**video, "scenes": []}
        media = client.get(video["media"]["video"], headers=hdr())
        assert media.status_code == 200 and media.mimetype == "video/mp4"
        assert media.data.startswith(b"\x00\x00\x00\x18ftyp")
        captions = client.get(video["media"]["captions"], headers=hdr())
        assert captions.mimetype == "text/vtt" and captions.data.startswith(b"WEBVTT")
        # IDs only: the service never takes a client path.
        vid = video["video_id"]
        for bad in ("source", "../video", "video.mp4"):
            assert client.get(f"/v1/videos/{vid}/media/{bad}", headers=hdr()).status_code == 404
        assert client.get("/v1/videos/..%2f..%2fcunyanimate.db", headers=hdr()).status_code == 404
        rows = query(config, "SELECT video_path, captions_path, source_path FROM videos")[0]
        assert all(p.startswith(f"videos/{vid}/") and not os.path.isabs(p) for p in rows)
        # Delete removes both the row and the files.
        assert client.delete(f"/v1/videos/{vid}", headers=hdr()).status_code == 200
        assert client.get(f"/v1/videos/{vid}", headers=hdr()).status_code == 404
        assert client.get("/v1/videos", headers=hdr()).get_json()["videos"] == []
        assert video_count(config) == 0 and media_dirs(config)["videos"] == []
    finally:
        manager.shutdown()


def test_worker_concurrency_is_bounded(tmp_path):
    cfg = AppConfig(local_token=TOKEN, app_data_dir=tmp_path / "bounded", port=0, job_concurrency=2)
    lock, state = threading.Lock(), {"now": 0, "max": 0}
    two_in, gate = threading.Event(), threading.Event()

    class Counting(FakeWorker):
        def run(self, ctx):
            with lock:
                state["now"] += 1
                state["max"] = max(state["max"], state["now"])
                if state["now"] == 2:
                    two_in.set()
            gate.wait(10)
            try:
                return super().run(ctx)
            finally:
                with lock:
                    state["now"] -= 1

    app, client, manager, _ = build(cfg, Counting(), start_workers=True)
    try:
        activate(client)
        seed(client)
        ids = [new_job(client) for _ in range(3)]
        assert two_in.wait(10)
        states = sorted(r[0] for r in query(cfg, "SELECT state FROM jobs"))
        assert states == ["queued", "running", "running"]
        gate.set()
        assert all(manager.wait_terminal("acct-1", i)["state"] == "completed" for i in ids)
        assert state["max"] == 2
    finally:
        gate.set()
        manager.shutdown()


def test_queued_job_survives_restart_and_waits_for_an_active_scope(env, config):
    app, client, manager, worker = env
    job_id = new_job(client)
    app2, client2, manager2, worker2 = build(config)
    assert status(client2, "missing").status_code == 403  # scopes are not persisted
    assert manager2.run_one() is False and worker2.calls == 0  # no active account yet
    activate(client2)
    assert manager2.run_one() is True
    assert status(client2, job_id).get_json()["state"] == "completed"


def test_progress_must_move_forward(env, config):
    app, client, manager, _ = env

    class Backwards(FakeWorker):
        def run(self, ctx):
            ctx.progress("rendering")
            ctx.progress("synthesis")

    manager.worker = Backwards()
    job_id = new_job(client)
    manager.run_one()
    body = status(client, job_id).get_json()
    assert body["state"] == "failed" and body["error"]["code"] == "worker_failed"
    assert body["stage"] == "rendering" and video_count(config) == 0


# ---- stage failure -----------------------------------------------------------------

def test_narration_failure_reports_synthesis_error_and_never_renders(env, config):
    app, client, manager, worker = env
    worker.fail_at, worker.fail_code = "synthesis", "narration_failed"
    job_id = new_job(client)
    manager.run_one()
    body = status(client, job_id).get_json()
    JOB_V.validate(body)
    assert body["state"] == "failed" and body["stage"] == "synthesis"
    assert body["error"]["code"] == "narration_failed"
    assert stage_log(config, job_id) == ["planning", "synthesis"]  # no timing, no rendering
    assert video_count(config) == 0
    assert media_dirs(config) == {"videos": [], "staging": [], "work": []}


def test_worker_exception_text_is_never_stored(env, config):
    app, client, manager, _ = env

    class Leaky(FakeWorker):
        def run(self, ctx):
            raise RuntimeError("/Users/someone/secret.pdf why is the stack empty")

    manager.worker = Leaky()
    job_id = new_job(client)
    manager.run_one()
    body = status(client, job_id).get_json()
    assert body["error"]["code"] == "worker_failed"
    assert "secret" not in json.dumps(body) and "Users" not in json.dumps(body)
    assert "secret" not in json.dumps(query(config, "SELECT * FROM jobs"))


# ---- concurrent claim --------------------------------------------------------------

def test_two_worker_loops_cannot_claim_one_job(env, config):
    app, client, manager, worker = env
    other = JobManager(config, app.extensions["scopes"], worker)
    job_id = new_job(client)
    barrier, results = threading.Barrier(2), []

    def loop(m):
        barrier.wait()
        results.append(m.run_one())

    threads = [threading.Thread(target=loop, args=(m,)) for m in (manager, other)]
    for t in threads:
        t.start()
    for t in threads:
        join(t)
    assert sorted(results) == [False, True]
    assert worker.calls == 1
    assert video_count(config) == 1
    assert query(config, "SELECT COUNT(*) FROM videos WHERE job_id = ?", (job_id,)) == [(1,)]
    assert stage_log(config, job_id) == list(STAGES)


def test_claim_race_has_one_winner(env):
    app, client, manager, _ = env
    new_job(client)
    barrier, wins = threading.Barrier(8), []

    def claim():
        barrier.wait()
        wins.append(manager.claim())

    threads = [threading.Thread(target=claim) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        join(t)
    assert len([w for w in wins if w is not None]) == 1


# ---- cancellation and account scope -----------------------------------------------

def test_cancel_queued_job_takes_effect_immediately(env, config):
    app, client, manager, worker = env
    job_id = new_job(client)
    resp = client.post(f"/v1/jobs/{job_id}/cancel", headers=hdr())
    assert resp.status_code == 200
    JOB_V.validate(resp.get_json())
    assert resp.get_json()["state"] == "canceled"
    assert manager.run_one() is False and worker.calls == 0
    assert client.post(f"/v1/jobs/{job_id}/cancel", headers=hdr()).get_json()["state"] == "canceled"
    assert video_count(config) == 0


def test_cancel_running_job_signals_the_worker_and_publishes_nothing(env, config):
    app, client, manager, worker = env
    worker.block_at = "rendering"
    job_id = new_job(client)
    thread = run_in_thread(manager)
    assert worker.entered.wait(10)
    resp = client.post(f"/v1/jobs/{job_id}/cancel", headers=hdr())
    assert resp.get_json()["state"] == "canceled"
    worker.release.set()
    join(thread)
    assert status(client, job_id).get_json()["state"] == "canceled"
    assert video_count(config) == 0
    assert media_dirs(config) == {"videos": [], "staging": [], "work": []}


def test_cancel_after_completion_is_refused(env):
    app, client, manager, _ = env
    job_id = new_job(client)
    manager.run_one()
    resp = client.post(f"/v1/jobs/{job_id}/cancel", headers=hdr())
    assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "job_not_cancelable"
    assert status(client, job_id).get_json()["state"] == "completed"


def test_invalidating_the_account_before_the_worker_finishes_publishes_nothing(env, config):
    app, client, manager, worker = env
    worker.block_at, worker.honor_cancel = "rendering", False  # a worker that ignores the signal
    running = new_job(client)
    thread = run_in_thread(manager)
    assert worker.entered.wait(10)
    queued = new_job(client)
    resp = client.post("/v1/account-scope", headers=AUTH, json={
        "contract_version": "1.0.0", "action": "invalidate", "account_id": "acct-1", "reason": "account_switch"})
    assert resp.status_code == 200
    worker.release.set()
    join(thread)
    assert video_count(config) == 0
    assert media_dirs(config) == {"videos": [], "staging": [], "work": []}
    activate(client)  # a new session for the same account
    for job_id in (running, queued):
        assert status(client, job_id).get_json()["state"] == "canceled"
    assert manager.run_one() is False  # the queued job is not resurrected
    assert client.get("/v1/videos", headers=hdr()).get_json()["videos"] == []


def test_commit_rechecks_scope_even_without_the_invalidate_sweep(env, config):
    app, client, manager, worker = env
    worker.block_at, worker.honor_cancel = "rendering", False
    job_id = new_job(client)
    thread = run_in_thread(manager)
    assert worker.entered.wait(10)
    app.extensions["scopes"].invalidate("acct-1")  # scope gone, job row untouched
    worker.release.set()
    join(thread)
    assert video_count(config) == 0
    assert media_dirs(config) == {"videos": [], "staging": [], "work": []}
    assert query(config, "SELECT state FROM jobs WHERE job_id = ?", (job_id,)) == [("canceled",)]


def test_cross_account_reads_and_deletes_fail_safely(two_accounts, config):
    app, client, manager, _ = two_accounts
    job_id = new_job(client)
    manager.run_one()
    video_id = client.get("/v1/videos", headers=hdr()).get_json()["videos"][0]["video_id"]
    other = hdr("scope-2")
    assert status(client, job_id, "scope-2").status_code == 404
    assert status(client, job_id, "scope-2").get_json()["error"]["code"] == "job_not_found"
    assert client.post(f"/v1/jobs/{job_id}/cancel", headers=other).status_code == 404
    assert client.post(f"/v1/jobs/{job_id}/retry", headers=other).status_code == 404
    assert client.get(f"/v1/videos/{video_id}", headers=other).status_code == 404
    assert client.get(f"/v1/videos/{video_id}/media/video", headers=other).status_code == 404
    assert client.delete(f"/v1/videos/{video_id}", headers=other).status_code == 404
    assert client.get("/v1/videos", headers=other).get_json()["videos"] == []
    # Using another account's preview is indistinguishable from an unknown one.
    pid = preview(client).get_json()["preview_id"]
    resp = submit(client, pid, "scope-2")
    assert resp.status_code == 404 and resp.get_json()["error"]["code"] == "preview_not_found"
    # No scope, a stale scope and no token all fail before touching data.
    assert client.get("/v1/videos", headers=AUTH).status_code == 403
    assert client.get("/v1/videos", headers={**AUTH, "X-Account-Scope": "nope"}).status_code == 403
    assert client.get("/v1/videos", headers={"X-Account-Scope": "scope-1"}).status_code == 401
    # The owner still has the video and its files.
    assert client.get(f"/v1/videos/{video_id}", headers=hdr()).status_code == 200
    assert media_dirs(config)["videos"] == [video_id]


def test_job_requests_validate_input_and_course(env, config):
    app, client, manager, _ = env
    pid = preview(client).get_json()["preview_id"]
    for body in ({}, {"contract_version": "1.0.0"}, {"contract_version": "2", "preview_id": pid},
                 {"contract_version": "1.0.0", "preview_id": pid, "account_id": "acct-2"},
                 {"contract_version": "1.0.0", "preview_id": 7}):
        resp = client.post("/v1/jobs", headers=hdr(), json=body)
        assert resp.status_code == 400 and resp.get_json()["error"]["code"] == "invalid_request"
    assert submit(client, pid, course_id="other-course").status_code == 404  # mismatched course
    assert submit(client, "unknown").get_json()["error"]["code"] == "preview_not_found"
    assert query(config, "SELECT COUNT(*) FROM jobs") == [(0,)]
    assert submit(client, pid, course_id="course-1").status_code == 202


def test_job_and_snapshot_are_created_in_one_transaction(env, config):
    app, client, manager, _ = env
    conn = sqlite3.connect(config.db_path)
    conn.execute("CREATE TRIGGER boom BEFORE INSERT ON jobs BEGIN SELECT RAISE(ABORT, 'x'); END")
    conn.commit()
    conn.close()
    pid = preview(client).get_json()["preview_id"]
    resp = submit(client, pid)
    assert resp.status_code == 500 and "x" not in resp.get_json()["error"]["message"].split()
    assert query(config, "SELECT COUNT(*) FROM evidence_snapshots") == [(0,)]
    assert query(config, "SELECT COUNT(*) FROM jobs") == [(0,)]


def test_snapshot_keeps_the_approved_evidence(env, config):
    app, client, manager, _ = env
    body = preview(client).get_json()
    job_id = submit(client, body["preview_id"]).get_json()["job_id"]
    stored = json.loads(query(config, "SELECT s.approved_evidence_json FROM jobs j JOIN evidence_snapshots s "
                                      "ON s.snapshot_id = j.snapshot_id WHERE j.job_id = ?", (job_id,))[0][0])
    Draft202012Validator(SCHEMAS["approved-evidence"], registry=REGISTRY, format_checker=FormatChecker()).validate(stored)
    assert [(e["document_id"], e["source_revision"], e["page"], e["text"]) for e in stored["excerpts"]] == \
           [(e["document_id"], e["source_revision"], e["page"], e["text"]) for e in body["excerpts"]]


# ---- publication validation ---------------------------------------------------------

def _drop_video(manifest, ws):
    (ws / "lesson.mp4").unlink()


def _empty_video(manifest, ws):
    (ws / "lesson.mp4").write_bytes(b"")


def _escape(manifest, ws):
    manifest["artifacts"]["video"]["path"] = "../escape.mp4"


def _symlink_out(manifest, ws):
    outside = ws.parent.parent / "outside.mp4"
    outside.write_bytes(b"not yours")
    (ws / "lesson.mp4").unlink()
    (ws / "lesson.mp4").symlink_to(outside)


def _other_job(manifest, ws):
    manifest["job_id"] = "someone-else"


def _extra_field(manifest, ws):
    manifest["debug"] = True


@pytest.mark.parametrize("mutate", [_drop_video, _empty_video, _escape, _symlink_out, _other_job, _extra_field])
def test_invalid_worker_output_is_never_published(env, config, mutate):
    app, client, manager, worker = env
    worker.mutate = mutate
    job_id = new_job(client)
    manager.run_one()
    body = status(client, job_id).get_json()
    JOB_V.validate(body)
    assert body["state"] == "failed" and body["error"]["code"] == "output_invalid"
    assert body["stage"] == "validation"
    assert video_count(config) == 0
    assert media_dirs(config) == {"videos": [], "staging": [], "work": []}


def test_valid_manifest_matches_the_worker_output_contract(env):
    app, client, manager, worker = env
    seen = []
    worker.mutate = lambda manifest, ws: seen.append(json.loads(json.dumps(manifest)))
    new_job(client)
    manager.run_one()
    OUT_V.validate(seen[0])
    ca304_keys = {"schema_version", "script_revision", "sources", "scenes", "artifacts"}
    # The service stores the worker's source file as-is; it only needs to exist and be non-empty.
    assert ca304_keys <= set(json.loads((manager.paths.videos / os.listdir(manager.paths.videos)[0] / "source.json").read_text()))


# ---- recovery ------------------------------------------------------------------------

@pytest.mark.parametrize("point,where", [("after_stage", "staging"), ("after_move", "videos")])
def test_interruption_before_database_publication_is_reconciled(env, config, point, where):
    app, client, manager, worker = env

    def hook(p):
        if p == point:
            raise Crash()

    manager._hook = hook
    job_id = new_job(client)
    with pytest.raises(Crash):
        manager.run_one()
    assert query(config, "SELECT state FROM jobs WHERE job_id = ?", (job_id,)) == [("running",)]
    assert len(media_dirs(config)[where]) == 1 and video_count(config) == 0

    app2, client2, manager2, _ = build(config)  # restart
    assert app2.config["RECONCILE_SUMMARY"]["jobs_interrupted"] == 1
    assert media_dirs(config) == {"videos": [], "staging": [], "work": []}
    activate(client2)
    body = status(client2, job_id).get_json()
    JOB_V.validate(body)
    assert body["state"] == "failed" and body["error"]["code"] == "job_interrupted"
    assert client2.get("/v1/videos", headers=hdr()).get_json()["videos"] == []
    # Restart rotates the scope and requires a fresh source approval.
    retry = client2.post(f"/v1/jobs/{job_id}/retry", headers=hdr())
    assert retry.status_code == 409
    assert retry.get_json()["error"]["code"] == "preview_refresh_required"
    replacement = new_job(client2)
    assert manager2.run_one() is True
    assert status(client2, replacement).get_json()["state"] == "completed"
    assert video_count(config) == 1


def test_cache_clear_cancels_unfinished_jobs_and_keeps_published_video(env, config):
    _, client, manager, _ = env
    published = new_job(client)
    assert manager.run_one()
    queued = new_job(client)

    response = client.post("/v1/source-cache", headers=hdr(),
                           json={"contract_version": "1.0.0", "action": "clear"})

    assert response.status_code == 200
    assert status(client, queued).status_code == 403
    activate(client)
    assert status(client, queued).get_json()["state"] == "canceled"
    assert status(client, published).get_json()["state"] == "completed"
    assert manager.run_one() is False
    assert video_count(config) == 1


def test_interruption_after_commit_keeps_the_video(env, config):
    app, client, manager, worker = env
    job_id = new_job(client)
    manager.run_one()
    app2, client2, _, _ = build(config)
    activate(client2)
    assert app2.config["RECONCILE_SUMMARY"] == {
        "deletions_finished": 0, "rows_without_files": 0, "files_without_rows": 0,
        "jobs_interrupted": 0, "transient_dirs_removed": 0}
    assert status(client2, job_id).get_json()["state"] == "completed"
    assert len(client2.get("/v1/videos", headers=hdr()).get_json()["videos"]) == 1


def test_row_without_files_and_files_without_row_are_removed_on_restart(env, config):
    app, client, manager, _ = env
    new_job(client)
    manager.run_one()
    video_id = media_dirs(config)["videos"][0]
    (config.media_dir / "videos" / video_id / "video.mp4").unlink()  # row now points at missing media
    orphan = config.media_dir / "videos" / "orphan"
    orphan.mkdir()
    (orphan / "video.mp4").write_bytes(b"x")
    app2, client2, _, _ = build(config)
    summary = app2.config["RECONCILE_SUMMARY"]
    assert summary["rows_without_files"] == 1 and summary["files_without_rows"] == 1
    assert video_count(config) == 0 and media_dirs(config)["videos"] == []
    activate(client2)
    assert client2.get("/v1/videos", headers=hdr()).get_json()["videos"] == []


def _half_delete(manager):
    real = manager.library._remove_tree

    def failing(path):
        for child in sorted(path.iterdir())[:1]:
            child.unlink()
        raise OSError("disk trouble /private/path")

    manager.library._remove_tree = failing
    return real


def test_partial_deletion_is_recoverable_by_retrying_delete(env, config):
    app, client, manager, _ = env
    new_job(client)
    manager.run_one()
    video_id = media_dirs(config)["videos"][0]
    real = _half_delete(manager)
    resp = client.delete(f"/v1/videos/{video_id}", headers=hdr())
    assert resp.status_code == 500 and resp.get_json()["error"]["code"] == "delete_incomplete"
    assert "private" not in json.dumps(resp.get_json())
    assert query(config, "SELECT deletion_state FROM videos") == [("deleting",)]
    assert len(os.listdir(config.media_dir / "videos" / video_id)) == 2  # half of the files are gone
    assert client.get(f"/v1/videos/{video_id}", headers=hdr()).status_code == 404  # hidden meanwhile
    assert client.get(f"/v1/videos/{video_id}/media/video", headers=hdr()).status_code == 404
    assert client.get("/v1/videos", headers=hdr()).get_json()["videos"] == []
    manager.library._remove_tree = real
    assert client.delete(f"/v1/videos/{video_id}", headers=hdr()).status_code == 200
    assert video_count(config) == 0 and media_dirs(config)["videos"] == []


def test_partial_deletion_is_finished_on_restart(env, config):
    app, client, manager, _ = env
    new_job(client)
    manager.run_one()
    video_id = media_dirs(config)["videos"][0]
    _half_delete(manager)
    assert client.delete(f"/v1/videos/{video_id}", headers=hdr()).status_code == 500
    app2, client2, _, _ = build(config)
    assert app2.config["RECONCILE_SUMMARY"]["deletions_finished"] == 1
    assert video_count(config) == 0 and media_dirs(config)["videos"] == []
    activate(client2)
    assert client2.get("/v1/videos", headers=hdr()).get_json()["videos"] == []


def test_shutdown_gives_running_jobs_an_explicit_outcome(env, config):
    app, client, manager, worker = env
    worker.block_at, worker.honor_cancel = "rendering", False
    running = new_job(client)
    thread = run_in_thread(manager)
    assert worker.entered.wait(10)
    queued = new_job(client)
    manager.shutdown()
    worker.release.set()
    join(thread)
    body = status(client, running).get_json()
    JOB_V.validate(body)
    assert body["state"] == "failed" and body["error"]["code"] == "service_shutdown"
    assert status(client, queued).get_json()["state"] == "queued"  # resumes on the next start
    assert video_count(config) == 0 and media_dirs(config)["videos"] == []


# ---- retry and stale sources ---------------------------------------------------------

def test_retry_creates_a_linked_new_attempt(env, config):
    app, client, manager, worker = env
    worker.fail_at = "synthesis"
    first = new_job(client)
    manager.run_one()
    assert status(client, first).get_json()["state"] == "failed"
    worker.fail_at = None
    resp = client.post(f"/v1/jobs/{first}/retry", headers=hdr())
    assert resp.status_code == 202
    second = resp.get_json()
    JOB_V.validate(second)
    assert second["job_id"] != first and second["state"] == "queued" and second["attempt"] == 2
    assert query(config, "SELECT parent_job_id, attempt FROM jobs WHERE job_id = ?", (second["job_id"],)) == [(first, 2)]
    snaps = query(config, "SELECT approved_evidence_json FROM jobs j JOIN evidence_snapshots s "
                          "ON s.snapshot_id = j.snapshot_id WHERE j.job_id IN (?, ?)", (first, second["job_id"]))
    assert json.loads(snaps[0][0])["excerpts"] == json.loads(snaps[1][0])["excerpts"]
    manager.run_one()
    assert status(client, second["job_id"]).get_json()["state"] == "completed"
    assert status(client, first).get_json()["state"] == "failed"  # the parent is unchanged
    assert video_count(config) == 1


def test_regeneration_of_a_completed_job_keeps_the_old_video(env, config):
    app, client, manager, _ = env
    first = new_job(client)
    manager.run_one()
    old = client.get("/v1/videos", headers=hdr()).get_json()["videos"][0]
    resp = client.post(f"/v1/jobs/{first}/retry", headers=hdr())
    assert resp.status_code == 202
    second = resp.get_json()
    assert second["job_id"] != first and second["attempt"] == 2
    assert query(config, "SELECT parent_job_id FROM jobs WHERE job_id = ?", (second["job_id"],)) == [(first,)]
    manager.run_one()
    assert status(client, second["job_id"]).get_json()["state"] == "completed"
    videos = client.get("/v1/videos", headers=hdr()).get_json()["videos"]
    assert len(videos) == 2 and old in videos
    assert client.get(old["media"]["video"], headers=hdr()).status_code == 200
    assert sorted(media_dirs(config)["videos"]) == sorted(v["video_id"] for v in videos)


def test_retry_of_unfinished_job_is_refused(env):
    app, client, manager, _ = env
    job_id = new_job(client)
    resp = client.post(f"/v1/jobs/{job_id}/retry", headers=hdr())
    assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "job_not_retryable"


def test_replaced_revision_requires_a_new_preview(env, config):
    app, client, manager, worker = env
    worker.fail_at = "synthesis"
    pid = preview(client).get_json()["preview_id"]
    first = submit(client, pid).get_json()["job_id"]
    manager.run_one()
    spec = FIXTURE["documents"]["stack-lecture"]  # the lecture is replaced by a new revision
    assert post(client, make_pdf(spec["pages"][:2] + ["Changed page three about heaps."]),
                meta(doc="stack-lecture", rev="rev-a2")).status_code == 200
    jobs_before = query(config, "SELECT COUNT(*) FROM jobs")[0][0]
    snaps_before = query(config, "SELECT COUNT(*) FROM evidence_snapshots")[0][0]

    resp = client.post(f"/v1/jobs/{first}/retry", headers=hdr())
    assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "preview_refresh_required"
    ERROR_V.validate(resp.get_json())
    resp = submit(client, pid)  # the stale preview cannot start a job either
    assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "preview_refresh_required"
    assert query(config, "SELECT COUNT(*) FROM jobs")[0][0] == jobs_before
    assert query(config, "SELECT COUNT(*) FROM evidence_snapshots")[0][0] == snaps_before

    worker.fail_at = None
    fresh = submit(client, preview(client).get_json()["preview_id"])
    assert fresh.status_code == 202
    manager.run_one()
    video = client.get("/v1/videos", headers=hdr()).get_json()["videos"][0]
    assert video["sources"] and not any(
        s["document_id"] == "stack-lecture" and s["source_revision"] != "rev-a2" for s in video["sources"])


def test_published_lessons_are_copied_to_the_lessons_folder_when_configured(tmp_path):
    import dataclasses
    cfg = dataclasses.replace(AppConfig(local_token=TOKEN, app_data_dir=tmp_path / "appdata", port=0),
                              lessons_dir=tmp_path / "lessons")
    app, client, manager, _ = build(cfg)
    activate(client)
    seed(client)
    try:
        new_job(client)
        manager.run_one()
        video = client.get("/v1/videos", headers=hdr()).get_json()["videos"][0]
        [folder] = (tmp_path / "lessons").iterdir()
        assert folder.name.endswith(video["video_id"][:8])
        assert {p.name for p in folder.iterdir()} >= {"video.mp4", "lesson.json", "source.json"}
        assert json.loads((folder / "lesson.json").read_text())["video_id"] == video["video_id"]
    finally:
        manager.shutdown()


def test_job_progress_moves_forward_through_stages_and_ends_at_one(config):
    # CA-707: overall progress follows the stage spans and the worker's fraction within a stage.
    seen = []

    worker = FakeWorker()

    app, client, manager, _ = build(config, worker=worker)
    activate(client)
    seed(client)
    job_id = new_job(client)

    def watch():
        seen.append(status(client, job_id).get_json()["progress"])

    original = FakeWorker.run

    def run(self, ctx):
        stage_progress = ctx.progress

        def progress(stage):
            stage_progress(stage)
            watch()
            if stage == "rendering":
                for done in (0.2, 0.5, 0.4, 1.0):  # 0.4 must not move the bar backwards
                    ctx.fraction(done)
                    watch()

        ctx.progress = progress
        return original(self, ctx)

    worker.run = run.__get__(worker)
    try:
        manager.run_one()
        final = status(client, job_id).get_json()
    finally:
        manager.shutdown()
    assert seen[0] == 0.0
    assert seen == sorted(seen), seen
    assert 0.6 < seen[seen.index(max(s for s in seen if s < 0.95))] <= 0.95
    assert final["state"] == "completed" and final["progress"] == 1.0
    JOB_V.validate(final)


def test_queued_job_reports_zero_progress(env):
    app, client, manager, _ = env
    job = status(client, new_job(client)).get_json()
    assert job["state"] == "queued" and job["progress"] == 0.0


def test_lessons_keep_their_question_and_can_be_renamed(env, two_accounts):
    # CA-708
    app, client, manager, _ = env
    new_job(client)
    manager.run_one()
    video = client.get("/v1/videos", headers=hdr()).get_json()["videos"][0]
    assert video["question"] and video["title"] == " ".join(video["question"].split())[:120]

    def rename(body, scope="scope-1"):
        return client.patch(f"/v1/videos/{video['video_id']}", headers=hdr(scope), json=body)

    renamed = rename({"contract_version": "1.0.0", "title": "  Stack   basics  "})
    assert renamed.status_code == 200 and renamed.get_json()["title"] == "Stack basics"
    assert client.get(f"/v1/videos/{video['video_id']}", headers=hdr()).get_json()["title"] == "Stack basics"
    for bad in ({"contract_version": "1.0.0", "title": " "}, {"contract_version": "1.0.0", "title": "x" * 121},
                {"title": "No version"}, {"contract_version": "1.0.0", "title": "ok", "extra": 1}, None):
        assert rename(bad).status_code == 400, bad
    assert rename({"contract_version": "1.0.0", "title": "Theirs"}, scope="scope-2").status_code == 404


def test_migration_fills_questions_for_existing_lessons(tmp_path):
    db_path = tmp_path / "old.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT)")
    for path in sorted(dbmod.MIGRATIONS_DIR.glob("*.sql")):
        version = int(path.name.split("_", 1)[0])
        if version >= 6:
            break
        for statement in dbmod._split_statements(path.read_text()):
            conn.execute(statement)
        conn.execute("INSERT INTO schema_migrations VALUES (?, 'x')", (version,))
    conn.execute("INSERT INTO evidence_snapshots VALUES ('s1','a','c','p',?, '{}', 'now')",
                 (json.dumps({"question": "Why is a stack LIFO?"}),))
    conn.execute("INSERT INTO jobs (job_id, account_id, course_id, preview_id, snapshot_id, state, created_at, updated_at) "
                 "VALUES ('j1','a','c','p','s1','completed','now','now')")
    conn.execute("INSERT INTO videos (video_id, account_id, course_id, job_id, snapshot_id, duration_seconds, video_path, "
                 "captions_path, source_path, sources_json, created_at) VALUES ('v1','a','c','j1','s1',1,'v','c','s','[]','now')")
    conn.commit()
    conn.close()
    assert dbmod.run_migrations(db_path) == LATEST_SCHEMA
    assert query_path(db_path, "SELECT question, title FROM videos") == [("Why is a stack LIFO?", None)]


def query_path(db_path, sql):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def test_lesson_detail_times_each_scene_and_lists_its_cited_pages(config):
    # CA-710: scenes come from the published source manifest, timed in seconds.
    def real_shaped(manifest, out):
        excerpts = json.loads((out / "source-manifest.json").read_text())["sources"]
        first = excerpts[0]
        (out / "source-manifest.json").write_text(json.dumps({
            "schema_version": "1.0.0", "script_revision": "fake-1", "sample_rate": 24000,
            "sources": {"src_a": {**first, "page": 3}, "src_b": {**first, "page": 1}},
            "scenes": [
                {"id": "intro", "citation_ids": ["src_a"], "start_sample": 0, "end_sample": 36000},
                {"id": "example", "citation_ids": ["src_b", "src_a", "src_missing"], "start_sample": 36000, "end_sample": 60000},
            ],
            "artifacts": {"video": "lesson.mp4", "captions": "lesson.vtt"},
        }))

    app, client, manager, _ = build(config, worker=FakeWorker(mutate=real_shaped))
    activate(client)
    seed(client)
    try:
        new_job(client)
        manager.run_one()
        video_id = client.get("/v1/videos", headers=hdr()).get_json()["videos"][0]["video_id"]
        detail = client.get(f"/v1/videos/{video_id}", headers=hdr()).get_json()
    finally:
        manager.shutdown()
    intro, example = detail["scenes"]
    assert (intro["id"], intro["start_seconds"], intro["end_seconds"]) == ("intro", 0.0, 1.5)
    assert (example["start_seconds"], example["end_seconds"]) == (1.5, 2.5)
    assert [s["page"] for s in intro["sources"]] == [3]
    assert [s["page"] for s in example["sources"]] == [1, 3]  # sorted, unknown citation ignored
    assert set(example["sources"][0]) == {"document_id", "page", "origin_link"}


def test_lesson_detail_without_timing_still_lists_no_scenes(env):
    app, client, manager, _ = env
    new_job(client)
    manager.run_one()
    video_id = client.get("/v1/videos", headers=hdr()).get_json()["videos"][0]["video_id"]
    assert client.get(f"/v1/videos/{video_id}", headers=hdr()).get_json()["scenes"] == []
