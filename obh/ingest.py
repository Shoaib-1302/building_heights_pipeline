"""Stage 1: stream raw Open Buildings v3 CSVs into tiled Parquet.

* Reads each CSV in blocks (constant memory, works on 20 GB files).
* Keeps buildings with confidence >= min_confidence, inside the bbox and,
  if configured, inside the country boundary (centroid test).
* Assigns a stable int64 building id: (S2 token as int) << 40 | raw row number.
  Re-running gives the same ids.
* Writes stage1_tiles/tile=<TID>/<token>_<batch>.parquet (hive layout).
* Resumable: a CSV marked done is skipped; a half-done CSV is cleaned and redone.
"""
from __future__ import annotations

import logging
import re
import time
from pathlib import Path

import h3
import numpy as np
import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import shapely

from .config import Config
from .grid import tile_ids
from .manifest import Manifest

log = logging.getLogger("obh.ingest")

CSV_COLUMNS = ["latitude", "longitude", "area_in_meters", "confidence", "geometry", "full_plus_code"]
CSV_TYPES = {
    "latitude": pa.float64(),
    "longitude": pa.float64(),
    "area_in_meters": pa.float32(),
    "confidence": pa.float32(),
    "geometry": pa.string(),
    "full_plus_code": pa.string(),
}
TOKEN_RE = re.compile(r"^([0-9a-fA-F]+)_buildings\.csv(\.gz)?$")

STAGE1_SCHEMA = pa.schema([
    ("bid", pa.int64()),
    ("lat", pa.float64()),
    ("lon", pa.float64()),
    ("area_m2", pa.float32()),
    ("confidence", pa.float32()),
    ("plus_code", pa.string()),
    ("h3_r9", pa.uint64()),
    ("wkt", pa.string()),
])


def find_csvs(raw_dir: Path):
    out = []
    for p in sorted(Path(raw_dir).iterdir()):
        m = TOKEN_RE.match(p.name)
        if m:
            out.append((m.group(1).lower(), p))
    return out


def load_country(path) -> "shapely.Geometry | None":
    if not path:
        return None
    import geopandas as gpd

    g = gpd.read_file(path)
    if g.crs is not None and g.crs.to_epsg() != 4326:
        g = g.to_crs(4326)
    geom = shapely.union_all(g.geometry.values)
    shapely.prepare(geom)
    return geom


def h3_cells(lat: np.ndarray, lon: np.ndarray, res: int) -> np.ndarray:
    f = h3.latlng_to_cell
    s2i = h3.str_to_int
    return np.fromiter((s2i(f(a, b, res)) for a, b in zip(lat.tolist(), lon.tolist())),
                       dtype=np.uint64, count=len(lat))


def _clean_partial(stage1_dir: Path, token: str):
    n = 0
    for f in stage1_dir.glob(f"tile=*/{token}_*.parquet"):
        f.unlink()
        n += 1
    if n:
        log.info("  removed %d partial files from an earlier interrupted run of %s", n, token)


def ingest_file(token: str, path: Path, cfg: Config, country=None) -> tuple[int, int]:
    icfg = cfg["ingest"]
    tile_deg = cfg["grid"]["tile_deg"]
    lon0, lat0, lon1, lat1 = icfg["bbox"]
    min_conf = float(icfg["min_confidence"])
    token_int = int(token, 16)
    base_id = np.int64(token_int) << np.int64(40)

    read_opts = pacsv.ReadOptions(block_size=int(icfg["csv_block_mb"]) * 1024 * 1024)
    conv_opts = pacsv.ConvertOptions(column_types=CSV_TYPES, include_columns=CSV_COLUMNS)
    reader = pacsv.open_csv(path, read_options=read_opts, convert_options=conv_opts)

    rows_read = rows_kept = 0
    batch_no = 0
    t0 = time.time()
    for batch in reader:
        n = batch.num_rows
        if n == 0:
            continue
        lat = batch.column("latitude").to_numpy(zero_copy_only=False)
        lon = batch.column("longitude").to_numpy(zero_copy_only=False)
        conf = batch.column("confidence").to_numpy(zero_copy_only=False)
        row_idx = np.arange(rows_read, rows_read + n, dtype=np.int64)
        rows_read += n

        keep = (conf >= min_conf) & (lon >= lon0) & (lon <= lon1) & (lat >= lat0) & (lat <= lat1)
        if country is not None and keep.any():
            idx = np.flatnonzero(keep)
            inside = shapely.contains_xy(country, lon[idx], lat[idx])
            keep[idx[~inside]] = False
        if not keep.any():
            continue

        sel = np.flatnonzero(keep)
        lat_k, lon_k = lat[sel], lon[sel]
        tids = tile_ids(lon_k, lat_k, tile_deg)
        table = pa.table({
            "bid": pa.array(base_id + row_idx[sel]),
            "lat": pa.array(lat_k),
            "lon": pa.array(lon_k),
            "area_m2": batch.column("area_in_meters").take(pa.array(sel)),
            "confidence": batch.column("confidence").take(pa.array(sel)),
            "plus_code": batch.column("full_plus_code").take(pa.array(sel)),
            "h3_r9": pa.array(h3_cells(lat_k, lon_k, 9)),
            "wkt": batch.column("geometry").take(pa.array(sel)),
        }, schema=STAGE1_SCHEMA)

        order = np.argsort(tids, kind="stable")
        tids_sorted = tids[order]
        table = table.take(pa.array(order))
        uniq, starts = np.unique(tids_sorted, return_index=True)
        ends = list(starts[1:]) + [len(tids_sorted)]
        for tid, s, e in zip(uniq, starts, ends):
            d = cfg.stage1_dir / f"tile={tid}"
            d.mkdir(parents=True, exist_ok=True)
            pq.write_table(table.slice(s, e - s), d / f"{token}_{batch_no:05d}.parquet", compression="zstd")
        rows_kept += len(sel)
        batch_no += 1
        if batch_no % 20 == 0:
            rate = rows_read / max(time.time() - t0, 1e-6)
            log.info("  %s: %s rows read, %s kept (%.0f rows/s)", token, f"{rows_read:,}", f"{rows_kept:,}", rate)
    return rows_read, rows_kept


def recount_tiles(cfg: Config, man: Manifest) -> dict:
    """Recompute building counts per tile from Parquet footers (cheap)."""
    counts = {}
    for d in cfg.stage1_dir.glob("tile=*"):
        tid = d.name.split("=", 1)[1]
        n = sum(pq.ParquetFile(f).metadata.num_rows for f in d.glob("*.parquet"))
        if n:
            counts[tid] = n
    man.reset_tile_counts()
    man.add_tile_counts(counts)
    return counts


def run(cfg: Config, only: list[str] | None = None, force: bool = False):
    cfg.ensure_dirs()
    man = Manifest(cfg.manifest_path)
    csvs = find_csvs(Path(cfg["raw_csv_dir"]))
    if only:
        only_l = {t.lower() for t in only}
        csvs = [c for c in csvs if c[0] in only_l]
    if not csvs:
        raise SystemExit(f"No *_buildings.csv files found in {cfg['raw_csv_dir']}")
    if not cfg["ingest"]["country_boundary"]:
        log.warning("No country_boundary set: keeping everything inside the bbox, which "
                    "includes parts of neighbouring countries. Set ingest.country_boundary for production.")
    country = load_country(cfg["ingest"]["country_boundary"])

    for token, path in csvs:
        status = man.csv_status(token)
        if status == "done" and not force:
            log.info("skip %s (already done)", path.name)
            continue
        log.info("ingest %s (%.2f GB)", path.name, path.stat().st_size / 1e9)
        _clean_partial(cfg.stage1_dir, token)
        man.csv_start(token, str(path))
        try:
            rr, rk = ingest_file(token, path, cfg, country)
            man.csv_done(token, rr, rk)
            log.info("  done %s: %s read, %s kept", token, f"{rr:,}", f"{rk:,}")
        except Exception as e:  # keep going with other files, record the error
            log.exception("  FAILED %s", token)
            man.csv_failed(token, repr(e))
    counts = recount_tiles(cfg, man)
    log.info("stage 1 complete: %d tiles, %s buildings", len(counts), f"{sum(counts.values()):,}")
    return counts
