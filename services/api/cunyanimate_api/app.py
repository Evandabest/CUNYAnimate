"""Application factory, request boundary (auth, errors, request IDs) and routes."""

from __future__ import annotations

import hmac
import uuid
from functools import wraps

from flask import Flask, Response, g, jsonify, request
from werkzeug.exceptions import HTTPException

from .config import AppConfig
from .db import read_schema_version, run_migrations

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

    return app
