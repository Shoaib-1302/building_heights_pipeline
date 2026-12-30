"""Stage 3: per-building height from the tile rasters.

For each tile:
  1. Rasterise the footprints onto the height raster grid (each pixel gets the
     row number of the building whose footprint contains the pixel centre).
  2. Per building: median / max / mean of the building pixels with height > 0.
     Median is the headline value (robust to a stray tall pixel from a tank or
     a neighbouring tower). Max is kept for reference.
  3. Footprints too small to own a pixel centre fall back to the pixel under
     their centroid.
  4. Floors = max(1, round((height - roof_allowance) / floor_height)).

Output: stage3_buildings/<TID>.parquet, one row per building.
"""
from __future__ import annotations

import logging
import multiprocessing as mp
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .config import HEIGHT_CLASSES, Config, load_config
from .h3fast import cell_to_parent
from .manifest import Manifest

log = logging.getLogger("obh.extract")


def find_rasters(raster_dir: Path, tid: str) -> list[Path]:
    return sorted(p for p in raster_dir.glob(f"{tid}*.tif") if not p.name.startswith("_"))


def read_tile_raster(paths: list[Path]):
    import rasterio
    from rasterio.merge import merge

    if len(paths) == 1:
        with rasterio.open(paths[0]) as r:
            return r.read(1), r.transform
    srcs = [rasterio.open(p) for p in paths]
    try:
        arr, transform = merge(srcs, nodata=0)
    finally:
        for s in srcs:
            s.close()
    return arr[0], transform


def per_building_stats(labels: np.ndarray, values: np.ndarray, n: int):
    """labels: int array (1..n, 0 = background). values: uint16 decimetres.
    Returns dict of arrays length n (index 0 = building 1)."""
    m = labels > 0
    lab = labels[m].astype(np.int64)
    val = values[m]
    n_px = np.bincount(lab, minlength=n + 1)[1:]
    pos = val > 0
    lab_p, val_p = lab[pos], val[pos].astype(np.float64)
    n_pos = np.bincount(lab_p, minlength=n + 1)[1:]
    s = np.bincount(lab_p, weights=val_p, minlength=n + 1)[1:]
    med = np.full(n, np.nan)
    mx = np.full(n, np.nan)
    if lab_p.size:
        order = np.lexsort((val_p, lab_p))
        l_s, v_s = lab_p[order], val_p[order]
        uniq, start, cnt = np.unique(l_s, return_index=True, return_counts=True)
        lo = v_s[start + (cnt - 1) // 2]
        hi = v_s[start + cnt // 2]
        med[uniq - 1] = (lo + hi) / 2.0
        mx[uniq - 1] = v_s[start + cnt - 1]
    with np.errstate(invalid="ignore", divide="ignore"):
        mean = np.where(n_pos > 0, s / np.maximum(n_pos, 1), np.nan)
        frac = np.where(n_px > 0, n_pos / np.maximum(n_px, 1), np.nan)
    return {"med_dm": med, "max_dm": mx, "mean_dm": mean, "n_px": n_px, "n_px_height": n_pos, "frac": frac}


def height_class(h: np.ndarray) -> np.ndarray:
    out = np.full(h.shape, None, dtype=object)
    for name, lo, hi in HEIGHT_CLASSES:
        out[(h >= lo) & (h < hi)] = name
    return out


def extract_tile(tid: str, raw_cfg: dict) -> dict:
    import rasterio.features
    import shapely

    cfg = load_config(None, raw_cfg)
    hc = cfg["heights"]
    tile_dir = cfg.stage1_dir / f"tile={tid}"
    rasters = find_rasters(cfg.raster_dir, tid)
    if not rasters:
        return {"tile_id": tid, "status": "no_raster"}

    tbl = pq.read_table(tile_dir)
    if "tile" in tbl.column_names:
        tbl = tbl.drop(["tile"])
    # The raw v3 CSVs contain exact duplicate footprints (seen: ~7% in 371).
    # Duplicates always share a centroid, so they land in the same tile: keep
    # the lowest bid of each identical geometry.
    tbl = tbl.sort_by("bid")
    wkt_np = tbl.column("wkt").to_numpy(zero_copy_only=False)
    _, first = np.unique(wkt_np, return_index=True)
    n_dup = tbl.num_rows - first.size
    if n_dup:
        tbl = tbl.take(pa.array(np.sort(first)))
    n = tbl.num_rows
    arr, transform = read_tile_raster(rasters)

    geoms = shapely.from_wkt(tbl.column("wkt").to_numpy(zero_copy_only=False), on_invalid="ignore")
    ok = ~shapely.is_missing(geoms)
    shapes = ((g, i + 1) for i, g in enumerate(geoms) if ok[i])
    labels = rasterio.features.rasterize(shapes, out_shape=arr.shape, transform=transform,
                                         fill=0, all_touched=False, dtype="int32")
    st = per_building_stats(labels, arr, n)
    del labels

    # centroid fallback for footprints that own no pixel centre
    lat = tbl.column("lat").to_numpy()
    lon = tbl.column("lon").to_numpy()
    source = np.where(st["n_px"] > 0, "polygon", "none").astype(object)
    need = np.flatnonzero(st["n_px"] == 0)
    if need.size:
        cols = np.floor((lon[need] - transform.c) / transform.a).astype(np.int64)
        rows = np.floor((lat[need] - transform.f) / transform.e).astype(np.int64)
        inside = (rows >= 0) & (rows < arr.shape[0]) & (cols >= 0) & (cols < arr.shape[1])
        idx = need[inside]
        v = arr[rows[inside], cols[inside]].astype(np.float64)
        has = v > 0
        st["med_dm"][idx[has]] = v[has]
        st["max_dm"][idx[has]] = v[has]
        st["mean_dm"][idx[has]] = v[has]
        source[idx] = "centroid"
    source[np.isnan(st["med_dm"]) & (source == "polygon")] = "polygon_no_height"
    source[np.isnan(st["med_dm"]) & (source == "centroid")] = "centroid_no_height"

    # second pass: buildings still without a height get the pixels their outline touches
    miss = np.isnan(st["med_dm"])
    if miss.any():
        shapes2 = ((g, i + 1) for i, g in enumerate(geoms) if ok[i])
        lab2 = rasterio.features.rasterize(shapes2, out_shape=arr.shape, transform=transform,
                                           fill=0, all_touched=True, dtype="int32")
        st2 = per_building_stats(lab2, arr, n)
        del lab2
        fill = miss & ~np.isnan(st2["med_dm"])
        for k in ("med_dm", "max_dm", "mean_dm"):
            st[k][fill] = st2[k][fill]
        source[fill] = "polygon_touched"

    h = st["med_dm"] / 10.0
    with np.errstate(invalid="ignore"):
        floors = np.where(np.isnan(h), np.nan,
                          np.maximum(1, np.round((h - float(hc["roof_allowance_m"])) / float(hc["floor_height_m"]))))
    area = tbl.column("area_m2").to_numpy().astype(np.float64)
    h3_9 = tbl.column("h3_r9").to_numpy()

    cols = {
        "bid": tbl.column("bid"),
        "lat": tbl.column("lat"),
        "lon": tbl.column("lon"),
        "area_m2": tbl.column("area_m2"),
        "confidence": tbl.column("confidence"),
        "plus_code": tbl.column("plus_code"),
        "tile_id": pa.array([tid] * n),
        "h3_r9": tbl.column("h3_r9"),
        "h3_r8": pa.array(cell_to_parent(h3_9, 8)),
        "h3_r7": pa.array(cell_to_parent(h3_9, 7)),
        # from_pandas=True turns NaN into a real null (DuckDB treats NaN as a value)
        "height_m": pa.array(np.round(h, 1), from_pandas=True),
        "height_max_m": pa.array(np.round(st["max_dm"] / 10.0, 1), from_pandas=True),
        "height_mean_m": pa.array(np.round(st["mean_dm"] / 10.0, 2), from_pandas=True),
        "n_px": pa.array(st["n_px"].astype(np.int32)),
        "frac_px_with_height": pa.array(np.round(st["frac"], 3).astype(np.float32), from_pandas=True),
        "height_source": pa.array(source.astype(str)),
        "floors_est": pa.array(floors.astype(np.float32), from_pandas=True),
        "height_class": pa.array(height_class(h)),
        "gfa_est_m2": pa.array(np.round(area * floors, 1), from_pandas=True),
        "height_flag": pa.array(np.where(st["max_dm"] / 10.0 > float(hc["max_plausible_height_m"]),
                                         "implausible", None).astype(object)),
    }
    if hc["keep_geometry"]:
        cols["wkt"] = tbl.column("wkt")
    out = pa.table(cols)
    cfg.stage3_dir.mkdir(parents=True, exist_ok=True)
    tmp = cfg.stage3_dir / f"{tid}.parquet.part"
    pq.write_table(out, tmp, compression="zstd")
    tmp.replace(cfg.stage3_dir / f"{tid}.parquet")
    n_h = int(np.sum(~np.isnan(h)))
    return {"tile_id": tid, "status": "done", "n": n, "n_with_height": n_h, "n_dup": int(n_dup)}


def run(cfg: Config, tiles: list[str] | None = None, force: bool = False, workers: int | None = None):
    man = Manifest(cfg.manifest_path)
    statuses = "('pending','no_raster','failed')" if not force else "('pending','no_raster','failed','done')"
    todo = [t["tile_id"] for t in man.tiles(f"n_buildings>0 AND extract_status IN {statuses}")]
    if tiles:
        todo = [t for t in todo if t in set(tiles)]
    workers = workers or int(cfg["heights"]["workers"])
    log.info("extract: %d tiles, %d workers", len(todo), workers)
    results = []
    if workers <= 1:
        it = ((tid, _safe(tid, cfg.raw)) for tid in todo)
        for i, (tid, r) in enumerate(it, 1):
            _record(man, r, i, len(todo))
            results.append(r)
    else:
        ctx = mp.get_context("spawn")
        with ProcessPoolExecutor(max_workers=workers, mp_context=ctx) as ex:
            futs = {ex.submit(_safe, tid, cfg.raw): tid for tid in todo}
            for i, f in enumerate(as_completed(futs), 1):
                r = f.result()
                _record(man, r, i, len(todo))
                results.append(r)
    return results


def _safe(tid, raw):
    try:
        return extract_tile(tid, raw)
    except Exception as e:
        import traceback
        return {"tile_id": tid, "status": "failed", "error": traceback.format_exc()[-2000:] or repr(e)}


def _record(man: Manifest, r: dict, i: int, total: int):
    if r["status"] == "done":
        man.set_tile(r["tile_id"], extract_status="done", n_with_height=r["n_with_height"],
                     n_unique=r["n"], n_duplicates=r["n_dup"], error=None)
        log.info("  [%d/%d] %s: %s buildings (%s duplicates dropped), %.1f%% with height", i, total,
                 r["tile_id"], f"{r['n']:,}", f"{r['n_dup']:,}", 100 * r["n_with_height"] / max(r["n"], 1))
    elif r["status"] == "no_raster":
        man.set_tile(r["tile_id"], extract_status="no_raster")
        log.warning("  [%d/%d] %s: no raster yet, skipped", i, total, r["tile_id"])
    else:
        man.set_tile(r["tile_id"], extract_status="failed", error=r.get("error"))
        log.error("  [%d/%d] %s FAILED\n%s", i, total, r["tile_id"], r.get("error"))
