"""Central config — the single source of truth for the control center.

Reads YAML once at import (matching the osm-to-gramps / gda-sync convention).
This is the consolidation point for credentials: the control center and its
own Gramps client read from here. (The existing sync *scripts* still read their
own config.yaml for now — see README "Deferred / next steps".)
"""

import os
from dataclasses import dataclass

import yaml


@dataclass(frozen=True)
class GrampsCfg:
    base_url: str
    username: str
    password: str
    public_url: str


@dataclass(frozen=True)
class ServicesCfg:
    osm_to_gramps_url: str
    face_linker_url: str


@dataclass(frozen=True)
class Config:
    gramps: GrampsCfg
    services: ServicesCfg
    job_dirs: dict
    db_path: str


def load_config(path: str | None = None) -> Config:
    path = path or os.environ.get("CONTROL_CENTER_CONFIG", "/app/config.yaml")
    with open(path) as f:
        raw = yaml.safe_load(f)

    g = raw["gramps"]
    s = raw.get("services", {})
    return Config(
        gramps=GrampsCfg(
            base_url=g["base_url"].rstrip("/"),
            username=g["username"],
            password=g["password"],
            public_url=g.get("public_url", "").rstrip("/"),
        ),
        services=ServicesCfg(
            osm_to_gramps_url=s.get("osm_to_gramps_url", "").rstrip("/"),
            face_linker_url=s.get("face_linker_url", "").rstrip("/"),
        ),
        job_dirs=dict(raw.get("job_dirs", {})),
        db_path=raw.get("db_path", "/data/control-center.db"),
    )


CONFIG = load_config()
