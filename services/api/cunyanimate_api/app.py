"""Application factory, request boundary (auth, errors, request IDs) and routes."""

from __future__ import annotations

import hmac
import json
import uuid
from functools import wraps

from flask import Flask, Response, g, jsonify, request
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

from .config import AppConfig
from .db import read_schema_version, run_migrations
from .errors import ServiceError
from . import previews
from .ingest import ingest_pdf, tmp_dir, validate_metadata
from .scope import ScopeStore

CONTRACT_VERSION = "1.0.0"

_HTTP_CODES = {
    401: "unauthorized",
    404: "not_found",
    405: "method_not_allowed",
}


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


def create_app(config: AppConfig) -> Flask:
    app = Flask(__name__)
    app.config["CUNY_CONFIG"] = config
    config.app_data_dir.mkdir(parents=True, exist_ok=True)
    app.config["SCHEMA_VERSION"] = run_migrations(config.db_path)
    # Headroom over the PDF limit for the multipart envelope and metadata field.
    app.config["MAX_CONTENT_LENGTH"] = config.max_pdf_bytes + 256 * 1024
    app.config["MAX_FORM_MEMORY_SIZE"] = 64 * 1024
    scopes = ScopeStore()
    tmp_dir(config)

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
            scopes.activate(account_id, token)
        elif action == "invalidate":
            if set(body) != {"contract_version", "action", "account_id", "reason"} or body.get("reason") not in (
                "sign_out", "session_expired", "account_switch", "shutdown",
            ):
                raise ServiceError(400, "invalid_request", "Invalid account scope request.")
            scopes.invalidate(account_id)
            previews.invalidate_account(config, account_id)
        else:
            raise ServiceError(400, "invalid_request", "Invalid account scope request.")
        return jsonify({"contract_version": CONTRACT_VERSION, "action": action, "account_id": account_id})

    @app.post("/v1/documents")
    @require_token
    def documents():
        scope_account = scopes.account_for(request.headers.get("X-Account-Scope", ""))
        if scope_account is None:
            raise ServiceError(403, "account_scope_inactive", "No active account scope for this request.")
        try:
            meta = validate_metadata(json.loads(request.form.get("metadata", "")))
        except ValueError:
            raise ServiceError(400, "invalid_request", "Document metadata must be valid JSON.") from None
        if meta["account_id"] != scope_account:
            raise ServiceError(403, "account_scope_mismatch", "Document account does not match the active scope.")
        upload = request.files.get("file")
        if upload is None:
            raise ServiceError(400, "invalid_request", "A PDF file part named 'file' is required.")
        return jsonify(ingest_pdf(config, meta, upload.stream))

    @app.post("/v1/previews")
    @require_token
    def create_preview():
        scope_account = scopes.account_for(request.headers.get("X-Account-Scope", ""))
        if scope_account is None:
            raise ServiceError(403, "account_scope_inactive", "No active account scope for this request.")
        req = previews.validate_request(request.get_json(silent=True))
        return jsonify(previews.create_preview(config, scope_account, req))

    return app
