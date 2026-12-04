"""Run command: python -m cunyanimate_api"""

from __future__ import annotations

import os
import secrets
import signal

from werkzeug.serving import make_server

from .app import create_app
from .config import (
    DEFAULT_HOST,
    DEFAULT_PORT,
    HOST_ENV,
    PORT_ENV,
    TOKEN_ENV,
    AppConfig,
    default_app_data_dir,
)


def main() -> None:
    # Electron main supplies the token via a private bootstrap channel (CA-301/CA-401).
    # If absent, generate one; it is never printed or logged.
    token = os.environ.get(TOKEN_ENV) or secrets.token_urlsafe(32)
    config = AppConfig(
        local_token=token,
        app_data_dir=default_app_data_dir(),
        host=os.environ.get(HOST_ENV, DEFAULT_HOST),
        port=int(os.environ.get(PORT_ENV, DEFAULT_PORT)),
    )
    app = create_app(config, start_workers=True)
    server = make_server(config.host, config.port, app)
    print(f"cunyanimate_api listening on {config.host}:{server.server_port}", flush=True)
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
