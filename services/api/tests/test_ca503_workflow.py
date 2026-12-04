"""CA-503: isolation, combined-workflow handoffs, recovery and cleanup (fixture worker).

The production worker adapter is pending CA-504, so these tests use the CA-403 FakeWorker, wrapped
by SpyWorker to record what the service hands the worker. No provider, network or media binary is used.
"""

import json
import sqlite3
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from cunyanimate_api import AppConfig, ingest
from cunyanimate_api.errors import ServiceError

from .ca503_support import (B_MARKER, QUESTION, SCOPE_A, SCOPE_B, SpyWorker, build, cfg, docs_for_b, finish_job,  # noqa: F401
                            join, media_dirs, new_job, preview, profile, query, rows, run_in_thread, seed, status, submit,
                            svc, svc2, video_count)
from .test_contracts import REGISTRY, SCHEMAS
from .test_documents import AUTH, activate, meta, post
from .pdf_factory import make_pdf
from .test_jobs import JOB_V, hdr
from .test_previews import FIXTURE

PREVIEW_V = Draft202012Validator(SCHEMAS["preview"], registry=REGISTRY, format_checker=FormatChecker())
A, B = SCOPE_A, SCOPE_B


def videos(client, scope=A):
    return client.get("/v1/videos", headers=hdr(scope)).get_json()["videos"]


# ---- scope and isolation: overlapping course, document and revision IDs ------------------

def test_overlapping_ids_keep_evidence_separate(svc2):
    app, client, manager, worker = svc2
    pa = preview(client, scope=A).get_json()
    pb = preview(client, scope=B).get_json()
    PREVIEW_V.validate(pa), PREVIEW_V.validate(pb)
    for body, scope in ((pa, "acct-1"), (pb, "acct-2")):
        assert body["account_id"] == scope
        top = body["excerpts"][0]
        assert (top["document_id"], top["source_revision"], top["page"]) == ("stack-lecture", "rev-a1", 3)
    assert B_MARKER not in json.dumps(pa) and B_MARKER in pb["excerpts"][0]["text"]
    assert pa["preview_id"] != pb["preview_id"]


def test_account_cannot_resolve_or_submit_another_accounts_preview(svc2, cfg):
    app, client, manager, worker = svc2
    pid = preview(client, scope=A).get_json()["preview_id"]
    resp = submit(client, pid, scope=B)
    assert resp.status_code == 404 and resp.get_json()["error"]["code"] == "preview_not_found"
    assert rows(cfg, "SELECT COUNT(*) FROM jobs") == [(0,)]
    assert manager.run_one() is False and worker.calls == 0


def test_job_status_library_and_media_are_scoped_per_account(svc2):
    app, client, manager, worker = svc2
    job_a, video_a = finish_job(client, manager, A)
    job_b, video_b = finish_job(client, manager, B)
    assert [v["video_id"] for v in videos(client, A)] == [video_a["video_id"]]
    assert [v["video_id"] for v in videos(client, B)] == [video_b["video_id"]]
    assert worker.seen[0]["snapshot"]["account_id"] == "acct-1" and worker.seen[1]["snapshot"]["account_id"] == "acct-2"
    assert B_MARKER not in json.dumps(worker.seen[0]) and B_MARKER in json.dumps(worker.seen[1])
    for scope, foreign_job, foreign_video in ((A, job_b, video_b), (B, job_a, video_a)):
        h = hdr(scope)
        vid = foreign_video["video_id"]
        assert client.get(f"/v1/jobs/{foreign_job}", headers=h).status_code == 404
        assert client.post(f"/v1/jobs/{foreign_job}/cancel", headers=h).status_code == 404
        assert client.post(f"/v1/jobs/{foreign_job}/retry", headers=h).status_code == 404
        assert client.get(f"/v1/videos/{vid}", headers=h).status_code == 404
        assert client.get(f"/v1/videos/{vid}/media/video", headers=h).status_code == 404
        assert client.get(f"/v1/videos/{vid}/media/captions", headers=h).status_code == 404
        assert client.delete(f"/v1/videos/{vid}", headers=h).status_code == 404
    assert video_count_both(client) == (1, 1)


def video_count_both(client):
    return len(videos(client, A)), len(videos(client, B))


def test_clearing_one_accounts_source_cache_leaves_the_other_searchable(svc2):
    app, client, manager, worker = svc2
    r = client.post("/v1/source-cache", headers=hdr(A), json={"contract_version": "1.0.0", "action": "clear"})
    assert r.status_code == 200
    assert client.post("/v1/previews", headers=hdr(A), json={
        "contract_version": "1.0.0", "course_id": "course-1", "question": QUESTION}).status_code == 403
    body = preview(client, scope=B).get_json()
    assert B_MARKER in body["excerpts"][0]["text"]


# ---- handoff: approved preview -> job -> worker -> published video -------------------------

def test_approved_preview_reaches_the_worker_unchanged_and_the_video_keeps_revision_and_page(svc):
    app, client, manager, worker = svc
    pv = preview(client).get_json()
    job_id = submit(client, pv["preview_id"], course_id="course-1").get_json()["job_id"]
    assert manager.run_one() is True
    seen = worker.seen[0]["snapshot"]
    assert seen["preview_id"] == pv["preview_id"] and seen["question"] == pv["question"]
    assert [(e["document_id"], e["source_revision"], e["page"], e["text"]) for e in seen["excerpts"]] == \
           [(e["document_id"], e["source_revision"], e["page"], e["text"]) for e in pv["excerpts"]]
    assert (seen["excerpts"][0]["page"], seen["excerpts"][0]["source_revision"]) == (3, "rev-a1")
    video = videos(client)[0]
    assert video["job_id"] == job_id
    assert {(s["document_id"], s["source_revision"], s["page"]) for s in video["sources"]} == \
           {(e["document_id"], e["source_revision"], e["page"]) for e in pv["excerpts"]}
    assert all(s["origin_link"] == FIXTURE["source_link"] or s["origin_link"] for s in video["sources"])
    # The stored source manifest the worker wrote is kept next to the media, with the same revision and page.
    stored = json.loads(next((app.config["CUNY_CONFIG"].media_dir / "videos" / video["video_id"]).glob("source.json")).read_text())
    assert {(s["document_id"], s["source_revision"], s["page"]) for s in stored["sources"]} >= \
           {("stack-lecture", "rev-a1", 3)}


def test_job_for_the_wrong_course_or_a_replaced_revision_never_reaches_the_worker(svc, cfg):
    app, client, manager, worker = svc
    pid = preview(client).get_json()["preview_id"]
    assert submit(client, pid, course_id="course-2").status_code == 404
    spec = FIXTURE["documents"]["stack-lecture"]
    newer = meta(doc="stack-lecture", rev="rev-a2")
    assert post(client, make_pdf(spec["pages"] + ["new page"]),
                newer, scope=A).status_code == 200
    stale = submit(client, pid)
    assert stale.status_code == 409 and stale.get_json()["error"]["code"] == "preview_refresh_required"
    assert rows(cfg, "SELECT COUNT(*) FROM jobs") == [(0,)] and worker.calls == 0


def test_unsynced_source_after_unavailable_notice_needs_a_new_preview(svc, cfg):
    app, client, manager, worker = svc
    pid = preview(client).get_json()["preview_id"]
    r = client.post("/v1/source-cache", headers=hdr(A), json={
        "contract_version": "1.0.0", "action": "unavailable", "course_id": "course-1", "document_id": "stack-lecture"})
    assert r.status_code == 200
    resp = submit(client, pid)
    assert resp.status_code == 409 and resp.get_json()["error"]["code"] == "preview_refresh_required"
    assert worker.calls == 0


# ---- cancel and account switch block late output --------------------------------------------

def _running_job(client, manager, worker, stage="rendering", scope=A):
    worker.block_at, worker.honor_cancel = stage, False  # a worker that ignores cancel and returns late
    job_id = new_job(client, scope=scope)
    thread = run_in_thread(manager)
    assert worker.entered.wait(10)
    return job_id, thread


def _nothing_published(cfg, job_id):
    assert video_count(cfg) == 0
    assert media_dirs(cfg) == {"videos": [], "staging": [], "work": []}


def test_cancel_blocks_late_output(svc, cfg):
    app, client, manager, worker = svc
    job_id, thread = _running_job(client, manager, worker)
    body = client.post(f"/v1/jobs/{job_id}/cancel", headers=hdr()).get_json()
    JOB_V.validate(body)
    assert body["state"] == "canceled"
    worker.release.set()
    join(thread)
    assert status(client, job_id).get_json()["state"] == "canceled"
    _nothing_published(cfg, job_id)
    assert videos(client) == []


@pytest.mark.parametrize("form", ["invalidate_account_switch", "rotate_scope_token", "sign_out"])
def test_account_switch_blocks_late_output(svc2, cfg, form):
    app, client, manager, worker = svc2
    job_id, thread = _running_job(client, manager, worker)
    if form == "rotate_scope_token":  # same account, new scope token: the old session is replaced
        activate(client, "acct-1", "scope-A-rotated")
        reason = "account_switch"
    else:
        reason = "account_switch" if form == "invalidate_account_switch" else "sign_out"
        r = client.post("/v1/account-scope", headers=AUTH, json={
            "contract_version": "1.0.0", "action": "invalidate", "account_id": "acct-1", "reason": reason})
        assert r.status_code == 200
    worker.release.set()
    join(thread)
    assert query(cfg, "SELECT state, cancel_reason FROM jobs WHERE job_id = ?", (job_id,)) == [("canceled", reason)]
    _nothing_published(cfg, job_id)
    assert client.get(f"/v1/jobs/{job_id}", headers=hdr(A)).status_code == 403  # the old scope is dead
    assert client.get(f"/v1/jobs/{job_id}", headers=hdr(B)).status_code == 404  # B never sees A's job
    assert videos(client, B) == []
    activate(client, "acct-1", "scope-A-after")
    body = status(client, job_id, "scope-A-after").get_json()
    assert body["state"] == "canceled" and videos(client, "scope-A-after") == []


def test_reconnect_with_the_same_scope_token_keeps_the_running_job_and_previews(svc, cfg):
    app, client, manager, worker = svc
    spare = preview(client).get_json()["preview_id"]
    worker.block_at = "rendering"
    job_id = new_job(client)
    thread = run_in_thread(manager)
    assert worker.entered.wait(10)
    for _ in range(2):
        activate(client, "acct-1", A)  # the desktop reconnects with the token it already holds
    assert status(client, job_id).get_json()["state"] == "running"
    worker.release.set()
    join(thread)
    assert status(client, job_id).get_json()["state"] == "completed"
    assert submit(client, spare).status_code == 202  # the earlier approval still resolves


def test_service_restart_reconnect_serves_the_same_library_after_reactivation(svc, cfg):
    app, client, manager, worker = svc
    job_id, video = finish_job(client, manager)
    app2, client2, manager2, _ = build(cfg, SpyWorker())
    assert client2.get("/v1/videos", headers=hdr(A)).status_code == 403  # a new process has no scopes yet
    activate(client2, "acct-1", A)
    assert [v["video_id"] for v in videos(client2)] == [video["video_id"]]
    got = client2.get(video["media"]["captions"], headers=hdr(A))
    assert got.status_code == 200 and got.data.startswith(b"WEBVTT")
    assert client2.get(video["media"]["video"], headers=hdr(A)).status_code == 200


# ---- denied downloads ---------------------------------------------------------------------

def test_media_downloads_are_denied_without_credentials_scope_or_file(svc, cfg):
    app, client, manager, worker = svc
    job_id, video = finish_job(client, manager)
    media = video["media"]["video"]
    assert client.get(media).status_code == 401
    assert client.get(media, headers={"X-Account-Scope": A}).status_code == 401
    assert client.get(media, headers=AUTH).status_code == 403
    assert client.get(media, headers={**AUTH, "X-Account-Scope": "wrong"}).status_code == 403
    assert client.get(f"/v1/videos/{video['video_id']}/media/source", headers=hdr()).status_code == 404
    assert client.get(f"/v1/videos/{video['video_id']}/media/../../../etc/passwd", headers=hdr()).status_code == 404
    assert client.get(media, headers=hdr()).status_code == 200
    # A tampered row that points outside the media directory is never served.
    outside = cfg.app_data_dir / "outside.txt"
    outside.write_text("private")
    conn = sqlite3.connect(cfg.db_path)
    conn.execute("UPDATE videos SET video_path = '../../outside.txt'")
    conn.commit(), conn.close()
    resp = client.get(media, headers=hdr())
    assert resp.status_code == 404 and b"private" not in resp.data and str(cfg.app_data_dir) not in resp.get_data(as_text=True)
    # A missing file is a 404, not an error that names a path.
    conn = sqlite3.connect(cfg.db_path)
    conn.execute("UPDATE videos SET video_path = ?", (f"videos/{video['video_id']}/gone.mp4",))
    conn.commit(), conn.close()
    resp = client.get(media, headers=hdr())
    assert resp.status_code == 404 and str(cfg.app_data_dir) not in resp.get_data(as_text=True)


# ---- cleanup with deterministic failures ----------------------------------------------------

def test_video_delete_failure_is_hidden_then_recoverable_and_leaves_no_files_or_rows(svc, cfg):
    app, client, manager, worker = svc
    job_id, video = finish_job(client, manager)
    vid = video["video_id"]
    real = manager.library._remove_tree

    def fail(path):
        raise OSError(f"disk error at {path}")

    manager.library._remove_tree = fail
    resp = client.delete(f"/v1/videos/{vid}", headers=hdr())
    assert resp.status_code == 500 and resp.get_json()["error"]["code"] == "delete_incomplete"
    assert str(cfg.app_data_dir) not in resp.get_data(as_text=True) and "disk error" not in resp.get_data(as_text=True)
    assert client.get(f"/v1/videos/{vid}", headers=hdr()).status_code == 404  # hidden at once
    assert videos(client) == []
    assert (cfg.media_dir / "videos" / vid).is_dir()
    manager.library._remove_tree = real
    assert client.delete(f"/v1/videos/{vid}", headers=hdr()).status_code == 200
    assert not (cfg.media_dir / "videos" / vid).exists()
    assert rows(cfg, "SELECT COUNT(*) FROM videos") == [(0,)]
    assert client.delete(f"/v1/videos/{vid}", headers=hdr()).status_code == 404


def test_cleanup_failure_during_publish_leaves_nothing_and_reports_a_safe_code(svc, cfg):
    app, client, manager, worker = svc

    def hook(point):
        if point == "after_stage":
            raise OSError(f"no space left at {cfg.app_data_dir}")

    manager._hook = hook
    job_id = new_job(client)
    assert manager.run_one() is True
    body = status(client, job_id).get_json()
    assert body["state"] == "failed" and body["error"]["code"] == "publish_failed"
    assert str(cfg.app_data_dir) not in json.dumps(body)
    assert media_dirs(cfg) == {"videos": [], "staging": [], "work": []} and video_count(cfg) == 0


def test_cache_clear_cancels_unfinished_jobs_and_keeps_saved_videos(svc2, cfg):
    app, client, manager, worker = svc2
    job_a, video_a = finish_job(client, manager, A)
    job_b, video_b = finish_job(client, manager, B)
    queued = new_job(client, scope=A)
    r = client.post("/v1/source-cache", headers=hdr(A), json={"contract_version": "1.0.0", "action": "clear"})
    assert r.status_code == 200
    assert query(cfg, "SELECT state, cancel_reason FROM jobs WHERE job_id = ?", (queued,)) == [("canceled", "source_cache_cleared")]
    assert rows(cfg, "SELECT COUNT(*) FROM documents WHERE account_id = 'acct-1'") == [(0,)]
    assert rows(cfg, "SELECT COUNT(*) FROM documents WHERE account_id = 'acct-2'") == [(2,)]
    assert (cfg.media_dir / "videos" / video_a["video_id"] / "video.mp4").is_file()
    assert len(videos(client, B)) == 1 and manager.run_one() is False


# ---- recovery -----------------------------------------------------------------------------------

@pytest.mark.parametrize("stage", ["planning", "synthesis", "timing", "rendering"])
def test_interruption_at_each_stage_reports_job_interrupted_cleans_up_and_needs_a_fresh_preview(svc, cfg, stage):
    app, client, manager, worker = svc
    worker.block_at, worker.honor_cancel = stage, False
    job_id = new_job(client)
    thread = run_in_thread(manager)
    assert worker.entered.wait(10)
    assert media_dirs(cfg)["work"] == [job_id]  # staging exists while the stage runs

    app2, client2, manager2, _ = build(cfg, SpyWorker())  # the old process died; a new one starts
    assert app2.config["RECONCILE_SUMMARY"]["jobs_interrupted"] == 1
    assert media_dirs(cfg) == {"videos": [], "staging": [], "work": []}
    activate(client2, "acct-1", A)
    body = status(client2, job_id, A).get_json()
    JOB_V.validate(body)
    assert body["state"] == "failed" and body["error"]["code"] == "job_interrupted"
    assert body["stage"] == ({"timing": "synthesis"}.get(stage, stage))
    retry = client2.post(f"/v1/jobs/{job_id}/retry", headers=hdr(A))
    assert retry.status_code == 409 and retry.get_json()["error"]["code"] == "preview_refresh_required"
    assert manager2.run_one() is False  # nothing is attempted without fresh approval
    fresh = new_job(client2)
    assert manager2.run_one() is True
    assert status(client2, fresh).get_json()["state"] == "completed"
    worker.release.set()
    join(thread)  # the dead process's late result must not publish
    assert video_count(cfg) == 1 and media_dirs(cfg)["staging"] == []
    manager2.shutdown()


def test_queued_job_resumes_after_scope_reactivation(svc, cfg):
    app, client, manager, worker = svc
    first, second = new_job(client), new_job(client)
    app2, client2, manager2, worker2 = build(cfg, SpyWorker())
    assert app2.config["RECONCILE_SUMMARY"]["jobs_interrupted"] == 0
    assert manager2.run_one() is False  # no active scope: nothing may run
    activate(client2, "acct-1", A)
    assert status(client2, first, A).get_json()["state"] == "queued"
    assert manager2.run_one() is True and manager2.run_one() is True
    assert [status(client2, j, A).get_json()["state"] for j in (first, second)] == ["completed", "completed"]
    assert len(videos(client2)) == 2
    manager2.shutdown()


def test_queued_job_of_an_inactive_account_waits_while_the_other_account_runs(svc2):
    app, client, manager, worker = svc2
    queued_a = new_job(client, scope=A)
    client.post("/v1/account-scope", headers=AUTH, json={
        "contract_version": "1.0.0", "action": "invalidate", "account_id": "acct-1", "reason": "sign_out"})
    # Sign-out cancels A's unfinished work. B is untouched and runs.
    assert status(client, queued_a, A).status_code == 403
    job_b = new_job(client, scope=B)
    assert manager.run_one() is True
    assert status(client, job_b, B).get_json()["state"] == "completed"
    assert worker.calls == 1


def test_completed_video_survives_restart_and_stays_deletable(svc, cfg):
    app, client, manager, worker = svc
    job_id, video = finish_job(client, manager)
    first = client.get(video["media"]["video"], headers=hdr()).data
    for _ in range(2):  # two restarts in a row
        app2, client2, manager2, _ = build(cfg, SpyWorker())
        assert app2.config["RECONCILE_SUMMARY"]["files_without_rows"] == 0
        activate(client2, "acct-1", A)
        assert [v["video_id"] for v in videos(client2)] == [video["video_id"]]
        assert client2.get(video["media"]["video"], headers=hdr()).data == first
        assert status(client2, job_id, A).get_json()["state"] == "completed"
        manager2.shutdown()
    app3, client3, manager3, _ = build(cfg, SpyWorker())
    activate(client3, "acct-1", A)
    assert client3.delete(f"/v1/videos/{video['video_id']}", headers=hdr()).status_code == 200
    assert media_dirs(cfg)["videos"] == [] and video_count(cfg) == 0
    assert client3.get(video["media"]["video"], headers=hdr()).status_code == 404
    manager3.shutdown()


def test_deleting_a_video_removes_files_and_library_row_but_keeps_the_evidence_snapshot(svc, cfg):
    """Pins current retention: the approved snapshot (question and excerpts) outlives the video. Open question."""
    app, client, manager, worker = svc
    job_id, video = finish_job(client, manager)
    assert client.delete(f"/v1/videos/{video['video_id']}", headers=hdr()).status_code == 200
    assert media_dirs(cfg) == {"videos": [], "staging": [], "work": []}
    assert rows(cfg, "SELECT COUNT(*) FROM videos") == [(0,)]
    assert rows(cfg, "SELECT COUNT(*) FROM evidence_snapshots") == [(1,)]
