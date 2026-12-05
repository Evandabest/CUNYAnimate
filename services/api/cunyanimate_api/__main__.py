"""Run command: python -m cunyanimate_api"""

from __future__ import annotations

import os
import secrets
import signal
import sys
from pathlib import Path

from werkzeug.serving import make_server

from .app import create_app
from .config import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    HOST_ENV,
    LESSONS_ENV,
    PORT_ENV,
    TOKEN_ENV,
    AppConfig,
    default_app_data_dir,
)


WORKER_ENV = "CUNYANIMATE_WORKER"


def configured_worker(env=os.environ):
    """None keeps the default unconfigured worker; 'live' loads the OpenAI + toolkit worker."""
    kind = env.get(WORKER_ENV, "")
    if not kind:
        return None
    if kind != "live":
        raise SystemExit(f"{WORKER_ENV} must be 'live' or unset.")
    root = str(Path(__file__).resolve().parents[3])
    if root not in sys.path:
        sys.path.insert(0, root)
    from services.generation.service_worker import LiveWorker
    try:
        return LiveWorker.from_env(env)
    except ValueError as error:
        raise SystemExit(f"Live worker not started: {error}") from None


def configured_study(env=os.environ):
    """CA-712: notes and quizzes use the same OpenAI settings as the live worker; None without them."""
    if not (env.get("OPENAI_API_KEY") and env.get("OPENAI_MODEL")):
        return None
    root = str(Path(__file__).resolve().parents[3])
    if root not in sys.path:
        sys.path.insert(0, root)
    from services.generation.study import StudyWriter
    return StudyWriter.from_env(env)


def main() -> None:
    # Electron main supplies the token via a private bootstrap channel (CA-301/CA-401).
    # If absent, generate one; it is never printed or logged.
    token = os.environ.get(TOKEN_ENV) or secrets.token_urlsafe(32)
    config = AppConfig(
        local_token=token,
        app_data_dir=default_app_data_dir(),
        host=os.environ.get(HOST_ENV, DEFAULT_HOST),
        port=int(os.environ.get(PORT_ENV, DEFAULT_PORT)),
        lessons_dir=Path(os.environ[LESSONS_ENV]).expanduser() if os.environ.get(LESSONS_ENV) else None,
    )
    worker = configured_worker()
    study_writer = configured_study()
    app = create_app(config, worker=worker, study_writer=study_writer, start_workers=True)
    server = make_server(config.host, config.port, app)
    print(f"cunyanimate_api listening on {config.host}:{server.server_port}"
          f" (worker: {'live' if worker else 'unconfigured'}; notes and quizzes: {'on' if study_writer else 'off'})", flush=True)
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        # Running jobs end as failed/service_shutdown; queued jobs resume next start.
        app.extensions["jobs"].shutdown()


if __name__ == "__main__":
    main()
