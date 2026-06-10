"""Control Center — one place to run the Gramps sync jobs.

A fresh consolidation of sync-control's dashboard + the shared Gramps client,
built around a uniform Job registry so non-Gramps services can slot in later.
"""

import asyncio
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import CONFIG
from .db import DB_INSTANCE
from .registry import JOBS
from .runner import RUNS

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="Control Center")

# Any run still flagged 'running' in the DB was cut off by a restart, not live.
DB_INSTANCE.mark_orphans()


class StartRequest(BaseModel):
    flags: dict[str, Any] = {}


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


def _job_link(job) -> str | None:
    """Resolve a link-out tile's URL from config.services (e.g. face linker)."""
    if job.executor != "link" or not job.link:
        return None
    return getattr(CONFIG.services, job.link, None)


def _params_public(job) -> list:
    return [
        {
            "name": p.name,
            "label": p.label,
            "type": p.type,
            "default": p.default,
            "options": list(p.options),
        }
        for p in job.params
    ]


@app.get("/api/jobs")
async def list_jobs():
    out = {}
    for jid, job in JOBS.items():
        last = DB_INSTANCE.last_run(jid) or {}
        out[jid] = {
            "label": job.label,
            "category": job.category,
            "executor": job.executor,
            "description": job.description,
            "params": _params_public(job),
            "link": _job_link(job),
            "running": RUNS.is_running(jid),
            # An in-memory run (even a finished one) means its log buffer can be
            # replayed — lets the UI restore the console after a page reload.
            "has_log": RUNS.latest(jid) is not None,
            "last_status": last.get("status"),
            "last_started": last.get("started_at"),
            "last_exit_code": last.get("exit_code"),
        }
    return out


@app.post("/api/jobs/{job_id}/start")
async def start_job(job_id: str, body: StartRequest):
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, f"Unknown job: {job_id}")
    if job.executor == "link":
        raise HTTPException(400, "This is a link-out tile, not a runnable job")
    if RUNS.is_running(job_id):
        raise HTTPException(409, f"{job_id} is already running")
    run = RUNS.start(job, body.flags)
    return {"ok": True, "run_id": run.run_id, "started_at": run.started_at}


@app.post("/api/jobs/{job_id}/cancel")
async def cancel_job(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, f"Unknown job: {job_id}")
    if not RUNS.cancel(job_id):
        raise HTTPException(404, "no running job")
    return {"ok": True}


@app.get("/api/jobs/{job_id}/history")
async def job_history(job_id: str):
    if job_id not in JOBS:
        raise HTTPException(404, f"Unknown job: {job_id}")
    return DB_INSTANCE.recent(job_id)


@app.get("/api/jobs/{job_id}/stream")
async def stream(job_id: str, request: Request):
    if job_id not in JOBS:
        raise HTTPException(404, f"Unknown job: {job_id}")

    async def event_source() -> AsyncIterator[str]:
        sent = 0
        while True:
            if await request.is_disconnected():
                return
            run = RUNS.latest(job_id)
            if run is None:
                yield "event: idle\ndata: no run\n\n"
                await asyncio.sleep(2)
                continue
            lines = list(run.lines)
            while sent < len(lines):
                line = lines[sent].replace("\r", "")
                yield f"data: {line}\n\n"
                sent += 1
            if run.done:
                yield f"event: done\ndata: {run.exit_code}\n\n"
                return
            try:
                await asyncio.wait_for(run.new_line_event.wait(), timeout=10)
                run.new_line_event.clear()
            except asyncio.TimeoutError:
                yield ": keepalive\n\n"

    return StreamingResponse(event_source(), media_type="text/event-stream")


app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
