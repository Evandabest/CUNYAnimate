"""Fake generation worker for tests and local development (CA-403).

Writes small placeholder files and a worker-output manifest. The
`source_metadata` file has the shape of the CA-304 source manifest
(schema_version, script_revision, sources, scenes, artifacts), so the service
is exercised against the same layout the real worker produces. Placeholders
are not playable media.
"""

from __future__ import annotations

import json
import threading

from .jobs import STAGES, WorkerCancelled, WorkerContext, WorkerError


class FakeWorker:
    def __init__(self, *, block_at: str | None = None, fail_at: str | None = None,
                 fail_code: str = "narration_failed", honor_cancel: bool = True,
                 mutate=None) -> None:
        self.block_at = block_at
        self.fail_at = fail_at
        self.fail_code = fail_code
        self.honor_cancel = honor_cancel
        self.mutate = mutate          # callable(manifest, workspace) to corrupt output
        self.entered = threading.Event()   # set when the worker reaches block_at
        self.release = threading.Event()   # the test sets this to let the worker go on
        self.calls = 0
        self._lock = threading.Lock()

    def run(self, ctx: WorkerContext) -> dict:
        with self._lock:
            self.calls += 1
        for stage in STAGES:
            ctx.progress(stage)
            if stage == self.fail_at:
                raise WorkerError(self.fail_code)
            if stage == self.block_at:
                self.entered.set()
                self.release.wait(timeout=30)
            if self.honor_cancel and ctx.cancel.is_set():
                raise WorkerCancelled()
        out = ctx.workspace
        (out / "lesson.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42placeholder-video")
        (out / "lesson.vtt").write_text("WEBVTT\n\n00:00.000 --> 00:01.000\nPlaceholder.\n", encoding="utf-8")
        sources = [{"document_id": e["document_id"], "source_revision": e["source_revision"], "page": e["page"]}
                   for e in ctx.snapshot["excerpts"]]
        (out / "source-manifest.json").write_text(json.dumps({
            "schema_version": "1.0.0", "script_revision": "fake-1", "sources": sources,
            "scenes": [{"id": "scene-1", "citation_ids": [], "start_sample": 0, "end_sample": 24000}],
            "artifacts": {"video": "lesson.mp4", "captions": "lesson.vtt"},
        }), encoding="utf-8")
        manifest = {
            "contract_version": "1.0.0", "job_id": ctx.job_id,
            "artifacts": {
                "video": {"path": "lesson.mp4", "duration_seconds": 1.0},
                "captions": {"path": "lesson.vtt", "duration_seconds": 1.0},
                "source_metadata": {"path": "source-manifest.json"},
            },
            "duration_seconds": 1.0,
        }
        if self.mutate:
            self.mutate(manifest, out)
        return manifest
