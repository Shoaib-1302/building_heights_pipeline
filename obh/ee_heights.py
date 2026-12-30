"""Stage 2: pull Open Buildings 2.5D Temporal heights out of Earth Engine.

Output per tile: a single-band uint16 GeoTIFF, EPSG:4326, height in DECIMETRES
(0 = no building / presence below threshold). Grid is fixed by obh.grid so every
run produces identical pixel alignment.

Two modes
  drive  : Export.image.toDrive batch tasks, submitted in waves. Use for all-India.
           Sync the Drive folder to `raster_dir` (Google Drive for desktop) or
           download it, then run `obh rasters-scan`.
  direct : ee.data.computePixels straight to `raster_dir`. No Drive needed.
           Good for a city pilot (tens of tiles); slow for the whole country.

Run `obh ee-smoke` first: it checks the dataset id, band names, year filter and
prints heights around a known tall-building location.

Verified live in the Code Editor on 2026-11-18 (HITEC City, 600 m radius):
  bands building_fractional_count / building_height / building_presence;
  one image per S2 cell per year 2016-2023, stored in UTM at 0.5 m;
  filterDate(year) works; heights p50 20.2 m, p90 44.2 m, max 87.6 m.
  The 4 m EPSG:4326 export grid reproduces those numbers (p50 20.2, max 87.6).
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

from .config import Config
from .grid import raster_grid, tile_bounds
from .manifest import Manifest

log = logging.getLogger("obh.ee")

ACTIVE_STATES = {"PENDING", "RUNNING", "READY", "CANCELLING"}


# --------------------------------------------------------------------------
# Earth Engine setup
# --------------------------------------------------------------------------
def init_ee(cfg: Config):
    import ee

    project = cfg["earth_engine"]["project"]
    if not project or project == "your-gcp-project-id":
        raise SystemExit("Set earth_engine.project in config.yaml to your EE-enabled Cloud project id.")
    try:
        ee.Initialize(project=project)
    except Exception:
        log.info("Earth Engine not authenticated yet: opening the browser sign-in.")
        ee.Authenticate()
        ee.Initialize(project=project)
    return ee


def year_collection(ee, cfg: Config):
    """Images for the configured year. Tries a date filter first; if the
    collection has no system:time_start, falls back to the mid-year
    inference_time_epoch_s convention used in Google's example scripts."""
    e = cfg["earth_engine"]
    col = ee.ImageCollection(e["collection"])
    y = int(e["year"])
    by_date = col.filterDate(f"{y}-01-01", f"{y + 1}-01-01")
    if by_date.limit(1).size().getInfo() > 0:
        return by_date, "filterDate"
    epoch = ee.Date(f"{y}-06-30", "America/Los_Angeles").millis().divide(1000)
    by_epoch = col.filter(ee.Filter.eq("inference_time_epoch_s", epoch))
    if by_epoch.limit(1).size().getInfo() > 0:
        return by_epoch, "inference_time_epoch_s"
    raise SystemExit(f"No images for year {y} in {e['collection']}. Check the year / dataset id.")


def height_image(ee, cfg: Config, col=None):
    e = cfg["earth_engine"]
    if col is None:
        col, _ = year_collection(ee, cfg)
    img = col.mosaic()
    h = img.select(e["height_band"])
    p = img.select(e["presence_band"])
    return (h.updateMask(p.gte(float(e["presence_threshold"])))
             .multiply(10).round().clamp(0, 65535).toUint16().unmask(0)
             .rename("height_dm"))


def first_year_image(ee, cfg: Config, start_year: int = 2016, end_year: int = 2023):
    """Single-band uint16 GeoTIFF: earliest year (2016-2023) where building_presence >= threshold.
    0 = never detected above threshold."""
    e = cfg["earth_engine"]
    col = ee.ImageCollection(e["collection"]).select(e["presence_band"])
    thr = float(e["presence_threshold"])
    yearly = []
    for y in range(start_year, end_year + 1):
        img = col.filterDate(f"{y}-01-01", f"{y + 1}-01-01").mosaic()
        yr_img = ee.Image.constant(y).toUint16().where(img.lt(thr), 9999)
        yearly.append(yr_img.rename("first_year"))
    min_yr = ee.ImageCollection(yearly).min()
    return min_yr.where(min_yr.eq(9999), 0).toUint16().rename("first_year")


# --------------------------------------------------------------------------
# Smoke test
# --------------------------------------------------------------------------
def smoke_test(cfg: Config, lat: float, lon: float, radius_m: float = 600, download: bool = True):
    ee = init_ee(cfg)
    e = cfg["earth_engine"]
    col, how = year_collection(ee, cfg)
    pt = ee.Geometry.Point([lon, lat])
    region = pt.buffer(radius_m)
    first = ee.Image(col.filterBounds(pt).first())
    info = {
        "collection": e["collection"],
        "year_filter_used": how,
        "images_for_year_at_point": col.filterBounds(pt).size().getInfo(),
        "bands": first.bandNames().getInfo(),
        "native_scale_m": first.select(e["height_band"]).projection().nominalScale().getInfo(),
        "properties": first.propertyNames().getInfo(),
    }
    img = col.mosaic()
    pres = img.select(e["presence_band"]).gte(float(e["presence_threshold"]))
    hts = img.select(e["height_band"]).updateMask(pres)
    stats = hts.reduceRegion(
        reducer=ee.Reducer.percentile([50, 90, 99]).combine(ee.Reducer.max(), "", True).combine(ee.Reducer.count(), "", True),
        geometry=region, scale=float(e["export_scale_m"]), maxPixels=1e9).getInfo()
    info["height_stats_m_in_radius"] = stats
    for k, v in info.items():
        print(f"{k:28s}: {v}")
    if download:
        out = cfg.raster_dir / "_smoke_test.tif"
        out.parent.mkdir(parents=True, exist_ok=True)
        d = 0.01
        _compute_pixels_to_file(ee, height_image(ee, cfg, col), (lon - d, lat - d, lon + d, lat + d),
                                float(e["export_scale_m"]), out)
        import rasterio
        with rasterio.open(out) as r:
            a = r.read(1)
        print(f"{'download_test':28s}: {out} shape={a.shape} max_height_m={a.max() / 10:.1f} "
              f"building_px={(a > 0).mean() * 100:.1f}%")
    return info


# --------------------------------------------------------------------------
# Direct mode (computePixels)
# --------------------------------------------------------------------------
def _compute_pixels_to_file(ee, image, bounds, scale_m, out: Path, transform=None, wh=None, retries=6):
    from .grid import pixel_size_deg

    if transform is None:
        x0, y0, x1, y1 = bounds
        px = pixel_size_deg(scale_m)
        w, h = int(round((x1 - x0) / px)), int(round((y1 - y0) / px))
        transform = [px, 0.0, x0, 0.0, -px, y1]
    else:
        w, h = wh
    req = {
        "expression": image,
        "fileFormat": "GEO_TIFF",
        "grid": {
            "dimensions": {"width": w, "height": h},
            "affineTransform": {"scaleX": transform[0], "shearX": 0, "translateX": transform[2],
                                "shearY": 0, "scaleY": transform[4], "translateY": transform[5]},
            "crsCode": "EPSG:4326",
        },
    }
    delay = 5
    for attempt in range(retries):
        try:
            data = ee.data.computePixels(req)
            tmp = out.with_suffix(".part")
            tmp.write_bytes(data)
            tmp.replace(out)
            return
        except Exception as ex:  # quota / transient errors
            if attempt == retries - 1:
                raise
            log.warning("    computePixels failed (%s); retry in %ss", str(ex)[:120], delay)
            time.sleep(delay)
            delay = min(delay * 2, 120)


def run_direct(cfg: Config, tiles: list[str] | None = None, limit: int | None = None):
    ee = init_ee(cfg)
    man = Manifest(cfg.manifest_path)
    e, g = cfg["earth_engine"], cfg["grid"]
    img = height_image(ee, cfg)
    todo = _select_tiles(man, tiles, statuses=("pending", "failed"))
    if limit:
        todo = todo[:limit]
    n_sub = int(e["direct_subtiles"])
    log.info("direct download: %d tiles, %dx%d requests each", len(todo), n_sub, n_sub)
    for i, tid in enumerate(todo, 1):
        transform, W, H = raster_grid(tid, g["tile_deg"], g["buffer_deg"], e["export_scale_m"])
        px, x0, y1 = transform[0], transform[2], transform[5]
        try:
            cols = _splits(W, n_sub)
            rows = _splits(H, n_sub)
            for ri, (r0, r1) in enumerate(rows):
                for ci, (c0, c1) in enumerate(cols):
                    out = cfg.raster_dir / f"{tid}_s{ri}{ci}.tif"
                    if out.exists():
                        continue
                    sub_t = [px, 0.0, x0 + c0 * px, 0.0, -px, y1 - r0 * px]
                    _compute_pixels_to_file(ee, img, None, e["export_scale_m"], out,
                                            transform=sub_t, wh=(c1 - c0, r1 - r0))
            man.set_tile(tid, raster_status="local", error=None)
            log.info("  [%d/%d] %s ok", i, len(todo), tid)
        except Exception as ex:
            man.set_tile(tid, raster_status="failed", error=repr(ex)[:2000])
            log.error("  [%d/%d] %s FAILED: %s", i, len(todo), tid, ex)


def _splits(n: int, k: int):
    edges = [round(n * i / k) for i in range(k + 1)]
    return [(edges[i], edges[i + 1]) for i in range(k)]


# --------------------------------------------------------------------------
# Drive mode (batch export, waves)
# --------------------------------------------------------------------------
def _operations_by_task_id(ee) -> dict:
    """Map EE task id -> state. Keyed by task id (the last part of the operation
    name), not description, because a retried tile reuses its description."""
    out = {}
    for op in ee.data.listOperations():
        md = op.get("metadata", {})
        if not md.get("description", "").startswith("obh_"):
            continue
        tid = op.get("name", "").rsplit("/", 1)[-1]
        out[tid] = {"state": md.get("state"), "error": (op.get("error") or {}).get("message")}
    return out


def refresh_drive_states(ee, man: Manifest):
    ops = _operations_by_task_id(ee)
    for t in man.tiles("raster_status IN ('submitted','exported','failed')"):
        op = ops.get(t["ee_task_id"] or "")
        if not op:
            continue
        state = op["state"]
        new = {"ee_state": state}
        if state == "SUCCEEDED" and t["raster_status"] == "submitted":
            new["raster_status"] = "exported"
        elif state in ("FAILED", "CANCELLED") and t["raster_status"] == "submitted":
            new["raster_status"] = "failed"
            new["error"] = op["error"]
        man.set_tile(t["tile_id"], **new)
    return ops


def run_drive(cfg: Config, tiles: list[str] | None = None, watch: bool = False, poll_s: int = 120):
    ee = init_ee(cfg)
    man = Manifest(cfg.manifest_path)
    e, g = cfg["earth_engine"], cfg["grid"]
    img = height_image(ee, cfg)
    while True:
        refresh_drive_states(ee, man)
        active = man.tiles("raster_status='submitted' AND (ee_state IS NULL OR ee_state IN ('PENDING','RUNNING','READY'))")
        slots = int(e["max_running_tasks"]) - len(active)
        todo = _select_tiles(man, tiles, statuses=("pending", "failed"))
        for tid in todo[:max(slots, 0)]:
            transform, W, H = raster_grid(tid, g["tile_deg"], g["buffer_deg"], e["export_scale_m"])
            x0, y0, x1, y1 = tile_bounds(tid, g["tile_deg"], g["buffer_deg"])
            task = ee.batch.Export.image.toDrive(
                image=img, description=f"obh_{tid}", folder=e["drive_folder"], fileNamePrefix=tid,
                region=ee.Geometry.Rectangle([x0, y0, x1, y1], "EPSG:4326", False),
                crs="EPSG:4326", crsTransform=transform, maxPixels=int(1e10),
                fileFormat="GeoTIFF", formatOptions={"cloudOptimized": True})
            task.start()
            man.set_tile(tid, raster_status="submitted", ee_task_id=task.id, ee_state="PENDING", error=None)
        s = man.summary()["raster"]
        log.info("raster status: %s (submitted %d this round)", s, max(min(slots, len(todo)), 0))
        remaining = len(_select_tiles(man, tiles, statuses=("pending", "failed", "submitted")))
        if not watch or remaining == 0:
            break
        time.sleep(poll_s)


def scan_rasters(cfg: Config):
    """Mark tiles whose GeoTIFF(s) are present locally in raster_dir."""
    man = Manifest(cfg.manifest_path)
    present = {}
    for f in cfg.raster_dir.glob("T*_*.tif"):
        tid = f.name[:10]
        present[tid] = present.get(tid, 0) + 1
    n = 0
    for t in man.tiles("n_buildings>0"):
        if t["tile_id"] in present and t["raster_status"] != "local":
            man.set_tile(t["tile_id"], raster_status="local")
            n += 1
    log.info("rasters-scan: %d tiles have local rasters (%d newly marked)", len(present), n)
    return present


def _select_tiles(man: Manifest, tiles, statuses):
    q = "n_buildings>0 AND raster_status IN (%s)" % ",".join("?" * len(statuses))
    rows = [t["tile_id"] for t in man.tiles(q, tuple(statuses))]
    if tiles:
        want = set(tiles)
        rows = [r for r in rows if r in want]
    return rows
