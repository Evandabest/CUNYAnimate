"""Application factory, request boundary (auth, errors, request IDs) and routes."""

from __future__ import annotations

import hmac
import json
import uuid
from contextlib import contextmanager
from functools import wraps

from flask import Flask, Response, g, jsonify, request, send_file
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

from .config import AppConfig
from .db import read_schema_version, run_migrations
from .errors import ServiceError
from . import jobs as jobs_mod
from . import previews
from .ingest import ingest_pdf, list_indexed, tmp_dir, validate_metadata
from .scope import ScopeStore
from .source_cache import remove_sources
from .study import StudyMaterials

CONTRACT_VERSION = "1.0.0"

_HTTP_CODES = {
    401: "unauthorized",
    404: "not_found",
    405: "method_not_allowed",
}


MAX_METADATA_CHARS = 64 * 1024


def _error_response(status: int, code: str, message: str) -> Response:
    body = {"error": {"code": code, "message": message, "request_id": g.get("request_id")}}
    return jsonify(body), status


class _Unauthorized(HTTPException):
    code = 401
    description = "Missing or invalid credential."


def _token_ok(expected: str) -> bool:
    header = request.headers.get("Authorization", "")
    scheme, _, supplied = header.partition(" ")
    if scheme != "Bearer" or not supplied:
        return False
    return hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8"))


def create_app(config: AppConfig, *, worker=None, study_writer=None, start_workers: bool = False) -> Flask:
    app = Flask(__name__)
    app.config["CUNY_CONFIG"] = config
    config.app_data_dir.mkdir(parents=True, exist_ok=True)
    app.config["SCHEMA_VERSION"] = run_migrations(config.db_path)
    # Headroom over the PDF limit for the multipart envelope and metadata field.
    app.config["MAX_CONTENT_LENGTH"] = None if config.max_pdf_bytes is None else config.max_pdf_bytes + 256 * 1024
    # Werkzeug applies MAX_FORM_MEMORY_SIZE to its multipart parse buffer, which can hold
    # file bytes too, so a 64 KiB cap rejected ordinary PDFs of a few hundred KB. Bound the
    # metadata field directly in the documents route instead.
    app.config["MAX_FORM_MEMORY_SIZE"] = None
    scopes = ScopeStore()

    def scoped_account() -> str:
        account = scopes.account_for(request.headers.get("X-Account-Scope", ""))
        if account is None:
            raise ServiceError(403, "account_scope_inactive", "No active account scope for this request.")
        return account

    tmp_dir(config)
    manager = jobs_mod.JobManager(config, scopes, worker)
    # Startup reconciliation runs before any worker can claim work.
    app.config["RECONCILE_SUMMARY"] = jobs_mod.reconcile(config, manager.library)
    app.extensions["jobs"] = manager
    app.extensions["scopes"] = scopes
    if start_workers:
        manager.start()

    @app.before_request
    def _assign_request_id() -> None:
        g.request_id = str(uuid.uuid4())

    @app.after_request
    def _add_request_id_header(response: Response) -> Response:
        response.headers["X-Request-ID"] = g.get("request_id", "")
        return response

    def require_token(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if not _token_ok(config.local_token):
                raise _Unauthorized()
            return view(*args, **kwargs)

        return wrapper

    @app.errorhandler(ServiceError)
    def _service_error(exc: ServiceError):
        return _error_response(exc.status, exc.code, exc.message)

    @app.errorhandler(RequestEntityTooLarge)
    def _too_large(exc):
        return _error_response(413, "pdf_too_large", "The PDF is larger than the configured size limit.")

    @app.errorhandler(HTTPException)
    def _http_error(exc: HTTPException):
        status = exc.code or 500
        code = _HTTP_CODES.get(status, "internal_error" if status >= 500 else "http_error")
        messages = {
            401: "Missing or invalid credential.",
            404: "Resource not found.",
            405: "Method not allowed.",
        }
        return _error_response(status, code, messages.get(status, "Request failed."))

    @app.errorhandler(Exception)
    def _unhandled(exc: Exception):
        # Never echo exception text: it could contain paths or course content.
        return _error_response(500, "internal_error", "Internal error.")

    @app.get("/v1/health")
    def health():
        return jsonify(
            {
                "status": "ready",
                "contract_version": CONTRACT_VERSION,
                "schema_version": read_schema_version(config.db_path),
            }
        )

    @app.get("/v1/fixture/ping")
    @require_token
    def fixture_ping():
        return jsonify({"contract_version": CONTRACT_VERSION, "fixture": "ping", "ok": True})

    @app.post("/v1/account-scope")
    @require_token
    def account_scope():
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or body.get("contract_version") != CONTRACT_VERSION:
            raise ServiceError(400, "invalid_request", "Invalid account scope request.")
        account_id = body.get("account_id")
        if not isinstance(account_id, str) or not account_id:
            raise ServiceError(400, "invalid_request", "Invalid account scope request.")
        action = body.get("action")
        if action == "activate":
            token = body.get("scope_token")
            if set(body) != {"contract_version", "action", "account_id", "scope_token"} or not (
                isinstance(token, str) and token
            ):
                raise ServiceError(400, "invalid_request", "Invalid account scope request.")
            with scopes.lock:
                owner = scopes.account_for(token)
                if owner is not None and owner != account_id:
                    raise ServiceError(403, "account_scope_mismatch", "The scope already belongs to another account.")
                if owner is None:
                    if scopes.is_active(account_id):
                        manager.invalidate_account(account_id, "account_switch")
                    previews.invalidate_account(config, account_id)
                    scopes.activate(account_id, token)
        elif action == "invalidate":
            if set(body) != {"contract_version", "action", "account_id", "reason"} or body.get("reason") not in (
                "sign_out", "session_expired", "account_switch", "shutdown",
            ):
                raise ServiceError(400, "invalid_request", "Invalid account scope request.")
            with scopes.lock:
                scopes.invalidate(account_id)
                previews.invalidate_account(config, account_id)
                manager.invalidate_account(account_id, body["reason"])
        else:
            raise ServiceError(400, "invalid_request", "Invalid account scope request.")
        return jsonify({"contract_version": CONTRACT_VERSION, "action": action, "account_id": account_id})

    @app.post("/v1/documents")
    @require_token
    def documents():
        with scopes.lock:
            scope_account = scoped_account()
            generation = scopes.source_generation(scope_account)
        try:
            raw_metadata = request.form.get("metadata", "")
            if len(raw_metadata) > MAX_METADATA_CHARS:
                raise ValueError
            meta = validate_metadata(json.loads(raw_metadata))
        except ValueError:
            raise ServiceError(400, "invalid_request", "Document metadata must be valid JSON.") from None
        if meta["account_id"] != scope_account:
            raise ServiceError(403, "account_scope_mismatch", "Document account does not match the active scope.")
        upload = request.files.get("file")
        if upload is None:
            raise ServiceError(400, "invalid_request", "A PDF file part named 'file' is required.")
        @contextmanager
        def publish():
            with scopes.lock:
                if scoped_account() != scope_account:
                    raise ServiceError(403, "account_scope_mismatch", "Document account does not match the active scope.")
                if scopes.source_generation(scope_account) is not generation:
                    raise ServiceError(409, "source_cache_changed", "Source access changed. Refresh materials and sync again.")
                yield

        return jsonify(ingest_pdf(config, meta, upload.stream, publish))

    @app.get("/v1/documents")
    @require_token
    def indexed_documents():
        with scopes.lock:
            account = scoped_account()
            course_id = request.args.get("course_id", "")
            if not course_id.strip() or len(course_id) > previews.MAX_ID_CHARS or set(request.args) != {"course_id"}:
                raise ServiceError(400, "invalid_request", "A course_id query parameter is required.")
            return jsonify({
                "contract_version": CONTRACT_VERSION, "course_id": course_id,
                "documents": list_indexed(config, account, course_id),
            })

    @app.post("/v1/previews")
    @require_token
    def create_preview():
        with scopes.lock:
            scope_account = scoped_account()
            req = previews.validate_request(request.get_json(silent=True))
            return jsonify(previews.create_preview(config, scope_account, req))

    @app.post("/v1/source-cache")
    @require_token
    def source_cache():
        with scopes.lock:
            account = scoped_account()
            body = request.get_json(silent=True)
            if not isinstance(body, dict) or body.get("contract_version") != CONTRACT_VERSION:
                raise ServiceError(400, "invalid_request", "Invalid source cache request.")
            action = body.get("action")
            if action == "clear" and set(body) == {"contract_version", "action"}:
                remove_sources(config, account)
                scopes.invalidate(account)
                manager.invalidate_account(account, "source_cache_cleared")
            elif action == "unavailable" and set(body) in (
                {"contract_version", "action", "course_id"}, {"contract_version", "action", "course_id", "document_id"},
            ):
                ids = [body[key] for key in ("course_id", "document_id") if key in body]
                if not all(isinstance(value, str) and value.strip() and len(value) <= previews.MAX_ID_CHARS for value in ids):
                    raise ServiceError(400, "invalid_request", "Invalid source cache selection.")
                remove_sources(config, account, body["course_id"], body.get("document_id"))
                scopes.bump_sources(account)
            else:
                raise ServiceError(400, "invalid_request", "Invalid source cache action.")
            return jsonify({"contract_version": CONTRACT_VERSION, "action": action})

    @app.post("/v1/jobs")
    @require_token
    def create_job():
        body = request.get_json(silent=True)
        if (not isinstance(body, dict) or body.get("contract_version") != CONTRACT_VERSION
                or not set(body) <= {"contract_version", "preview_id", "course_id"}):
            raise ServiceError(400, "invalid_request", "Invalid job request.")
        preview_id, course_id = body.get("preview_id"), body.get("course_id")
        if not isinstance(preview_id, str) or not preview_id or len(preview_id) > 200:
            raise ServiceError(400, "invalid_request", "Invalid job request.")
        if course_id is not None and not isinstance(course_id, str):
            raise ServiceError(400, "invalid_request", "Invalid job request.")
        with scopes.lock:
            return jsonify(manager.create_job(scoped_account(), preview_id, course_id)), 202

    @app.get("/v1/jobs/<job_id>")
    @require_token
    def get_job(job_id: str):
        return jsonify(manager.get_status(scoped_account(), job_id))

    @app.post("/v1/jobs/<job_id>/cancel")
    @require_token
    def cancel_job(job_id: str):
        return jsonify(manager.cancel(scoped_account(), job_id))

    @app.post("/v1/jobs/<job_id>/retry")
    @require_token
    def retry_job(job_id: str):
        with scopes.lock:
            return jsonify(manager.retry(scoped_account(), job_id)), 202

    @app.get("/v1/videos")
    @require_token
    def list_videos():
        return jsonify({"contract_version": CONTRACT_VERSION, "videos": manager.library.list(scoped_account())})

    @app.get("/v1/videos/<video_id>")
    @require_token
    def get_video(video_id: str):
        return jsonify(manager.library.get(scoped_account(), video_id))

    @app.get("/v1/videos/<video_id>/media/<kind>")
    @require_token
    def video_media(video_id: str, kind: str):
        path, mimetype = manager.library.media_file(scoped_account(), video_id, kind)
        return send_file(path, mimetype=mimetype, conditional=True)

    @app.patch("/v1/videos/<video_id>")
    @require_token
    def rename_video(video_id: str):
        return jsonify(manager.library.rename(scoped_account(), video_id, request.get_json(silent=True)))

    study = StudyMaterials(config, manager.library, study_writer)

    @app.get("/v1/videos/<video_id>/study/notes/pdf")
    @require_token
    def study_pdf(video_id: str):
        return Response(study.pdf(scoped_account(), video_id), mimetype="application/pdf",
                        headers={"Cache-Control": "no-store"})

    @app.get("/v1/videos/<video_id>/study/<kind>")
    @require_token
    def get_study(video_id: str, kind: str):
        return jsonify(study.get(scoped_account(), video_id, kind))

    @app.post("/v1/videos/<video_id>/study")
    @require_token
    def write_study(video_id: str):
        # CA-712: synchronous; the app shows progress while OpenAI writes (tens of seconds).
        return jsonify(study.write(scoped_account(), video_id, request.get_json(silent=True)))

    @app.delete("/v1/videos/<video_id>")
    @require_token
    def delete_video(video_id: str):
        return jsonify(manager.library.delete(scoped_account(), video_id))

    return app
