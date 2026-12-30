"""Ground elevation per building from GEM-15 v1.1 (Earth Engine), tile by tile.
  python add_elevation.py --tiles T0062_0107 T0068_0124     # test
  python add_elevation.py --workers 4                       # every tile with a stage3 file
Writes C:/obh/work/elevation/<TID>.parquet: bid, tile_id, ground_elevation_m (DTM), surface_elevation_m (DSM), elevation_source.
Heights are above the EGM2008 geoid (about mean sea level). Credit: GEM-15 v1.1, produced by Google (CC BY 4.0).
"""
import argparse
import logging
import multiprocessing as mp
import time
import traceback
import warnings
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

COLL = "projects/climate-and-sustainability/assets/gem-15_v1_1"
NODATA = -9999.0
_EE = None
import os
os.environ["CPL_LOG"] = "NUL"
warnings.filterwarnings("ignore", category=UserWarning)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logging.getLogger("rasterio").setLevel(logging.ERROR)
logging.getLogger("ee").setLevel(logging.ERROR)
logging.getLogger("googleapiclient").setLevel(logging.ERROR)
log = logging.getLogger("elev")


def sample(a, rows, cols):
    """Value at (row, col); NaN if outside or empty. Returns (values, used_neighbourhood)."""
    H, W = a.shape
    out = np.full(rows.shape, np.nan, np.float32)
    inside = (rows >= 0) & (rows < H) & (cols >= 0) & (cols < W)
    v = np.full(rows.shape, NODATA, np.float32)
    v[inside] = a[rows[inside], cols[inside]]
    ok = v > -9000
    out[ok] = v[ok]
    nb = np.zeros(rows.shape, bool)
    miss = np.flatnonzero(inside & ~ok)
    if miss.size:
        st = np.stack([a[np.clip(rows[miss] + dr, 0, H - 1), np.clip(cols[miss] + dc, 0, W - 1)]
                       for dr in (-1, 0, 1) for dc in (-1, 0, 1)]).astype(np.float32)
        st[st < -9000] = np.nan
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            out[miss] = np.nanmedian(st, axis=0)
        nb[miss] = ~np.isnan(out[miss])
    return out, nb


def process(tid, config_path, stage3, out_dir):
    global _EE
    warnings.filterwarnings("ignore", category=UserWarning)
    logging.getLogger("rasterio").setLevel(logging.ERROR)
    logging.getLogger("googleapiclient").setLevel(logging.ERROR)
    t0 = time.time()
    try:
        from rasterio.io import MemoryFile

        from obh.config import load_config
        from obh.grid import raster_grid

        src = Path(stage3) / f"{tid}.parquet"
        if not src.exists():
            return {"tile_id": tid, "status": "no_stage3"}
        cfg = load_config(config_path)
        if _EE is None:
            from obh.ee_heights import init_ee
            _EE = init_ee(cfg)
        ee = _EE
        g = cfg["grid"]
        transform, W, H = raster_grid(tid, g["tile_deg"], g["buffer_deg"], 15)
        px, x0, y1 = transform[0], transform[2], transform[5]
        grid = {"dimensions": {"width": int(W), "height": int(H)},
                "affineTransform": {"scaleX": px, "shearX": 0, "translateX": x0, "shearY": 0, "scaleY": -px, "translateY": y1},
                "crsCode": "EPSG:4326"}
        band_groups = [
            ["dsm", "dsm_std"],
            ["dsm_percentile_5", "dsm_percentile_50"],
            ["dsm_percentile_95", "dtm"],
        ]
        arrays = []
        t = None
        for grp in band_groups:
            img = ee.ImageCollection(COLL).mosaic().select(grp).unmask(NODATA).toFloat()
            req = {"expression": img, "fileFormat": "GEO_TIFF", "grid": grid}
            data, last = None, None
            for attempt in range(4):
                try:
                    data = ee.data.computePixels(req)
                    break
                except Exception as ex:
                    last = ex
                    time.sleep(10 * (attempt + 1))
            if data is None:
                raise last
            with MemoryFile(data) as mf, mf.open() as r:
                arrays.append(r.read())
                t = r.transform
        arr = np.concatenate(arrays, axis=0)
        tbl = pq.read_table(src, columns=["bid", "lat", "lon"])
        lat, lon = tbl.column("lat").to_numpy(), tbl.column("lon").to_numpy()
        cols = np.floor((lon - t.c) / t.a).astype(np.int64)
        rows = np.floor((lat - t.f) / t.e).astype(np.int64)
        dsm, _ = sample(arr[0], rows, cols)
        dsm_std, _ = sample(arr[1], rows, cols)
        dsm_p5, _ = sample(arr[2], rows, cols)
        dsm_p50, _ = sample(arr[3], rows, cols)
        dsm_p95, _ = sample(arr[4], rows, cols)
        dtm, nb = sample(arr[5], rows, cols)
        source = np.where(np.isnan(dtm), None, np.where(nb, "neighbourhood", "centroid")).astype(object)
        n = tbl.num_rows
        out = pa.table({
            "bid": tbl.column("bid"),
            "tile_id": pa.array([tid] * n),
            "dsm": pa.array(np.round(dsm, 2).astype(np.float32), from_pandas=True),
            "dsm_std": pa.array(np.round(dsm_std, 2).astype(np.float32), from_pandas=True),
            "dsm_percentile_5": pa.array(np.round(dsm_p5, 2).astype(np.float32), from_pandas=True),
            "dsm_percentile_50": pa.array(np.round(dsm_p50, 2).astype(np.float32), from_pandas=True),
            "dsm_percentile_95": pa.array(np.round(dsm_p95, 2).astype(np.float32), from_pandas=True),
            "dtm": pa.array(np.round(dtm, 2).astype(np.float32), from_pandas=True),
            "elevation_source": pa.array(list(source)),
        })
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        tmp = Path(out_dir) / f"{tid}.parquet.part"
        pq.write_table(out, tmp, compression="zstd")
        tmp.replace(Path(out_dir) / f"{tid}.parquet")
        ok = ~np.isnan(dtm)
        return {"tile_id": tid, "status": "done", "n": n, "pct": 100 * ok.mean() if n else 0.0,
                "lo": float(np.nanmin(dtm)) if ok.any() else None, "hi": float(np.nanmax(dtm)) if ok.any() else None,
                "sec": time.time() - t0}
    except Exception:
        return {"tile_id": tid, "status": "failed", "error": traceback.format_exc()[-800:]}


def show(r, i, total):
    if r["status"] == "done":
        log.info("[%d/%d] %s: %s buildings, %.1f%% with elevation, DTM %s to %s m, %.0f s", i, total, r["tile_id"],
                 f"{r['n']:,}", r["pct"], r["lo"], r["hi"], r["sec"])
    elif r["status"] == "failed":
        log.error("[%d/%d] %s FAILED\n%s", i, total, r["tile_id"], r["error"])
    else:
        log.warning("[%d/%d] %s: %s", i, total, r["tile_id"], r["status"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-c", "--config", default="config_run.yaml")
    ap.add_argument("--tiles", nargs="*")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--stage3", default="C:/obh/work/stage3_buildings")
    ap.add_argument("--out-dir", default="C:/obh/work/elevation")
    a = ap.parse_args()
    todo = a.tiles or sorted(p.stem for p in Path(a.stage3).glob("T*_*.parquet"))
    if not a.force:
        todo = [t for t in todo if not (Path(a.out_dir) / f"{t}.parquet").exists()]
    log.info("elevation: %d tiles, %d workers", len(todo), a.workers)
    if a.workers <= 1:
        for i, t in enumerate(todo, 1):
            show(process(t, a.config, a.stage3, a.out_dir), i, len(todo))
    else:
        with ProcessPoolExecutor(max_workers=a.workers, mp_context=mp.get_context("spawn")) as ex:
            futs = [ex.submit(process, t, a.config, a.stage3, a.out_dir) for t in todo]
            for i, f in enumerate(as_completed(futs), 1):
                show(f.result(), i, len(todo))


if __name__ == "__main__":
    main()



