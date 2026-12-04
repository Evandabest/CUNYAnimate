from pathlib import Path

import pytest

from cunyanimate_api import create_app, ingest, previews
from cunyanimate_api.errors import ServiceError

from .pdf_factory import make_pdf
from .test_documents import AUTH, activate, meta, post
from .test_previews import preview, seed


def cache(client, scope="scope-1", **body):
    return client.post("/v1/source-cache", headers={**AUTH, "X-Account-Scope": scope},
                       json={"contract_version": "1.0.0", **body})


def codes(response):
    return response.status_code, response.get_json()["error"]["code"]


def test_unavailable_source_stays_invalid_after_reindex(client, config):
    activate(client)
    seed(client)
    old = preview(client, document_id="stack-lecture").get_json()["preview_id"]
    assert cache(client, action="unavailable", course_id="course-1", document_id="stack-lecture").status_code == 200
    assert codes(preview(client, document_id="stack-lecture")) == (422, "insufficient_evidence")
    with pytest.raises(ServiceError, match="preview_refresh_required"):
        previews.resolve_preview(config, "acct-1", old)

    seed(client)
    assert preview(client, document_id="stack-lecture").status_code == 200
    with pytest.raises(ServiceError, match="preview_refresh_required"):
        previews.resolve_preview(config, "acct-1", old)


def test_clear_is_account_scoped_and_preserves_saved_media(client, config):
    activate(client)
    activate(client, "acct-2", "scope-2")
    seed(client)
    seed(client, account="acct-2", scope="scope-2")
    old_a = preview(client).get_json()["preview_id"]
    old_b = preview(client, scope="scope-2").get_json()["preview_id"]
    media = Path(config.app_data_dir) / "media" / "published-fixture.mp4"
    media.parent.mkdir(exist_ok=True)
    media.write_bytes(b"synthetic published media")
    assert codes(cache(client, action="clear", account_id="acct-2")) == (400, "invalid_request")
    assert cache(client, action="clear").status_code == 200
    assert codes(preview(client)) == (403, "account_scope_inactive")
    assert codes(cache(client, action="clear")) == (403, "account_scope_inactive")
    activate(client, "acct-1", "replacement-scope")
    assert codes(preview(client, scope="replacement-scope")) == (422, "insufficient_evidence")
    with pytest.raises(ServiceError, match="preview_not_found"):
        previews.resolve_preview(config, "acct-1", old_a)
    assert previews.resolve_preview(config, "acct-2", old_b)["approved_evidence"]["account_id"] == "acct-2"
    assert media.read_bytes() == b"synthetic published media"


def test_restart_requires_scope_reactivation_and_fresh_preview(client, config):
    activate(client)
    seed(client)
    old = preview(client).get_json()["preview_id"]
    restarted = create_app(config).test_client()
    assert codes(preview(restarted)) == (403, "account_scope_inactive")
    activate(restarted)
    with pytest.raises(ServiceError, match="preview_refresh_required"):
        previews.resolve_preview(config, "acct-1", old)
    new = preview(restarted).get_json()["preview_id"]
    activate(restarted)
    assert previews.resolve_preview(config, "acct-1", new)["approved_evidence"]["preview_id"] == new


@pytest.mark.parametrize(("action", "expected"), [
    ("logout", (403, "account_scope_inactive")),
    ("clear", (403, "account_scope_inactive")),
    ("unavailable", (409, "source_cache_changed")),
])
def test_inflight_ingest_checks_scope_and_sources_again_before_commit(client, config, monkeypatch, action, expected):
    activate(client)
    activate(client, "acct-2", "scope-2")
    actual_extract = ingest.extract_pages

    def extract(*args):
        result = actual_extract(*args)
        other = client.application.test_client()
        if action == "logout":
            response = other.post("/v1/account-scope", headers=AUTH, json={
                "contract_version": "1.0.0", "action": "invalidate", "account_id": "acct-1", "reason": "account_switch",
            })
        elif action == "clear":
            response = cache(other, action="clear")
        else:
            response = cache(other, action="unavailable", course_id="course-1", document_id="slow")
        assert response.status_code == 200
        return result

    monkeypatch.setattr(ingest, "extract_pages", extract)
    assert codes(post(client, make_pdf(["publication marker"]), meta(doc="slow"))) == expected
    assert ingest.search(config.db_path, "acct-1", "course-1", "publication") == []
    assert ingest.search(config.db_path, "acct-2", "course-1", "publication") == []
    assert codes(post(client, make_pdf(["publication marker"]), meta(doc="slow"), scope="scope-2")) == (
        403, "account_scope_mismatch",
    )
    assert list((config.app_data_dir / "tmp").iterdir()) == []
