# CUNYAnimate local API (Flask)

Loopback-only service with SQLite storage. Contracts live in `packages/contracts`.

## Setup from a fresh clone

```bash
cd services/api
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
```

## Run

```bash
cd services/api
.venv/bin/python -m cunyanimate_api
```

Binds to `127.0.0.1:8750` by default. Any non-loopback host is rejected at startup (allowed: `127.0.0.1`, `::1`, `localhost`).

## Environment variables

| Variable | Meaning |
| --- | --- |
| `CUNYANIMATE_LOCAL_TOKEN` | Per-launch credential. If absent, the run command generates one (never printed or logged). Clients send `Authorization: Bearer <token>`. Electron main will supply it through a private bootstrap channel in a later wave (CA-301/CA-401). |
| `CUNYANIMATE_APP_DATA` | App-data directory override. |
| `CUNYANIMATE_HOST`, `CUNYANIMATE_PORT` | Loopback host and port. |

## Where app data lives

Outside the repo: `~/Library/Application Support/CUNYAnimate-dev` on macOS, `$XDG_DATA_HOME/CUNYAnimate-dev` (default `~/.local/share/CUNYAnimate-dev`) elsewhere. The database is `cunyanimate.db` in that directory. Tests always use temporary directories. Migrations (`cunyanimate_api/migrations/`) run at startup in one `BEGIN IMMEDIATE` transaction, so repeated and concurrent starts are safe.

## Routes

`GET /v1/health` (no auth), `GET /v1/fixture/ping` (auth), `POST /v1/account-scope` (auth) and `POST /v1/documents`, `GET /v1/documents?course_id=<id>` (lists the scope's indexed documents in a course) and `POST /v1/previews` (auth plus account scope; see `packages/contracts/README.md`). PDF limits (`max_pdf_bytes`, `max_pdf_pages`) are optional `AppConfig` fields and default to no limit; `chunk_chars` sets the chunk size. Generation (CA-403): `POST /v1/jobs`, `GET /v1/jobs/{id}`, `POST /v1/jobs/{id}/cancel`, `POST /v1/jobs/{id}/retry`, `GET /v1/videos`, `GET /v1/videos/{id}`, `GET /v1/videos/{id}/media/{video|captions}` and `DELETE /v1/videos/{id}` (auth plus account scope). `job_concurrency` and `job_poll_seconds` are `AppConfig` fields. Media lives under `<app data>/media/` (`videos/`, `staging/`, `work/`). The worker is pluggable (`create_app(config, worker=...)`); `fake_worker.FakeWorker` is the test worker, and the default worker fails jobs with `worker_unavailable` until the real one is wired in. See `CA-403-RESULTS.md` for the publication and reconcile policy. All errors use the versioned JSON error shape.

## Check

From the repo root:

```bash
bash scripts/check-ca403.sh
```

This runs the full pytest suite from a fresh virtual environment and the TypeScript contract check. `scripts/check-ca103.sh` still works.
