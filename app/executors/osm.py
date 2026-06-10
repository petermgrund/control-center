"""`osm` executor — batch boundary generation via the osm-to-gramps service.

Lists Gramps places, keeps the ones that carry an OpenStreetMap relation URL,
and asks osm-to-gramps to generate a boundary image for each (it skips ones
that already have a boundary unless force=True). Reuses the shared GrampsClient
— the consolidation in action.

NOT YET VERIFIED against the live tree: the place `urls` shape and the
osm-to-gramps response keys are assumed from the existing code, not observed on
your data. Do a first run with a small `limit` and read the log before trusting
it broadly.
"""

import asyncio

import httpx

from ..clients.gramps import GrampsClient, GrampsError
from ..config import CONFIG

_OSM_RELATION_MARKER = "openstreetmap.org/relation/"


def _has_osm_relation(place: dict) -> bool:
    for url in place.get("urls") or []:
        if _OSM_RELATION_MARKER in (url.get("path") or ""):
            return True
    return False


async def execute(run, job, args: dict) -> int:
    base = CONFIG.services.osm_to_gramps_url
    if not base:
        run.emit("!! services.osm_to_gramps_url is not configured")
        return -1

    force = bool(args.get("force"))
    limit = int(args.get("limit") or 0)

    run.emit(f"-> listing places from Gramps ({CONFIG.gramps.base_url}) …")
    try:
        async with GrampsClient() as gramps:
            places = await gramps.list_places(keys="handle,urls")
    except (GrampsError, httpx.HTTPError) as exc:
        run.emit(f"!! could not list places: {exc!r}")
        return -1

    candidates = [p["handle"] for p in places if p.get("handle") and _has_osm_relation(p)]
    run.emit(
        f"   {len(places)} places total; "
        f"{len(candidates)} carry an OSM relation URL (force={force})"
    )
    if limit > 0:
        candidates = candidates[:limit]
        run.emit(f"   limited to first {len(candidates)}")
    if not candidates:
        run.emit("   nothing to do")
        return 0

    created = wrote = skipped = failed = 0
    async with httpx.AsyncClient(timeout=httpx.Timeout(180.0)) as client:
        for i, handle in enumerate(candidates, 1):
            if run.cancel_flag:
                run.emit("-- cancelled --")
                break
            try:
                resp = await client.post(
                    f"{base}/generate",
                    json={"place_handle": handle, "force": force},
                )
            except httpx.HTTPError as exc:
                failed += 1
                run.emit(f"[{i}/{len(candidates)}] {handle}: request error {exc!r}")
                continue
            if resp.status_code >= 400:
                failed += 1
                run.emit(f"[{i}/{len(candidates)}] {handle}: HTTP {resp.status_code} {resp.text[:160]}")
                continue
            data = resp.json()
            if data.get("created"):
                created += 1
                run.emit(f"[{i}/{len(candidates)}] {handle}: created {data.get('media_path')}")
            elif data.get("geojson_written"):
                wrote += 1
                run.emit(f"[{i}/{len(candidates)}] {handle}: boundary geojson written")
            else:
                skipped += 1
                run.emit(f"[{i}/{len(candidates)}] {handle}: already present")

            # Throttle real fetches — polygons.openstreetmap.fr refuses rapid bursts;
            # skips don't fetch, so they don't need throttling.
            if (data.get("created") or data.get("geojson_written")) and not run.cancel_flag:
                await asyncio.sleep(1.0)

    run.emit(f"--- created={created} wrote={wrote} skipped={skipped} failed={failed} ---")
    return 0 if failed == 0 else 1
