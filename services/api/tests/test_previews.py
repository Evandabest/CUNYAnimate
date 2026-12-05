import json
import sqlite3
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

from cunyanimate_api import AppConfig, create_app, previews
from cunyanimate_api.errors import ServiceError

from .conftest import LATEST_SCHEMA, TOKEN
from .pdf_factory import make_pdf
from .test_contracts import REGISTRY, SCHEMAS
from .test_documents import AUTH, activate, meta, post

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "stack_lesson.json").read_text())
CA204 = Path(__file__).resolve().parents[2] / "generation" / "ca204" / "fixtures" / "approved_evidence.json"
PREVIEW_V = Draft202012Validator(SCHEMAS["preview"], registry=REGISTRY, format_checker=FormatChecker())
EVIDENCE_V = Draft202012Validator(SCHEMAS["approved-evidence"], registry=REGISTRY, format_checker=FormatChecker())
ERROR_V = Draft202012Validator(SCHEMAS["service-error"], registry=REGISTRY)
Q = FIXTURE["question"]


def seed(client, account="acct-1", scope="scope-1", course="course-1", docs=None, rev_suffix=""):
    for doc_id, spec in (docs or FIXTURE["documents"]).items():
        m = meta(account=account, course=course, doc=doc_id, rev=spec["revision"] + rev_suffix)
        r = post(client, make_pdf(spec["pages"]), m, scope=scope)
        assert r.status_code == 200, r.get_json()


def preview(client, question=Q, course="course-1", document_id=None, scope="scope-1", auth=True, body=None):
    headers = dict(AUTH) if auth else {}
    if scope:
        headers["X-Account-Scope"] = scope
    payload = body if body is not None else {"contract_version": "1.0.0", "course_id": course, "question": question}
    if body is None and document_id:
        payload["document_id"] = document_id
    return client.post("/v1/previews", headers=headers, json=payload)


@pytest.fixture
def seeded(client):
    activate(client)
    seed(client)
    return client


def pages(resp):
    return [(e["document_id"], e["page"]) for e in resp.get_json()["excerpts"]]


# ---- ranking and provenance -----------------------------------------------

def test_smoke_stack_question_ranks_page_3_first(seeded):
    r = preview(seeded)
    assert r.status_code == 200
    body = r.get_json()
    PREVIEW_V.validate(body)
    top = body["excerpts"][0]
    exp = FIXTURE["expected_top"]
    assert (top["document_id"], top["source_revision"], top["page"]) == (
        exp["document_id"], exp["source_revision"], exp["page"])
    assert body["account_id"] == "acct-1" and body["question"] == Q


def test_fixture_text_matches_ca204_approved_evidence():
    ca204 = json.loads(CA204.read_text())
    assert FIXTURE["documents"]["stack-lecture"]["pages"][2] == ca204["excerpts"][0]["text"]
    assert ca204["question"] == Q


def test_excerpt_maps_to_stored_revision_and_page(seeded, config):
    body = preview(seeded).get_json()
    conn = sqlite3.connect(config.db_path)
    for e in body["excerpts"]:
        row = conn.execute(
            "SELECT c.text FROM chunks c JOIN revisions r ON r.id=c.revision_pk "
            "JOIN documents d ON d.id=r.document_pk AND d.active_revision_id=r.id "
            "WHERE d.document_id=? AND r.source_revision=? AND c.page=?",
            (e["document_id"], e["source_revision"], e["page"]),
        ).fetchone()
        assert row and e["text"] in row[0]
    conn.close()


def test_excerpt_count_and_length_capped(client, tmp_path):
    cfg = AppConfig(local_token=TOKEN, app_data_dir=tmp_path / "cap", port=0,
                    preview_max_excerpts=2, preview_excerpt_chars=40)
    c = create_app(cfg).test_client()
    activate(c)
    seed(c, docs={f"d{i}": {"revision": "r1", "pages": ["stack push pop " + "word " * 30]} for i in range(4)})
    body = preview(c, "stack push pop").get_json()
    assert len(body["excerpts"]) == 2
    assert all(len(e["text"]) <= 40 for e in body["excerpts"])


@pytest.mark.parametrize("boundary", ["inside_chunk", "between_chunks", "between_pages"])
def test_preview_keeps_solution_after_match(client, config, boundary):
    activate(client)
    start = "To calculate the harmonic mean, first add the reciprocals. "
    solution = "Finally divide the number of terms by that sum to get 4."
    padding = "detail " * (100 if boundary == "inside_chunk" else 163)
    first = start + padding
    source_pages = [first, solution] if boundary == "between_pages" else [first + solution]
    seed(client, docs={"lecture": {"revision": "r1", "pages": source_pages}})

    response = preview(client, "harmonic mean", document_id="lecture")
    assert response.status_code == 200
    body = response.get_json()
    excerpts = body["excerpts"]
    assert excerpts[0]["text"].startswith(start)
    assert [e["page"] for e in excerpts] == {
        "inside_chunk": [1], "between_chunks": [1, 1], "between_pages": [1, 2],
    }[boundary]
    assert excerpts[-1]["text"].endswith(solution)

    # Changing the limit after review must not change the approved text.
    resolved = previews.resolve_preview(
        replace(config, preview_excerpt_chars=40), "acct-1", body["preview_id"],
    )
    assert resolved["approved_evidence"]["excerpts"] == excerpts


# ---- scope ------------------------------------------------------------------

def test_accounts_and_courses_are_isolated(client):
    activate(client, "acct-1", "scope-1")
    activate(client, "acct-2", "scope-2")
    other = {"stack-lecture": {"revision": "rev-x", "pages": ["Push and pop change a stack in another tenant."]}}
    seed(client)                                              # acct-1 course-1
    seed(client, course="course-2", docs=other)               # acct-1 course-2
    seed(client, account="acct-2", scope="scope-2", docs=other)  # acct-2 course-1
    body = preview(client).get_json()
    assert {e["source_revision"] for e in body["excerpts"]} == {"rev-a1", "rev-b1"}
    c2 = preview(client, course="course-2").get_json()
    assert [e["source_revision"] for e in c2["excerpts"]] == ["rev-x"]
    a2 = preview(client, scope="scope-2").get_json()
    assert a2["account_id"] == "acct-2" and [e["source_revision"] for e in a2["excerpts"]] == ["rev-x"]
    nothing = preview(client, course="course-3")
    assert nothing.status_code == 422


def test_account_comes_from_scope_not_body(seeded):
    r = preview(seeded, body={"contract_version": "1.0.0", "course_id": "course-1", "question": Q,
                              "account_id": "acct-2"})
    assert r.status_code == 400 and r.get_json()["error"]["code"] == "invalid_request"


def test_document_filter_limits_results(seeded):
    all_docs = {e["document_id"] for e in preview(seeded).get_json()["excerpts"]}
    assert all_docs == {"stack-lecture", "queue-lecture"}
    only = preview(seeded, document_id="queue-lecture").get_json()
    assert {e["document_id"] for e in only["excerpts"]} == {"queue-lecture"}
    assert preview(seeded, document_id="missing-doc").status_code == 422


# ---- snapshot / resolver ------------------------------------------------------

def test_untouched_preview_resolves_to_displayed_evidence(seeded, config):
    body = preview(seeded).get_json()
    out = previews.resolve_preview(config, "acct-1", body["preview_id"])
    EVIDENCE_V.validate(out["approved_evidence"])
    assert out["approved_evidence"]["excerpts"] == body["excerpts"]
    assert out["approved_evidence"]["question"] == body["question"]
    assert out["origin_links"]["stack-lecture"].startswith("https://")


def test_resolved_evidence_is_accepted_by_ca204_planner(seeded, config):
    import sys
    root = str(Path(__file__).resolve().parents[3])
    if root not in sys.path:
        sys.path.insert(0, root)
    from services.generation.ca204.planner import prepare_evidence
    from services.generation.ca204.storyboard import PlanningError

    body = preview(seeded).get_json()
    ev = previews.resolve_preview(config, "acct-1", body["preview_id"])["approved_evidence"]
    prepared = prepare_evidence(ev, ev["question"])
    assert not isinstance(prepared, PlanningError)
    provider_excerpts, sources = prepared
    assert provider_excerpts and any(s["page"] == 3 and s["source_revision"] == "rev-a1" for s in sources.values())


def test_replaced_revision_requires_refresh(seeded, config):
    body = preview(seeded).get_json()
    spec = FIXTURE["documents"]["stack-lecture"]
    r = post(seeded, make_pdf(spec["pages"][:2] + ["Changed page three about heaps."]),
             meta(doc="stack-lecture", rev="rev-a2"))
    assert r.status_code == 200
    with pytest.raises(ServiceError) as err:
        previews.resolve_preview(config, "acct-1", body["preview_id"])
    assert (err.value.status, err.value.code) == (409, "preview_refresh_required")


def test_expired_preview_requires_refresh(seeded, config):
    body = preview(seeded).get_json()
    later = datetime.now(timezone.utc) + timedelta(seconds=config.preview_ttl_seconds + 1)
    with pytest.raises(ServiceError) as err:
        previews.resolve_preview(config, "acct-1", body["preview_id"], now=later)
    assert err.value.code == "preview_refresh_required"


def test_scope_invalidation_requires_refresh(seeded, config):
    body = preview(seeded).get_json()
    r = seeded.post("/v1/account-scope", headers=AUTH, json={
        "contract_version": "1.0.0", "action": "invalidate", "account_id": "acct-1", "reason": "sign_out"})
    assert r.status_code == 200
    with pytest.raises(ServiceError) as err:
        previews.resolve_preview(config, "acct-1", body["preview_id"])
    assert err.value.code == "preview_refresh_required"


def test_other_account_and_unknown_id_are_indistinguishable(seeded, config):
    body = preview(seeded).get_json()
    results = []
    for account, pid in (("acct-2", body["preview_id"]), ("acct-1", "no-such-id")):
        with pytest.raises(ServiceError) as err:
            previews.resolve_preview(config, account, pid)
        results.append((err.value.status, err.value.code, err.value.message))
    assert results[0] == results[1] and results[0][1] == "preview_not_found"


def test_preview_ids_are_random_and_long(seeded):
    ids = {preview(seeded).get_json()["preview_id"] for _ in range(5)}
    assert len(ids) == 5 and all(len(i) >= 40 for i in ids)


def test_stored_row_has_refs_not_excerpt_text(seeded, config):
    body = preview(seeded).get_json()
    conn = sqlite3.connect(config.db_path)
    row = conn.execute("SELECT account_id, course_id, document_id, question, evidence_json, expires_at "
                       "FROM previews WHERE preview_id=?", (body["preview_id"],)).fetchone()
    conn.close()
    assert row[0] == "acct-1" and row[1] == "course-1" and row[3] == Q
    assert row[5] == body["expires_at"]
    refs = json.loads(row[4])
    assert refs[0]["page"] == 3 and "chunk_id" in refs[0] and "text" not in refs[0]


def test_cleanup_removes_only_long_expired_rows(seeded, config):
    body = preview(seeded).get_json()
    soon = datetime.now(timezone.utc) + timedelta(seconds=config.preview_ttl_seconds + 60)
    assert previews.purge_expired(config, soon) == 0
    far = datetime.now(timezone.utc) + timedelta(
        seconds=config.preview_ttl_seconds + config.preview_retention_seconds + 60)
    assert previews.purge_expired(config, far) == 1
    with pytest.raises(ServiceError) as err:
        previews.resolve_preview(config, "acct-1", body["preview_id"])
    assert err.value.code == "preview_not_found"


def test_logs_exclude_question_and_excerpt(seeded, caplog):
    caplog.set_level("DEBUG")
    preview(seeded, question="How do push and pop change a stack? ZEBRAQUOKKA")
    text = caplog.text
    assert "ZEBRAQUOKKA" not in text and "last in" not in text


# ---- input ------------------------------------------------------------------

@pytest.mark.parametrize("question", ["", "   ", "???", "!!! ---"])
def test_empty_or_unsearchable_question_is_a_clear_error(seeded, question):
    r = preview(seeded, question=question)
    assert r.status_code == 400 and r.get_json()["error"]["code"] == "invalid_request"
    ERROR_V.validate(r.get_json())


def test_bad_request_shapes(seeded):
    for body in (None, [], {"contract_version": "1.0.0", "course_id": "", "question": "stack"},
                 {"contract_version": "1.0.0", "course_id": "c", "question": 5},
                 {"contract_version": "1.0.0", "course_id": "c", "question": "x" * 20_001},
                 {"contract_version": "2.0.0", "course_id": "c", "question": "stack"},
                 {"contract_version": "1.0.0", "course_id": "c", "question": "stack", "document_id": 7}):
        r = seeded.post("/v1/previews", headers={**AUTH, "X-Account-Scope": "scope-1"}, json=body)
        assert r.status_code == 400, body


def test_no_hits_is_insufficient_evidence_and_stores_nothing(seeded, config):
    r = preview(seeded, question="photosynthesis chlorophyll")
    assert r.status_code == 422
    assert r.get_json()["error"]["code"] == "insufficient_evidence"
    ERROR_V.validate(r.get_json())
    conn = sqlite3.connect(config.db_path)
    assert conn.execute("SELECT COUNT(*) FROM previews").fetchone()[0] == 0
    conn.close()


@pytest.mark.parametrize("question", [
    'push "pop', "push* AND pop", "push -pop", "stack:push", "(push OR pop", "push NEAR pop",
    "NOT stack", "\"\" push", "push ^ pop ' ; DROP", "stack\\", "col:\"a\" (", "NEAR(push pop, 2)",
])
def test_punctuation_is_plain_text_and_never_raises(seeded, question):
    r = preview(seeded, question=question)
    assert r.status_code in (200, 422), r.get_json()
    if r.status_code == 200:
        PREVIEW_V.validate(r.get_json())


def test_query_is_bounded_and_quoted():
    q = previews.build_fts_query("push AND pop NEAR " + " ".join(f"w{i}" for i in range(50)))
    terms = q.split(" OR ")
    assert len(terms) == previews.MAX_QUERY_TERMS
    assert all(t.startswith('"') and t.endswith('"') for t in terms)
    assert previews.build_fts_query("the of a ???") is None


def test_repeat_is_stable(seeded):
    runs = [[(e["document_id"], e["source_revision"], e["page"], e["text"])
             for e in preview(seeded).get_json()["excerpts"]] for _ in range(3)]
    assert runs[0] == runs[1] == runs[2]


def test_ties_break_by_document_then_page(client):
    activate(client)
    same = ["push pop stack"]
    seed(client, docs={"b-doc": {"revision": "r", "pages": same}, "a-doc": {"revision": "r", "pages": same}})
    assert pages(preview(client, "push pop stack")) == [("a-doc", 1), ("b-doc", 1)]


# ---- auth ---------------------------------------------------------------------

def test_requires_token_and_scope(seeded):
    assert preview(seeded, auth=False).status_code == 401
    r = preview(seeded, scope=None)
    assert r.status_code == 403 and r.get_json()["error"]["code"] == "account_scope_inactive"
    assert preview(seeded, scope="wrong").status_code == 403


def test_migration_0003_creates_previews(config, app):
    conn = sqlite3.connect(config.db_path)
    assert conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] == LATEST_SCHEMA
    assert conn.execute("SELECT name FROM sqlite_master WHERE name='previews'").fetchone()
    conn.close()


def test_long_questions_are_accepted(seeded):
    # CA-701: students paste whole problem statements; only a runaway-paste bound remains.
    question = ("Explain how push and pop change the top of a stack when we trace this sequence carefully. " * 50)[:4500]
    r = preview(seeded, question=question)
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["question"] == question.strip()
