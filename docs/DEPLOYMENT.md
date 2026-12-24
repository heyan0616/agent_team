# Nexus — Deployment and operations (Phase 2G)

This runbook covers the shipped container image and Docker Compose stack. The
local `.venv` workflow in the README remains the fastest way to try Nexus;
this stack is the reproducible single-host deployment used for the Phase 2G
smoke test.

![Nexus deployment topology](diagrams/nexus-deployment.svg)

## Topology and process roles

One image contains the API, the built SPA and the worker command. The base
stack starts one API and one worker on the same Docker host:

| Process | Command | Responsibility |
|---|---|---|
| `api` | `nexus serve --host 0.0.0.0 --port 8000 --workspace /data` | HTTP API, built SPA, scheduler, definition seeding, enqueueing |
| `worker` | `nexus worker --workspace /data` | Claims queued Runs, executes and renews the lease; no HTTP listener, scheduler or seed |
| optional `postgres` | `postgres:17-alpine` | Shared definitions, Runs, events and (unless Redis is also selected) the durable queue |
| optional `redis` | `redis:7-alpine` | Distributed queue only; definitions and runtime events stay in the other selected store |

Both Nexus processes mount the named volume `data` at `/data`; it contains the
shared workspace, artifacts, LangGraph checkpoints, evaluation history and the
SQLite queue (when selected). The API is the only published service. It binds
to `127.0.0.1:8000` by default; put a TLS-terminating reverse proxy in front
if the stack must be reachable from another machine.

## Prerequisites and quick start

- Docker Engine/Desktop with Compose v2.
- Port `8000` (or `NEXUS_PORT`) free on the host.
- About 1 GB of free disk for the image and named volumes.

```bash
cp .env.compose.example .env
docker compose build
docker compose up -d
docker compose ps
curl -fsS http://127.0.0.1:8000/api/v1/health
```

Open <http://127.0.0.1:8000>. The base Compose project sets
`AVT_QUEUE_ENABLED=true`, `AVT_QUEUE_BACKEND=sqlite` and
`AVT_QUEUE_EMBEDDED_WORKER=false`: the API only enqueues and the worker
executes. The API seeds once and runs the scheduler; the worker waits for the
API healthcheck before starting.

Follow the stack with:

```bash
docker compose logs -f api worker
docker compose ps
```

The API health endpoint is `GET /api/v1/health`; it is public even when
Bearer authentication is enabled.

### Scaling workers on one host

The worker has no published port or hard-coded container name, so Compose can
add workers. SQLite is safe here because all workers are on the same Docker
host and share the same transactional database through the `data` volume.

```bash
docker compose up -d --build --scale worker=3
docker compose logs -f worker
```

The queue's `AVT_QUEUE_WORKER_CONCURRENCY` is a per-worker limit
(`worker_concurrency`, default 3). `AVT_QUEUE_MAX_CONCURRENT_JOBS` is the
cross-worker claim limit (default 3 in Compose). Scale both deliberately if
you add workers.

This is a **single Docker host** topology. A multi-host deployment would also
need shared checkpoints/artifacts and a single scheduler replica; those are
not provided by this Compose stack. See [Scale-out](SCALE_OUT.md#limits-and-operational-notes)
for the remaining limits.

## Durable backends

Compose overlays keep the base file small and make the storage choice
explicit. The base stack needs no database.

| Stack | Command | Definitions / Runs / events | Queue |
|---|---|---|---|
| Base | `docker compose up -d --build` | filesystem in `/data` | SQLite in `/data` |
| + PostgreSQL | `docker compose -f docker-compose.yml -f docker-compose.postgres.yml up -d --build` | PostgreSQL | PostgreSQL queue |
| + Redis | `docker compose -f docker-compose.yml -f docker-compose.redis.yml up -d --build` | filesystem in `/data` | Redis |
| + both | `docker compose -f docker-compose.yml -f docker-compose.postgres.yml -f docker-compose.redis.yml up -d --build` | PostgreSQL | Redis (last overlay wins) |

All overlays run on the same host. PostgreSQL migrations under
`migrations/postgres/` are applied idempotently when a Nexus process starts.
See [Durable workers and scale-out](SCALE_OUT.md) for queue semantics,
recovery and the configuration keys.

Before changing passwords, copy `.env.compose.example` to `.env` and set at
least `POSTGRES_PASSWORD`; the example value is suitable only for a local
throwaway stack. Named volumes are `nexus_data`, `nexus_pgdata` and
`nexus_redisdata` (the `nexus` prefix comes from the Compose project name).

## Environment variables

Compose passes these settings into both Nexus containers:

| Variable | Default | Meaning |
|---|---|---|
| `NEXUS_BIND_HOST` | `127.0.0.1` | Host interface for the published API port |
| `NEXUS_PORT` | `8000` | Host port mapped to container port 8000 |
| `AVT_SEED_DEMO` | `1` | Seed definitions on the first API start; the worker forces `0` |
| `AVT_SEED_DEMO_RUNS` | `0` | Seed a few sample Runs (worker forces `0`) |
| `AVT_SCHEDULER_ENABLED` | `1` | Run the in-process scheduler in the API; the worker forces `0` |
| `AVT_QUEUE_WORKER_CONCURRENCY` | `3` | Maximum concurrently executing jobs in each worker |
| `AVT_QUEUE_MAX_CONCURRENT_JOBS` | `3` | Cross-worker lease cap (positive value) |
| `AVT_AUTH_ENABLED` | `false` | Require Bearer tokens; see below |
| `AVT_LOG_LEVEL` | `INFO` | Log verbosity |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | `nexus` / `nexus` / `change-me-nexus` | PostgreSQL overlay credentials |

The same environment names are also read by `ConfigManager`; the mapping and
sources are documented in [Configuration](CONFIGURATION.md). Settings that are
not substituted by a Compose file must be placed in the container environment
directly (for example via a local Compose override); a value in `.env` alone
is only used for Compose interpolation.

## Access control

Authentication and workspace isolation are opt-in. To enable token checks,
set `AVT_AUTH_ENABLED=true` in `.env` and recreate the stack:

```bash
docker compose up -d --force-recreate
docker compose exec api nexus create-token --name ops --scopes read,write,run,security:manage
```

The raw token is printed once; later API calls need
`Authorization: Bearer <token>`. Token metadata is persisted under the
`data` volume. The `/api/v1/health` route and signed inbound webhooks remain
public. To revoke a token, use `docker compose exec api nexus list-tokens`
then `docker compose exec api nexus revoke-token <token_id>`. See the
[API security section](API.md#identity-workspaces-and-audit) for scopes.

## Health, logs and lifecycle

```bash
docker compose ps
docker compose logs --tail=100 api worker
docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health').read().decode())"
docker compose restart api worker
```

`docker compose stop` stops containers without deleting the named volumes.
`docker compose down` removes containers and the network but keeps the named
volumes. **`docker compose down -v` deletes `nexus_data`, `nexus_pgdata` and
`nexus_redisdata`** and is the explicit data-reset command. Run
`nexus validate --workspace /data` (`docker compose exec api nexus validate --workspace /data`)
before and after definition imports.

For upgrades:

```bash
docker compose build --pull
docker compose up -d
```

Ledger/definition data on named volumes survives the rebuild; image rebuilds
do not run a destructive migration.

## Backup and restore

Stop writers before a consistent copy. This example archives the workspace
volume to the host's `.tmp/backups` directory:

```bash
mkdir -p .tmp/backups
docker compose stop api worker
docker run --rm -v nexus_data:/from:ro -v "$PWD/.tmp/backups":/to alpine \
  sh -c 'cd /from && tar czf /to/nexus-data-$(date +%Y%m%d-%H%M%S).tgz .'
docker compose start api worker
```

For the PostgreSQL overlay, dump separately and keep the archive with the
data archive:

```bash
docker compose -f docker-compose.yml -f docker-compose.postgres.yml \
  exec -T postgres pg_dump -U nexus nexus > .tmp/backups/nexus.sql
```

Restore into an empty stack with the same Compose files, then start the API
first so its startup migrations validate the schema. Do not restore a
PostgreSQL dump while another schema version is still serving traffic.

## Troubleshooting

- **`docker compose` reports an unknown command**: the Compose plugin is not
  visible to the Docker CLI. On Docker Desktop, confirm
  `~/.docker/cli-plugins/docker-compose` exists and retry from a normal
  shell. If a sandboxed run uses a custom `DOCKER_CONFIG`, symlink the
  `cli-plugins` directory into that config directory as well.
- **Build fails at `docker/dockerfile:1` with a TLS handshake timeout**:
  Docker is trying to pull the external Dockerfile frontend. The shipped
  `Dockerfile` does not need it; retry after the registry is reachable
  (`docker pull node:22-alpine`, `docker pull python:3.13-slim`).
- **API is up but queued Runs do not start**: confirm the `worker` container is
  running and healthy in logs, and that you did not leave queue mode enabled
  without a worker. Check `GET /api/v1/system/status` (or the UI status) for
  `runtime.queue.backend`; check `docker compose logs worker`.
- **Approval needed from a different process**: the API writes the decision
  to the shared run store and the worker polling its claimed run observes it.
  If the run is still waiting forever, verify the API and worker are using
  the same run store/database or `/data` volume and the same workspace; the
  filesystem run repository refreshes its cache from disk when another
  process changes a run or event journal.
- **Postgres auth failure**: recreate the overlay after changing `.env`, and
  remember that an already-created `nexus_pgdata` volume keeps the old
  password. For a disposable test use `docker compose ... down -v`.
- **Port already in use**: set `NEXUS_PORT=8080` in `.env`, then
  `docker compose up -d`.
- **Bind address**: the default is loopback only. Setting
  `NEXUS_BIND_HOST=0.0.0.0` exposes an unencrypted API; use a reverse proxy
  and TLS, and enable `AVT_AUTH_ENABLED=true`.

## Verification

Final automated gates (2026-12-24, Asia/Hong_Kong):

- `.venv/bin/python -m pytest -q` → `86 passed, 3 skipped`.
- `NEXUS_TEST_DATABASE_URL=… .venv/bin/python -m pytest -q backend/tests/test_queue.py`
  → `8 passed` against the live PostgreSQL test container.
- `ruff check backend pyproject.toml` → clean; `nexus validate` → `valid: true`;
  `npm run build` in `frontend/` → clean.
- `backend/tests/test_deployment.py` (3) covers `/system/status` storage/queue
  reporting, deployment env overrides and the Compose service/overlay rules.

Container smoke evidence:

- The multi-stage image (`node:22-alpine` build → `python:3.13-slim` runtime)
  builds. Base Compose and the combined PostgreSQL+Redis overlay start with
  `nexus-api-1`, `nexus-worker-1`, `nexus-postgres-1`, `nexus-redis-1` healthy.
- Overlay health returned `{"status":"ok","version":"0.1.0"}` and
  `/api/v1/system/status` reported `storage.type=postgres`,
  `runtime.queue.backend=redis`, `embedded_worker=false` and
  `max_concurrent_jobs=3`.
- Runs `run_d273a8ac83` and `run_1d3bc81dd0` are `COMPLETED`; after
  `docker restart nexus-api-1 nexus-worker-1` both runs and seeded counts were
  still readable.
- Archify gates (validate/deliver/check/browser-check/visual-check) passed and
  exported `docs/diagrams/nexus-deployment.svg`. Final browser regression:
  `.tmp/phase2g-browser-report.json` (17 desktop + 17 mobile route checks,
  0 problems); screenshots `docs/screenshots/phase2g-final-dashboard.png` and
  `docs/screenshots/phase2g-final-evaluations.png`.

The same evidence is recorded in [Phase 2 roadmap](PHASE2_ROADMAP.md) and
[BACKLOG](../BACKLOG.md).
