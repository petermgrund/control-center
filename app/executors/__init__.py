"""Executor registry: maps a job's `executor` kind to the coroutine that runs it.

Each executor is `async def execute(run, job, args) -> int` (the exit code).
It appends log lines via `run.emit(...)`; the run manager handles lifecycle,
the SSE stream, and persistence. Add a new kind here to teach the center a new
kind of job (e.g. a future "docker" executor for container restarts).

The special "link" kind has no executor — it's a link-out tile handled in the UI.
"""

from . import osm, script

EXECUTORS = {
    "script": script.execute,
    "osm": osm.execute,
}
