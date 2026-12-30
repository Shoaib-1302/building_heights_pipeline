"""Standalone exporter for Open Buildings 2.5D Temporal first_year_detected rasters.

Outputs single-band uint16 GeoTIFFs (2016-2023, 0 = not detected above threshold)
aligned 1-to-1 with the height_dm raster grid.

Modes:
  direct : ee.data.computePixels straight to local rasters_first_year/ (good for tests).
  drive  : ee.batch.Export.image.toDrive in waves (use for all-India).
           Uses a separate Drive folder (obh_first_year_rasters) and state file
           (first_year_drive_state.json) so manifest.sqlite and height rasters stay untouched.

Usage:
  python export_first_year.py --mode direct --tiles T0062_0107
  python export_first_year.py --mode drive --limit 10
  python export_first_year.py --mode drive --watch
"""
from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

from obh.config import load_config
from obh.ee_heights import _compute_pixels_to_file, _splits, first_year_image, init_ee
from obh.grid import raster_grid, tile_bounds
from obh.manifest import Manifest

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("first_year")

ACTIVE_STATES = {"PENDING", "RUNNING", "READY", "CANCELLING"}


def _load_state(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def _save_state(path: Path, state: dict):
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(path)


def _refresh_states(ee, state: dict):
    ops = {}
    for op in ee.data.listOperations():
        md = op.get("metadata", {})
        if not md.get("description", "").startswith("obh_fy_"):
            continue
        op_id = op.get("name", "").rsplit("/", 1)[-1]
        ops[op_id] = {
            "state": md.get("state"),
            "error": (op.get("error") or {}).get("message"),
        }
    for tid, info in state.items():
        op = ops.get(info.get("task_id", ""))
        if op:
            info["state"] = op["state"]
            if op["error"]:
                info["error"] = op["error"]


def run_direct(ee, cfg, todo: list[str], out_dir: Path):
    e, g = cfg["earth_engine"], cfg["grid"]
    img = first_year_image(ee, cfg)
    n_sub = int(e["direct_subtiles"])
    out_dir.mkdir(parents=True, exist_ok=True)
    log.info("first_year direct export: %d tiles, %dx%d subtiles -> %s", len(todo), n_sub, n_sub, out_dir)

    for i, tid in enumerate(todo, 1):
        transform, W, H = raster_grid(tid, g["tile_deg"], g["buffer_deg"], e["export_scale_m"])
        px, x0, y1 = transform[0], transform[2], transform[5]
        cols = _splits(W, n_sub)
        rows = _splits(H, n_sub)
        try:
            for ri, (r0, r1) in enumerate(rows):
                for ci, (c0, c1) in enumerate(cols):
                    out = out_dir / f"{tid}_s{ri}{ci}.tif"
                    if out.exists():
                        continue
                    sub_t = [px, 0.0, x0 + c0 * px, 0.0, -px, y1 - r0 * px]
                    _compute_pixels_to_file(
                        ee, img, None, e["export_scale_m"], out,
                        transform=sub_t, wh=(c1 - c0, r1 - r0)
                    )
            log.info("  [%d/%d] %s ok", i, len(todo), tid)
        except Exception as ex:
            log.error("  [%d/%d] %s FAILED: %s", i, len(todo), tid, ex)


def run_drive(ee, cfg, todo: list[str], drive_folder: str, state_path: Path, watch: bool, poll_s: int):
    e, g = cfg["earth_engine"], cfg["grid"]
    img = first_year_image(ee, cfg)
    state = _load_state(state_path)
    max_tasks = int(e["max_running_tasks"])

    while True:
        _refresh_states(ee, state)
        active = sum(1 for v in state.values() if v.get("state") in ACTIVE_STATES)
        done = sum(1 for v in state.values() if v.get("state") == "SUCCEEDED")
        failed = sum(1 for v in state.values() if v.get("state") in ("FAILED", "CANCELLED"))
        slots = max(max_tasks - active, 0)

        remaining = [
            tid for tid in todo
            if state.get(tid, {}).get("state") not in (ACTIVE_STATES | {"SUCCEEDED"})
        ]
        submitted = 0
        for tid in remaining[:slots]:
            transform, W, H = raster_grid(tid, g["tile_deg"], g["buffer_deg"], e["export_scale_m"])
            x0, y0, x1, y1 = tile_bounds(tid, g["tile_deg"], g["buffer_deg"])
            task = ee.batch.Export.image.toDrive(
                image=img,
                description=f"obh_fy_{tid}",
                folder=drive_folder,
                fileNamePrefix=tid,
                region=ee.Geometry.Rectangle([x0, y0, x1, y1], "EPSG:4326", False),
                crs="EPSG:4326",
                crsTransform=transform,
                maxPixels=int(1e10),
                fileFormat="GeoTIFF",
                formatOptions={"cloudOptimized": True},
            )
            task.start()
            state[tid] = {"task_id": task.id, "state": "PENDING"}
            submitted += 1

        _save_state(state_path, state)
        log.info(
            "drive status: active=%d succeeded=%d failed=%d remaining=%d (submitted %d this round)",
            active + submitted, done, failed, len(remaining) - submitted, submitted,
        )
        if not watch or (len(remaining) - submitted == 0 and active + submitted == 0):
            break
        time.sleep(poll_s)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("-c", "--config", default="config_run.yaml")
    p.add_argument("--mode", choices=["direct", "drive"], default="direct")
    p.add_argument("--tiles", nargs="*", help="Specific tile IDs to export")
    p.add_argument("--limit", type=int, help="Max number of tiles to export")
    p.add_argument("--out-dir", default=None, help="Local dir for direct mode (default: rasters_first_year/)")
    p.add_argument("--drive-folder", default="obh_first_year_rasters", help="Google Drive folder for drive mode")
    p.add_argument("--state-file", default=None, help="JSON state file for drive mode")
    p.add_argument("--watch", action="store_true", help="Keep polling until all drive tasks finish")
    p.add_argument("--poll-s", type=int, default=120, help="Poll interval seconds in --watch mode")
    a = p.parse_args()

    cfg = load_config(a.config)
    ee = init_ee(cfg)

    if a.tiles:
        todo = list(a.tiles)
    else:
        man = Manifest(cfg.manifest_path)
        todo = [t["tile_id"] for t in man.tiles("n_buildings>0")]
    if a.limit:
        todo = todo[:a.limit]

    if a.mode == "direct":
        out_dir = Path(a.out_dir) if a.out_dir else (cfg.raster_dir.parent / "rasters_first_year")
        run_direct(ee, cfg, todo, out_dir)
    else:
        state_path = Path(a.state_file) if a.state_file else (cfg.work / "first_year_drive_state.json")
        run_drive(ee, cfg, todo, a.drive_folder, state_path, a.watch, a.poll_s)


if __name__ == "__main__":
    main()
