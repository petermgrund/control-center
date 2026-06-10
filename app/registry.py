"""Job registry. Jobs are data (jobs.yaml); executors are code.

A Job is the one uniform unit the dashboard, run history, and (later)
scheduling all operate on — without caring what it runs underneath. This is
what makes the center extensible:

  * Add a job              -> edit app/jobs.yaml
  * Add a *kind* of job    -> add an executor in app/executors/ and map it

Executor kinds today: "script" (subprocess), "osm" (batch HTTP), and the
special "link" (a link-out tile, not actually run here).
"""

from dataclasses import dataclass, field
from pathlib import Path

import yaml

JOBS_FILE = Path(__file__).parent / "jobs.yaml"


@dataclass(frozen=True)
class Param:
    name: str
    label: str
    type: str  # bool | select | int
    default: object = None
    options: list = field(default_factory=list)


@dataclass(frozen=True)
class Job:
    id: str
    label: str
    category: str
    executor: str
    spec: dict = field(default_factory=dict)
    params: list = field(default_factory=list)
    link: str | None = None  # config.services attribute name for link-out tiles
    description: str = ""


def _load_jobs() -> dict:
    raw = yaml.safe_load(JOBS_FILE.read_text())
    jobs: dict[str, Job] = {}
    for j in raw["jobs"]:
        params = [
            Param(
                name=p["name"],
                label=p["label"],
                type=p["type"],
                default=p.get("default"),
                options=p.get("options", []),
            )
            for p in j.get("params", [])
        ]
        jobs[j["id"]] = Job(
            id=j["id"],
            label=j["label"],
            category=j.get("category", ""),
            executor=j["executor"],
            spec=j.get("spec", {}),
            params=params,
            link=j.get("link"),
            description=j.get("description", ""),
        )
    return jobs


JOBS = _load_jobs()
