"""Check the synthetic Brightspace transport fixtures and proposed app outcomes."""

import base64
import hashlib
import json
from pathlib import Path
from urllib.parse import urljoin, urlsplit


def documents(modules, course_id, origin, parent=()):
    for module in modules:
        path = (*parent, module["Title"])
        for topic in module.get("Topics", []):
            assert type(topic["TopicId"]) is int
            assert topic.get("ActivityType") == 1 or topic.get("TopicType") == 1
            yield {
                "courseId": course_id,
                "documentId": str(topic["TopicId"]),
                "title": topic["Title"],
                "modulePath": list(path),
                "sourceUrl": urljoin(origin, topic["Url"]),
                "revisionHint": topic.get("LastModifiedDate"),
                "sizeBytes": None,
            }
        yield from documents(module.get("Modules", []), course_id, origin, path)


def main():
    fixtures = json.loads(Path(__file__).with_name("responses.json").read_text())
    origin = fixtures["origin"]
    assert urlsplit(origin).hostname.endswith(".invalid")
    scenarios = {case["name"]: case for case in fixtures["scenarios"]}
    assert len(scenarios) == len(fixtures["scenarios"]) == 6
    for case in scenarios.values():
        for exchange in case["exchanges"]:
            request = exchange["request"]
            assert request["method"] == "GET"
            assert request["path"].startswith("/d2l/api/")

    courses = scenarios["two-page-courses"]
    first, last = courses["exchanges"]
    bookmark = first["response"]["body"]["PagingInfo"]
    assert bookmark["HasMoreItems"] is True
    assert isinstance(bookmark["Bookmark"], str) and bookmark["Bookmark"]
    assert first["request"]["query"] == {"orgUnitTypeId": "3"}
    assert last["request"]["query"] == {"orgUnitTypeId": "3", "bookmark": bookmark["Bookmark"]}
    assert first["request"]["path"] == last["request"]["path"]
    assert last["response"]["body"]["PagingInfo"]["HasMoreItems"] is False
    mapped = []
    for exchange in (first, last):
        assert exchange["response"]["status"] == 200
        for item in exchange["response"]["body"]["Items"]:
            org = item["OrgUnit"]
            assert type(org["Id"]) is int
            assert isinstance(item["Access"]["CanAccess"], bool)
            mapped.append({
                "courseId": str(org["Id"]),
                "title": org["Name"],
                "code": org["Code"],
                "sourceUrl": urljoin(origin, org["HomeUrl"]),
                "canAccess": item["Access"]["CanAccess"],
            })
    assert len(mapped) == 2
    assert courses["expected"] == {"courses": mapped}

    pdf_case = scenarios["course-with-pdf"]
    toc, download = pdf_case["exchanges"]
    course_id = mapped[0]["courseId"]
    assert toc["request"]["path"].endswith(f"/{course_id}/content/toc")
    assert toc["response"]["status"] == 200
    document, = documents(toc["response"]["body"]["Modules"], course_id, origin)
    assert urlsplit(document["sourceUrl"]).netloc == urlsplit(origin).netloc
    assert pdf_case["expected"]["documents"] == [document]
    topic_id = document["documentId"]
    assert download["request"]["path"].endswith(f"/{course_id}/content/topics/{topic_id}/file")
    response = download["response"]
    assert response["status"] == 200
    headers = response["headers"]
    assert headers["content-type"] == "application/pdf"
    pdf = base64.b64decode(response["bodyBase64"], validate=True)
    assert pdf.startswith(b"%PDF-") and pdf.rstrip().endswith(b"%%EOF")
    assert int(headers["content-length"]) == len(pdf)
    assert pdf_case["expected"]["download"] == {
        "courseId": course_id,
        "documentId": topic_id,
        "sourceUrl": document["sourceUrl"],
        "sizeBytes": len(pdf),
        "revisionHint": headers["etag"],
        "sha256": hashlib.sha256(pdf).hexdigest(),
    }

    empty = scenarios["empty-course"]
    exchange, = empty["exchanges"]
    course_id = mapped[1]["courseId"]
    assert exchange["request"]["path"].endswith(f"/{course_id}/content/toc")
    assert exchange["response"]["status"] == 200
    assert empty["expected"] == {
        "documents": list(documents(exchange["response"]["body"]["Modules"], course_id, origin))
    } == {"documents": []}

    for name, status, code in (
        ("expired-session", 401, "session_expired"),
        ("denied-file", 403, "access_denied"),
        ("missing-file", 404, "document_unavailable"),
    ):
        case = scenarios[name]
        exchange, = case["exchanges"]
        assert exchange["response"]["status"] == status
        assert case["expected"] == {"error": {"code": code}}

    print(f"Verified {len(scenarios)} synthetic Brightspace scenarios.")


if __name__ == "__main__":
    main()
