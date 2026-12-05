"""GET /v1/documents lists a course's indexed documents for the active account scope only."""

from .pdf_factory import make_pdf
from .test_documents import AUTH, activate, meta, post


def listing(client, course="course-1", scope="scope-1", auth=True, query=None):
    headers = dict(AUTH) if auth else {}
    if scope:
        headers["X-Account-Scope"] = scope
    return client.get("/v1/documents", headers=headers, query_string=query if query is not None else {"course_id": course})


def test_lists_only_this_accounts_course_documents(client):
    activate(client)
    activate(client, account="acct-2", token="scope-2")
    assert post(client, make_pdf(["alpha"]), meta(doc="doc-b", rev="rev-b")).status_code == 200
    assert post(client, make_pdf(["beta", "gamma"]), meta(doc="doc-a", rev="rev-a")).status_code == 200
    assert post(client, make_pdf(["other course"]), meta(course="course-2", doc="doc-c")).status_code == 200
    assert post(client, make_pdf(["other account"]), meta(account="acct-2", doc="doc-d"), scope="scope-2").status_code == 200

    r = listing(client)
    assert r.status_code == 200
    assert r.get_json() == {
        "contract_version": "1.0.0", "course_id": "course-1",
        "documents": [
            {"document_id": "doc-a", "source_revision": "rev-a", "page_count": 2},
            {"document_id": "doc-b", "source_revision": "rev-b", "page_count": 1},
        ],
    }
    assert [d["document_id"] for d in listing(client, scope="scope-2").get_json()["documents"]] == ["doc-d"]


def test_empty_course_lists_nothing(client):
    activate(client)
    assert listing(client).get_json()["documents"] == []


def test_requires_token_and_active_scope(client):
    activate(client)
    assert listing(client, auth=False).status_code == 401
    assert listing(client, scope=None).status_code == 403
    assert listing(client, scope="unknown").status_code == 403


def test_rejects_missing_or_extra_parameters(client):
    activate(client)
    assert listing(client, query={}).status_code == 400
    assert listing(client, query={"course_id": "  "}).status_code == 400
    assert listing(client, query={"course_id": "course-1", "account_id": "acct-2"}).status_code == 400
