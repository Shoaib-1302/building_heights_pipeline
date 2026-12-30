"""Standalone extractor: attaches first_year_detected (2016-2023) to stage3_buildings parquets.

Reads:
  stage3_buildings/<TID>.parquet
  rasters_first_year/<TID>*.tif
Writes:
  stage3_with_year/<TID>.parquet (all original columns + first_year_detected + first_year_source)

Usage:
  python extract_first_year.py --tiles T0062_0107
  python extract_first_year.py --workers 4
  python extract_first_year.py --workers 4 --force
"""
from __future__ import annotations

import argparse
import logging
import multiprocessing as mp
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import rasterio.features
import shapely

from obh.config import load_config
from obh.extract import find_rasters, read_tile_raster

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("extract_yr")


def per_building_min_year(labels: np.ndarray, values: np.ndarray, n: int) -> np.ndarray:
    """Minimum positive year (2016-2023) per building label (1..n). NaN if none."""
    m = (labels > 0) & (values > 0)
    out = np.full(n, np.nan, dtype=np.float32)
    if not m.any():
        return out
    lab = labels[m].astype(np.int64)
    val = values[m].astype(np.float32)
    order = np.lexsort((val, lab))
    l_s, v_s = lab[order], val[order]
    _, first_idx = np.unique(l_s, return_index=True)
    out[l_s[first_idx] - 1] = v_s[first_idx]
    return out


def process_tile(tid: str, stage3_dir: str, yr_raster_dir: str, out_dir: str) -> dict:
    try:
        s3 = Path(stage3_dir)
        yr_d = Path(yr_raster_dir)
        out_d = Path(out_dir)

        in_pq = s3 / f"{tid}.parquet"
        if not in_pq.exists():
            return {"tile_id": tid, "status": "no_stage3"}
        rasters = find_rasters(yr_d, tid)
        if not rasters:
            return {"tile_id": tid, "status": "no_raster"}

        tbl = pq.read_table(in_pq)
        n = tbl.num_rows
        arr, transform = read_tile_raster(rasters)

        geoms = shapely.from_wkt(tbl.column("wkt").to_numpy(zero_copy_only=False), on_invalid="ignore")
        ok = ~shapely.is_missing(geoms)

        # Pass 1: polygon pixel centres
        shapes = ((g, i + 1) for i, g in enumerate(geoms) if ok[i])
        labels = rasterio.features.rasterize(
            shapes, out_shape=arr.shape, transform=transform, fill=0, all_touched=False, dtype="int32"
        )
        yr = per_building_min_year(labels, arr, n)
        n_px = np.bincount(labels[labels > 0].astype(np.int64), minlength=n + 1)[1:]
        del labels

        source = np.where(n_px > 0, "polygon", "none").astype(object)

        # Pass 2: centroid fallback for tiny footprints owning no pixel centre
        lat = tbl.column("lat").to_numpy()
        lon = tbl.column("lon").to_numpy()
        need = np.flatnonzero(n_px == 0)
        if need.size:
            cols = np.floor((lon[need] - transform.c) / transform.a).astype(np.int64)
            rows = np.floor((lat[need] - transform.f) / transform.e).astype(np.int64)
            inside = (rows >= 0) & (rows < arr.shape[0]) & (cols >= 0) & (cols < arr.shape[1])
            idx = need[inside]
            v = arr[rows[inside], cols[inside]]
            has = v > 0
            yr[idx[has]] = v[has].astype(np.float32)
            source[idx] = "centroid"

        source[np.isnan(yr) & (source == "polygon")] = "polygon_no_year"
        source[np.isnan(yr) & (source == "centroid")] = "centroid_no_year"

        # Pass 3: all_touched=True fallback for buildings still missing a year
        miss = np.isnan(yr)
        if miss.any():
            shapes2 = ((g, i + 1) for i, g in enumerate(geoms) if ok[i])
            lab2 = rasterio.features.rasterize(
                shapes2, out_shape=arr.shape, transform=transform, fill=0, all_touched=True, dtype="int32"
            )
            yr2 = per_building_min_year(lab2, arr, n)
            del lab2
            fill = miss & ~np.isnan(yr2)
            yr[fill] = yr2[fill]
            source[fill] = "polygon_touched"

        for col in ("first_year_detected", "first_year_source"):
            if col in tbl.column_names:
                tbl = tbl.drop([col])

        tbl = tbl.append_column("first_year_detected", pa.array(yr, from_pandas=True))
        tbl = tbl.append_column("first_year_source", pa.array(source.astype(str)))

        out_d.mkdir(parents=True, exist_ok=True)
        tmp = out_d / f"{tid}.parquet.part"
        pq.write_table(tbl, tmp, compression="zstd")
        tmp.replace(out_d / f"{tid}.parquet")

        n_yr = int(np.sum(~np.isnan(yr)))
        return {"tile_id": tid, "status": "done", "n": n, "n_with_year": n_yr}
    except Exception as e:
        return {"tile_id": tid, "status": "failed", "error": traceback.format_exc()[-1000:] or repr(e)}


def _log_result(r: dict, i: int, total: int):
    if r["status"] == "done":
        pct = 100 * r["n_with_year"] / max(r["n"], 1)
        log.info("  [%d/%d] %s: %s buildings, %.1f%% with first_year_detected", i, total, r["tile_id"], f"{r['n']:,}", pct)
    elif r["status"] == "failed":
        log.error("  [%d/%d] %s FAILED:\n%s", i, total, r["tile_id"], r.get("error"))
    else:
        log.warning("  [%d/%d] %s: %s", i, total, r["tile_id"], r["status"])


def main():
    p = argparse.ArgumentParser()
    p.add_argument("-c", "--config", default="config_run.yaml")
    p.add_argument("--tiles", nargs="*", help="Specific tile IDs to process")
    p.add_argument("--yr-rasters", default=None, help="Year raster dir (default: sibling rasters_first_year/)")
    p.add_argument("--out-dir", default=None, help="Output dir (default: sibling stage3_with_year/)")
    p.add_argument("--workers", type=int, default=3, help="Number of parallel worker processes")
    p.add_argument("--force", action="store_true", help="Re-extract tiles even if output parquet exists")
    a = p.parse_args()

    cfg = load_config(a.config)
    yr_dir = Path(a.yr_rasters) if a.yr_rasters else (cfg.raster_dir.parent / "rasters_first_year")
    out_dir = Path(a.out_dir) if a.out_dir else (cfg.stage3_dir.parent / "stage3_with_year")

    if a.tiles:
        todo = list(a.tiles)
    else:
        todo = sorted(p.stem for p in cfg.stage3_dir.glob("T*_*.parquet"))

    if not a.force:
        todo = [tid for tid in todo if not (out_dir / f"{tid}.parquet").exists()]

    log.info("extract_first_year: %d tiles, %d workers -> %s", len(todo), a.workers, out_dir)
    if not todo:
        return

    if a.workers <= 1:
        for i, tid in enumerate(todo, 1):
            r = process_tile(tid, str(cfg.stage3_dir), str(yr_dir), str(out_dir))
            _log_result(r, i, len(todo))
    else:
        ctx = mp.get_context("spawn")
        with ProcessPoolExecutor(max_workers=a.workers, mp_context=ctx) as ex:
            futs = {
                ex.submit(process_tile, tid, str(cfg.stage3_dir), str(yr_dir), str(out_dir)): tid
                for tid in todo
            }
            for i, f in enumerate(as_completed(futs), 1):
                _log_result(f.result(), i, len(todo))


if __name__ == "__main__":
    main()
