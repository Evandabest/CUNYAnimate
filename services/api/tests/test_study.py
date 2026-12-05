"""CA-712: notes and quizzes are written from a lesson's own evidence, stored, and scoped."""

import threading

from .test_documents import activate
from .test_jobs import build, hdr, new_job, query
from .test_previews import seed

NOTES = {"title": "Stacks", "summary": "A stack is LIFO.",
         "key_points": [{"text": "Last in, first out.", "document_id": "d", "page": 1}],
         "worked_example": {"problem": "Push 1, 2; pop.", "steps": ["Push 1", "Push 2", "Pop gives 2"], "answer": "2",
                            "document_id": "d", "page": 1}}


class Failure(Exception):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


class Writer:
    def __init__(self, result=NOTES, fail=None, gate=None):
        self.calls, self.result, self.fail, self.gate = [], result, fail, gate

    def write(self, kind, evidence, *, narration=""):
        self.calls.append((kind, evidence["question"], [e["text"] for e in evidence["excerpts"]], narration))
        if self.gate:
            self.gate.wait(5)
        if self.fail:
            raise self.fail
        return self.result


def lesson(config, writer, *scopes):
    app, client, manager, _ = build(config, study_writer=writer)
    for n, scope in enumerate(scopes or ("scope-1",), start=1):
        activate(client, f"acct-{n}", scope)
        seed(client, account=f"acct-{n}", scope=scope, course=f"course-{n}")
    new_job(client)
    manager.run_one()
    video_id = client.get("/v1/videos", headers=hdr()).get_json()["videos"][0]["video_id"]
    return app, client, manager, video_id


def ask(client, video_id, kind="notes", scope="scope-1"):
    return client.post(f"/v1/videos/{video_id}/study", headers=hdr(scope), json={"contract_version": "1.0.0", "kind": kind})


def test_notes_use_lesson_evidence_and_captions_and_are_stored(config):
    writer = Writer()
    _, client, manager, video_id = lesson(config, writer)
    try:
        assert client.get(f"/v1/videos/{video_id}/study/notes", headers=hdr()).get_json()["error"]["code"] == "study_not_written"
        written = ask(client, video_id)
        assert written.status_code == 200 and written.get_json()["content"] == NOTES
        [(kind, question, texts, narration)] = writer.calls
        assert kind == "notes" and question and texts
        assert narration == "Placeholder."
        stored = client.get(f"/v1/videos/{video_id}/study/notes", headers=hdr()).get_json()
        assert stored["content"] == NOTES and stored["kind"] == "notes"
        assert len(writer.calls) == 1  # reads never call the writer
        assert ask(client, video_id, kind="quiz").status_code == 200
        assert writer.calls[-1][3] == ""
    finally:
        manager.shutdown()


def test_study_is_scoped_validated_and_removed_with_the_lesson(config):
    _, client, manager, video_id = lesson(config, Writer(), "scope-1", "scope-2")
    try:
        assert ask(client, video_id).status_code == 200
        assert ask(client, video_id, scope="scope-2").get_json()["error"]["code"] == "video_not_found"
        assert client.get(f"/v1/videos/{video_id}/study/notes", headers=hdr("scope-2")).status_code == 404
        assert ask(client, video_id, kind="essay").get_json()["error"]["code"] == "invalid_request"
        bad = client.post(f"/v1/videos/{video_id}/study", headers=hdr(), json={"contract_version": "1.0.0", "kind": "notes", "x": 1})
        assert bad.status_code == 400
        assert client.delete(f"/v1/videos/{video_id}", headers=hdr()).status_code == 200
        assert query(config, "SELECT COUNT(*) FROM study_materials") == [(0,)]
    finally:
        manager.shutdown()


def test_writer_failures_become_fixed_codes(config):
    _, client, manager, video_id = lesson(config, Writer(fail=Failure("study_throttled")))
    try:
        answer = ask(client, video_id)
        assert (answer.status_code, answer.get_json()["error"]["code"]) == (503, "study_throttled")
    finally:
        manager.shutdown()
    _, client, manager, video_id = lesson(config, Writer(fail=RuntimeError("provider said private things")))
    try:
        answer = ask(client, video_id).get_json()["error"]
        assert answer["code"] == "study_failed" and "private" not in answer["message"]
    finally:
        manager.shutdown()


def test_without_openai_settings_study_is_unavailable(config):
    _, client, manager, video_id = lesson(config, None)
    try:
        assert ask(client, video_id).get_json()["error"]["code"] == "study_unavailable"
    finally:
        manager.shutdown()


def test_one_request_per_lesson_and_kind_at_a_time(config):
    gate = threading.Event()
    writer = Writer(gate=gate)
    app, client, manager, video_id = lesson(config, writer)
    try:
        first = threading.Thread(target=lambda: app.test_client().post(
            f"/v1/videos/{video_id}/study", headers=hdr(), json={"contract_version": "1.0.0", "kind": "notes"}))
        first.start()
        while not writer.calls:
            threading.Event().wait(0.01)
        assert ask(client, video_id).get_json()["error"]["code"] == "study_in_progress"
        gate.set()
        first.join()
    finally:
        manager.shutdown()


def test_typeset_notes_keep_their_pdf(config):
    # CA-716: the writer returns (content, pdf); the PDF is served on its own route.
    pdf = b"%PDF-1.7 notes"
    _, client, manager, video_id = lesson(config, Writer(result=({**NOTES, "latex": "\\documentclass{article}"}, pdf)), "scope-1", "scope-2")
    try:
        written = ask(client, video_id).get_json()
        assert written["has_pdf"] is True and written["content"]["latex"].startswith("\\documentclass")
        assert client.get(f"/v1/videos/{video_id}/study/notes", headers=hdr()).get_json()["has_pdf"] is True
        served = client.get(f"/v1/videos/{video_id}/study/notes/pdf", headers=hdr())
        assert served.status_code == 200 and served.mimetype == "application/pdf" and served.data == pdf
        assert client.get(f"/v1/videos/{video_id}/study/notes/pdf", headers=hdr("scope-2")).status_code == 404
    finally:
        manager.shutdown()


def test_notes_without_a_pdf_say_so(config):
    _, client, manager, video_id = lesson(config, Writer())
    try:
        assert ask(client, video_id).get_json()["has_pdf"] is False
        assert client.get(f"/v1/videos/{video_id}/study/notes/pdf", headers=hdr()).status_code == 404
    finally:
        manager.shutdown()
