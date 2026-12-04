"""Drive the roster through the Flask service in-process with the CA-403 fake worker.

The production worker is not connected to Flask yet (`create_app` falls back to
UnconfiguredWorker), so this runner can only produce `controlled_synthetic` rows. Timing comes
from an injected clock so tests are deterministic. Interruption trials follow the CA-503
pattern: the service is "stopped" by starting a second app on the same app-data directory
while the first process is blocked mid-stage, then startup reconciliation, status and retry
are checked.
"""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from cunyanimate_api import AppConfig, create_app
from cunyanimate_api.fake_worker import FakeWorker
from cunyanimate_api.jobs import CONTRACT_STAGE

from tests.conftest import TOKEN
from tests.pdf_factory import make_pdf
from tests.test_documents import AUTH, activate, meta, post

from . import calculate, records
from . import fixtures

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
SCOPE, ACCOUNT, COURSE = "scope-1", "acct-1", "course-1"
SYNTHETIC_LABEL = "Synthetic preparation, not candidate results. Fake worker, no installer, no live provider."


def hdr():
    return {**AUTH, "X-Account-Scope": SCOPE}


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True, check=False).stdout.strip()


def default_environment() -> dict:
    return {"machine_model": _run(["sysctl", "-n", "hw.model"]) or "unknown",
            "os_build": _run(["sw_vers", "-buildVersion"]) or "unknown",
            "toolkit": "none-fake-worker",
            "provider": {"planner": "none", "speech": "none", "network": "disabled", "worker": "ca403-fake"}}


def default_candidate() -> dict:
    return {"commit_sha": _run(["git", "-C", str(REPO), "rev-parse", "HEAD"]), "installer_sha256": "none"}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Profile:
    """An app-data directory with a running in-process service and the fixture PDFs indexed."""

    def __init__(self, root: Path, name: str, worker=None) -> None:
        self.cfg = AppConfig(local_token=TOKEN, app_data_dir=root / name, port=0)
        self.start(worker or FakeWorker())
        activate(self.client, ACCOUNT, SCOPE)
        for doc_id, spec in fixtures.DOCUMENTS.items():
            r = post(self.client, make_pdf(spec["pages"]),
                     meta(account=ACCOUNT, course=COURSE, doc=doc_id, rev=spec["revision"]), scope=SCOPE)
            assert r.status_code == 200

    def start(self, worker) -> None:
        self.app = create_app(self.cfg, worker=worker)
        self.client, self.manager, self.worker = self.app.test_client(), self.app.extensions["jobs"], worker

    def close(self) -> None:
        self.manager.shutdown()

    def submit(self, question_id: str) -> str:
        pv = self.client.post("/v1/previews", headers=hdr(), json={
            "contract_version": "1.0.0", "course_id": COURSE, "question": fixtures.QUESTIONS[question_id]})
        assert pv.status_code == 200, pv.status_code
        job = self.client.post("/v1/jobs", headers=hdr(), json={
            "contract_version": "1.0.0", "preview_id": pv.get_json()["preview_id"]})
        assert job.status_code == 202, job.status_code
        return job.get_json()["job_id"]

    def status(self, job_id: str) -> dict:
        return self.client.get(f"/v1/jobs/{job_id}", headers=hdr()).get_json()

    def videos(self) -> list[dict]:
        return self.client.get("/v1/videos", headers=hdr()).get_json()["videos"]

    def media_leftovers(self) -> int:
        root = self.cfg.media_dir
        return sum(len(list((root / d).iterdir())) for d in ("staging", "work") if (root / d).is_dir())

    def playable(self, job_id: str, expected: dict) -> tuple[bool, bool]:
        """Returns (captions_loaded, sources_loaded) after fetching the media like the player would."""
        entry = next((v for v in self.videos() if v["job_id"] == job_id), None)
        if entry is None:
            return False, False
        video = self.client.get(entry["media"]["video"], headers=hdr())
        captions = self.client.get(entry["media"]["captions"], headers=hdr())
        if video.status_code != 200 or not video.data:
            return False, False
        sources = any(s["document_id"] == expected["document_id"] and s["page"] == expected["page"]
                      for s in entry["sources"])
        return captions.status_code == 200 and captions.data.startswith(b"WEBVTT"), sources


def _base(run_id, trial, qid, ctx):
    return {"run_id": run_id, "mode": "controlled_synthetic", "trial_type": trial["trial_type"],
            "candidate": ctx["candidate"], "environment": ctx["environment"], "question_id": qid,
            "assistance_needed": False, "retry_count": 0, "captions_loaded": False, "sources_loaded": False,
            "failure_stage": None, "failure_code": None, "recovery": None}


def run_normal(profile: Profile, trial, qid, run_id, ctx) -> dict:
    row = _base(run_id, trial, qid, ctx)
    expected = ctx["roster"]["questions"][qid]["expected_source"]
    start = ctx["clock"]()
    job_id = profile.submit(qid)
    profile.manager.run_one()
    state = profile.status(job_id)
    captions = sources = False
    if state["state"] == "completed":
        captions, sources = profile.playable(job_id, expected)
    end = ctx["clock"]()
    ok = state["state"] == "completed" and captions
    row.update(started_at=start.isoformat(), finished_at=end.isoformat(),
               result="completed" if ok else ("failed" if state["state"] != "canceled" else "canceled"),
               captions_loaded=captions and ok, sources_loaded=sources and ok)
    if not ok:
        row["failure_stage"] = CONTRACT_STAGE.get(state.get("stage"), state.get("stage")) or "playback"
        row["failure_code"] = (state.get("error") or {}).get("code", "captions_missing")
        row["sources_loaded"] = False
    return row


def run_interrupted(profile: Profile, trial, qid, run_id, ctx) -> dict:
    """Interrupt mid-stage, restart on the same profile, then verify status, retry and media state."""
    stage = trial["interrupt_stage"]
    expected = ctx["roster"]["questions"][qid]["expected_source"]
    worker = FakeWorker(block_at=stage, honor_cancel=False)
    profile.start(worker)
    activate(profile.client, ACCOUNT, SCOPE)
    start = ctx["clock"]()
    job_id = profile.submit(qid)
    thread = threading.Thread(target=profile.manager.run_one)
    thread.start()
    assert worker.entered.wait(10), "worker never reached the interrupt stage"

    old_manager = profile.manager
    profile.start(FakeWorker())          # the old process died; a new one starts and reconciles
    activate(profile.client, ACCOUNT, SCOPE)
    after = profile.status(job_id)
    first_state = f"{after['state']}:{(after.get('error') or {}).get('code', 'none')}"
    leftovers_after_restart = profile.media_leftovers()
    videos_after_restart = len(profile.videos())
    direct_retry = profile.client.post(f"/v1/jobs/{job_id}/retry", headers=hdr())

    fresh_id = profile.submit(qid)       # a new approval, because the old preview is no longer usable
    profile.manager.run_one()
    fresh = profile.status(fresh_id)
    captions, sources = profile.playable(fresh_id, expected) if fresh["state"] == "completed" else (False, False)
    worker.release.set()                 # the dead process wakes late and must not publish
    thread.join(10)
    late_publish_blocked = not thread.is_alive() and len(profile.videos()) == 1 and profile.media_leftovers() == 0
    old_manager.shutdown()
    end = ctx["clock"]()

    retry_ok = fresh["state"] == "completed" and captions and sources
    recovered = bool(after["state"] == "failed" and (after.get("error") or {}).get("code") == "job_interrupted"
                     and leftovers_after_restart == 0 and videos_after_restart == 0
                     and direct_retry.status_code == 409 and direct_retry.get_json()["error"]["code"] == "preview_refresh_required" and retry_ok and late_publish_blocked)
    row = _base(run_id, trial, qid, ctx)
    row.update(started_at=start.isoformat(), finished_at=end.isoformat(), result="interrupted",
               failure_stage=CONTRACT_STAGE.get(after.get("stage"), after.get("stage")) or stage,
               failure_code="job_interrupted",
               recovery={"interrupt_stage": stage, "first_visible_state": first_state, "retry_possible": retry_ok,
                         "retry_outcome": fresh["state"], "job_state": after["state"],
                         "media_state": {"videos_after_restart": videos_after_restart,
                                         "leftover_dirs_after_restart": leftovers_after_restart,
                                         "videos_after_retry": len(profile.videos())},
                         "recovered": recovered})
    return row


def run_roster(roster: dict, workdir: Path, *, clock=utc_now, environment=None, candidate=None, batch="syn") -> list[dict]:
    ctx = {"roster": roster, "clock": clock, "environment": environment or default_environment(),
           "candidate": candidate or default_candidate()}
    rows, warm, n = [], None, 0
    try:
        for trial in roster["trials"]:
            for rep in range(trial["repeats"]):
                n += 1
                qid, run_id = trial["question_id"], f"{batch}-{n:03d}"
                if trial["trial_type"] == "cold_start":
                    if warm:
                        warm.close()
                    warm = profile = Profile(workdir, f"profile-{n:03d}")   # clean profile every time
                    rows.append(run_normal(profile, trial, qid, run_id, ctx))
                elif trial["trial_type"] == "subsequent":
                    if warm is None:
                        raise ValueError("a subsequent trial needs an earlier cold_start in the roster")
                    rows.append(run_normal(warm, trial, qid, run_id, ctx))
                else:
                    profile = Profile(workdir, f"profile-{n:03d}")
                    rows.append(run_interrupted(profile, trial, qid, run_id, ctx))
                    profile.close()
    finally:
        if warm:
            warm.close()
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="reliability run")
    ap.add_argument("--roster", type=Path, default=HERE / "roster.json")
    ap.add_argument("--output-dir", type=Path, required=True)
    ap.add_argument("--batch", default="syn")
    args = ap.parse_args(argv)
    roster = json.loads(args.roster.read_text())
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        rows = run_roster(roster, Path(tmp), batch=args.batch)
    records.write(args.output_dir / "records.jsonl", rows)
    calculate.main([str(args.output_dir / "records.jsonl"), "--markdown", str(args.output_dir / "summary.md"),
                    "--json", str(args.output_dir / "summary.json"), "--label", SYNTHETIC_LABEL])
    return 0
