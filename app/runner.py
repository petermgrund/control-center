"""Run manager: owns in-flight runs, buffers logs for SSE, persists history.

One run per job at a time (a second start while running gets a 409). The live
log pattern — a bounded deque plus an asyncio.Event the SSE endpoint waits on —
is lifted from sync-control, which has proven it in practice.
"""

import asyncio
import secrets
import time
from collections import deque
from dataclasses import dataclass, field

from .db import DB_INSTANCE
from .executors import EXECUTORS


@dataclass
class JobRun:
    run_id: str
    job_id: str
    args: dict
    started_at: float
    lines: deque = field(default_factory=lambda: deque(maxlen=4000))
    new_line_event: asyncio.Event = field(default_factory=asyncio.Event)
    done: bool = False
    exit_code: int | None = None
    process: object = None      # asyncio subprocess, set by the script executor
    cancel_flag: bool = False

    def emit(self, line: str) -> None:
        self.lines.append(line)
        self.new_line_event.set()


class RunManager:
    def __init__(self) -> None:
        self.runs: dict[str, JobRun] = {}
        self.current: dict[str, str] = {}  # job_id -> latest run_id

    def latest(self, job_id: str) -> JobRun | None:
        rid = self.current.get(job_id)
        return self.runs.get(rid) if rid else None

    def is_running(self, job_id: str) -> bool:
        run = self.latest(job_id)
        return bool(run and not run.done)

    def start(self, job, args: dict) -> JobRun:
        run = JobRun(
            run_id=secrets.token_hex(8),
            job_id=job.id,
            args=args,
            started_at=time.time(),
        )
        self.runs[run.run_id] = run
        self.current[job.id] = run.run_id
        DB_INSTANCE.start_run(run.run_id, job.id, args)
        asyncio.create_task(self._supervise(run, job))
        return run

    async def _supervise(self, run: JobRun, job) -> None:
        executor = EXECUTORS.get(job.executor)
        try:
            if executor is None:
                run.emit(f"!! no executor registered for kind {job.executor!r}")
                run.exit_code = -1
            else:
                run.exit_code = await executor(run, job, run.args)
        except Exception as exc:  # noqa: BLE001 — surface any executor crash in the log
            run.emit(f"!! control-center error: {exc!r}")
            run.exit_code = -1
        finally:
            run.done = True
            run.emit(f"--- exit code: {run.exit_code} ---")
            status = (
                "cancelled" if run.cancel_flag
                else "ok" if run.exit_code == 0
                else "error"
            )
            log_tail = "\n".join(list(run.lines)[-400:])
            DB_INSTANCE.finish_run(run.run_id, run.exit_code, status, log_tail)

    def cancel(self, job_id: str) -> bool:
        run = self.latest(job_id)
        if not run or run.done:
            return False
        run.cancel_flag = True
        proc = run.process
        if proc is not None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
        return True


RUNS = RunManager()
