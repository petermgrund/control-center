# control-center

One place to run the Gramps sync jobs — a fresh consolidation that supersedes
`sync-control`, built around a uniform **job registry** so non-Gramps services
can slot in later with little rework.

Runs as a Docker container on the Pi, bound to the tailnet + loopback only
(`http://100.89.34.77:8088`), same as the other stacks.

## Why this exists

The sync tools had grown fragmented: two overlapping control UIs
(`sync-control`, `gda-sync`), two Mac sync agents, and every tool re-implemented
its own Gramps API client with its own copy of the credentials. This app is the
clean foundation:

- **One job registry** (`app/jobs.yaml`) — the single list of what you can run.
- **One Gramps client** (`app/clients/gramps.py`) — async, auto-reauth, lifted
  from osm-to-gramps. Future jobs import it instead of rolling their own.
- **One config** (`config.yaml`) — the single source of truth for this app.
- **Desktop sync is gone.** Gramps Web is now the source of truth, so there is
  no Mac agent, no `headless_websync`, no second hop. Every job writes straight
  to the Web API.

## Architecture

```
app/
  main.py            FastAPI app: dashboard + JSON API + SSE log stream
  config.py          loads config.yaml once -> CONFIG
  registry.py        loads jobs.yaml -> JOBS (Job + Param dataclasses)
  jobs.yaml          the job list (edit this to add a sync)
  runner.py          RunManager: one run per job, live log buffer, persistence
  db.py              SQLite run history (job_runs table)
  clients/gramps.py  shared async Gramps Web client
  executors/
    script.py        run a local script as a subprocess (paperless, immich)
    osm.py           batch boundary generation via osm-to-gramps
  static/            vanilla-JS dashboard (cards render from /api/jobs)
```

**A Job is the uniform unit.** The UI, history, and (later) scheduling all
operate on jobs without caring what they run. Executor kinds today:

| kind     | what it does                              | jobs              |
|----------|-------------------------------------------|-------------------|
| `script` | `python -u <script>` subprocess, streamed | paperless, immich |
| `osm`    | list places → POST osm-to-gramps          | osm-boundaries    |
| `link`   | link-out tile (not run here)              | face-linker       |

Adding a sync = an entry in `jobs.yaml`. Adding a *new kind* of thing to control
(e.g. "restart a container") = a new executor in `app/executors/` + a registry
entry — the dashboard and history come for free.

## Run it

```bash
cd /opt/stacks/control-center
cp config.example.yaml config.yaml   # then fill in the Gramps password
docker compose up -d --build
```

Open http://100.89.34.77:8088. Each card has its flags, a **Run** button, a live
log, and remembers its last result.

## API

| method | path                          | purpose                          |
|--------|-------------------------------|----------------------------------|
| GET    | `/api/jobs`                   | jobs + running/last-run state    |
| POST   | `/api/jobs/{id}/start`        | start a run (`{"flags": {...}}`)  |
| POST   | `/api/jobs/{id}/cancel`       | cancel the running job           |
| GET    | `/api/jobs/{id}/stream`       | SSE live log                     |
| GET    | `/api/jobs/{id}/history`      | recent runs from SQLite          |
| GET    | `/healthz`                    | health check                     |

## Deferred / next steps

This is the walking skeleton. Intentionally not done yet:

1. **Credential de-dup for the scripts.** The `script` jobs still run with their
   own `config.yaml` in `/opt/stacks/paper-to-gramps` and
   `/opt/stacks/immich-to-gramps` (so they work unchanged). Wiring them to read
   the Gramps creds from *this* app's config — so the password lives in exactly
   one place — needs a small env-var override in each script. Left out of the
   scaffold to avoid touching the working scripts.
2. **Verify the OSM job** against the live tree. The `osm` executor assumes the
   place `urls` shape and osm-to-gramps response keys; first run with a small
   limit and read the log.
3. **Secondary features** you flagged as nice-to-have: scheduling, an at-a-glance
   monitoring view, and ntfy failure alerts. The `job_runs` table is already
   recording every run, which is the data those need.
4. **Retire `sync-control`** once this has covered its uses for a while.
