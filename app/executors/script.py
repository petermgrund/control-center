"""`script` executor — run a local sync script as a subprocess, streaming live.

The proven sync-control pattern: `python -u <script>` with stdout+stderr merged
and read line-by-line into the run buffer. cwd is the script's own directory, so
it still finds its own config.yaml (unchanged from how you run it today).
"""

import asyncio

from ..config import CONFIG


def _flags_to_args(args: dict, params: list) -> list[str]:
    """Turn the submitted flag values into CLI args, guided by the param specs."""
    out: list[str] = []
    by_name = {p.name: p for p in params}
    for name, val in args.items():
        spec = by_name.get(name)
        if not spec:
            continue
        if spec.type == "bool":
            if val:
                out.append(f"--{name}")
        elif spec.type == "select":
            if val:
                out += [f"--{name}", str(val)]
        elif spec.type == "int":
            if val:
                out += [f"--{name}", str(int(val))]
    return out


async def execute(run, job, args: dict) -> int:
    cwd = CONFIG.job_dirs.get(job.spec.get("dir_key"))
    if not cwd:
        run.emit(f"!! no directory configured for dir_key={job.spec.get('dir_key')!r}")
        return -1
    script = job.spec["script"]
    cmd = ["python", "-u", script, *_flags_to_args(args, job.params)]
    run.emit(f"$ {' '.join(cmd)}  (cwd={cwd})")

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        cwd=cwd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    run.process = proc
    assert proc.stdout is not None
    async for raw in proc.stdout:
        run.emit(raw.decode("utf-8", errors="replace").rstrip("\n"))
    await proc.wait()
    return proc.returncode if proc.returncode is not None else -1
