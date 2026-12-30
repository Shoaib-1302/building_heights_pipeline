"""Stage 4: roll per-building heights up to H3 cells and to boundary layers.

DuckDB does the heavy group-bys straight off the Parquet files, so all-India
(hundreds of millions of rows) runs out-of-core on a laptop.

Every output row carries the same metric set:
  n_buildings, n_with_height, pct_with_height, footprint_m2, area_m2,
  ground_coverage, height_{median,p75,p90,p95,p99,max}_m, height_areaweighted_m,
  floors_{median,mode,p90,p99,max}, n_<height class>, pct_highrise_15m,
  gfa_est_m2, observed_far, tallest_{bid,lat,lon,height_m}
`observed_far` = estimated gross floor area / land area: what has actually been
built, NOT the permissible FAR.
"""
from __future__ import annotations

import logging
from pathlib import Path

import duckdb
import h3
import numpy as np
import pandas as pd

from .config import HEIGHT_CLASSES, Config

log = logging.getLogger("obh.aggregate")


def _con(cfg: Config) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    tmp = cfg.work / "duckdb_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    con.execute(f"SET temp_directory='{tmp.as_posix()}'")
    con.execute("SET preserve_insertion_order=false")
    con.execute("SET threads=1")
    con.execute("SET memory_limit='4GB'")
    glob = (cfg.stage3_dir / "*.parquet").as_posix()
    cap = float(cfg["heights"]["max_plausible_height_m"])
    con.execute(f"""
        CREATE OR REPLACE VIEW b AS
        SELECT bid, lat, lon, area_m2, h3_r9, h3_r8, h3_r7, height_class, height_source,
               CASE WHEN height_m <= {cap} THEN height_m END AS height_m,
               CASE WHEN height_m <= {cap} THEN floors_est END AS floors_est,
               CASE WHEN height_m <= {cap} THEN gfa_est_m2 END AS gfa_est_m2
        FROM read_parquet('{glob}', union_by_name=True)
    """)
    return con


def metric_sql(group_expr: str, source: str = "b") -> str:
    cls = ",\n".join(
        f"SUM(CASE WHEN height_class='{n}' THEN 1 ELSE 0 END) AS n_{n}" for n, _, _ in HEIGHT_CLASSES)
    return f"""
    SELECT {group_expr} AS unit_id,
      COUNT(*) AS n_buildings,
      COUNT(height_m) AS n_with_height,
      SUM(area_m2) AS footprint_m2,
      MEDIAN(height_m) AS height_median_m,
      QUANTILE_CONT(height_m, 0.75) AS height_p75_m,
      QUANTILE_CONT(height_m, 0.90) AS height_p90_m,
      QUANTILE_CONT(height_m, 0.95) AS height_p95_m,
      QUANTILE_CONT(height_m, 0.99) AS height_p99_m,
      MAX(height_m) AS height_max_m,
      SUM(height_m * area_m2) / NULLIF(SUM(CASE WHEN height_m IS NOT NULL THEN area_m2 END), 0) AS height_areaweighted_m,
      MEDIAN(floors_est) AS floors_median,
      MODE(floors_est) AS floors_mode,
      QUANTILE_DISC(floors_est, 0.90) AS floors_p90,
      QUANTILE_DISC(floors_est, 0.99) AS floors_p99,
      MAX(floors_est) AS floors_max,
      {cls},
      SUM(gfa_est_m2) AS gfa_est_m2,
      SUM(CASE WHEN height_m IS NOT NULL THEN area_m2 END) AS footprint_with_height_m2,
      ARG_MAX(bid, height_m) AS tallest_bid,
      ARG_MAX(lat, height_m) AS tallest_lat,
      ARG_MAX(lon, height_m) AS tallest_lon
    FROM {source}
    GROUP BY 1
    """


def finish(df: pd.DataFrame, area_m2: pd.Series, min_n: int) -> pd.DataFrame:
    df = df.copy()
    df["area_m2"] = area_m2.values
    df["pct_with_height"] = 100 * df["n_with_height"] / df["n_buildings"]
    df["ground_coverage"] = df["footprint_m2"] / df["area_m2"]
    hr = [f"n_{n}" for n, lo, _ in HEIGHT_CLASSES if lo >= 15]
    df["pct_highrise_15m"] = 100 * df[hr].sum(axis=1) / df["n_with_height"].replace(0, np.nan)
    # GFA only counts buildings with a height: scale it up to the full footprint
    # so missing heights do not deflate FAR, and keep the raw number too.
    scale = df["footprint_m2"] / df["footprint_with_height_m2"].replace(0, np.nan)
    df["gfa_est_m2_scaled"] = df["gfa_est_m2"] * scale
    df["observed_far"] = df["gfa_est_m2_scaled"] / df["area_m2"]
    df["tallest_height_m"] = df["height_max_m"]
    stat_cols = [c for c in df.columns if c.startswith(("height_", "floors_", "pct_highrise", "observed_far", "tallest_"))]
    low = df["n_buildings"] < min_n
    df.loc[low, stat_cols] = np.nan
    df["low_sample"] = low
    for c in [c for c in df.columns if c.endswith("_m") or c.endswith("_m2") or c in ("ground_coverage", "observed_far", "pct_with_height", "pct_highrise_15m")]:
        if df[c].dtype.kind == "f":
            df[c] = df[c].round(3)
    return df


def h3_level(cfg: Config, con, res: int) -> pd.DataFrame:
    col = f"h3_r{res}"
    cached_pq = Path(cfg.out_dir) / f"{col}.parquet"
    if cached_pq.exists() and cached_pq.stat().st_size > 1_000_000:
        log.info(f"{col}: reusing pre-computed {cached_pq} ({cached_pq.stat().st_size / 1e6:.1f} MB)")
        return pd.read_parquet(cached_pq)
    parts = []
    local_con = _con(cfg)
    try:
        for k in range(64):
            if k > 0 and k % 8 == 0:
                local_con.close()
                local_con = _con(cfg)
            sql = metric_sql(col).replace("FROM b", f"FROM b WHERE (h3_r7 & 63) = {k}")
            parts.append(local_con.execute(sql).df())
            if (k + 1) % 16 == 0:
                log.info(f"h3_r{res}: completed {k + 1}/64 buckets")
    finally:
        local_con.close()
    df = pd.concat(parts, ignore_index=True)
    cells = df["unit_id"].astype("uint64").to_numpy()
    strs = [h3.int_to_str(int(c)) for c in cells]
    area = pd.Series([h3.cell_area(s, unit="m^2") for s in strs])
    df["unit_id"] = strs
    df.insert(1, "lat", [h3.cell_to_latlng(s)[0] for s in strs])
    df.insert(2, "lon", [h3.cell_to_latlng(s)[1] for s in strs])
    df["tallest_bid"] = df["tallest_bid"].astype("Int64")
    return finish(df, area, int(cfg["aggregate"]["min_buildings_per_cell"]))


def h3_polygons(ids):
    from shapely.geometry import Polygon

    return [Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(s)]) for s in ids]


def boundary_level(cfg: Config, con, spec: dict, export_buildings: bool = False) -> tuple:
    import geopandas as gpd

    name, idf = spec["name"], spec["id_field"]
    namef = spec.get("name_field", idf)
    extra = list(spec.get("extra_fields") or [])
    g = gpd.read_file(spec["path"])
    if g.crs is None:
        g = g.set_crs(4326)
    g = g.to_crs(4326)
    g = g[[idf] + ([namef] if namef != idf else []) + extra + ["geometry"]].copy()
    if g[idf].duplicated().any():
        dup = g[idf][g[idf].duplicated()].unique()[:5]
        raise SystemExit(f"[{name}] id_field '{idf}' is not unique, e.g. {list(dup)}")
    g["geometry"] = g.geometry.make_valid()
    x0, y0, x1, y1 = g.total_bounds
    pts = con.execute(
        f"SELECT bid, lat, lon FROM b WHERE lon BETWEEN {x0} AND {x1} AND lat BETWEEN {y0} AND {y1}").df()
    pgdf = gpd.GeoDataFrame(pts, geometry=gpd.points_from_xy(pts.lon, pts.lat), crs=4326)
    j = gpd.sjoin(pgdf, g[[idf, "geometry"]], predicate="within", how="inner")
    j = j.drop_duplicates("bid")[["bid", idf]].rename(columns={idf: "unit_id"})
    log.info("  [%s] %s buildings fall inside %d polygons", name, f"{len(j):,}", len(g))
    con.register("bw", j)
    con.execute("CREATE OR REPLACE TEMP VIEW bj AS SELECT b.*, bw.unit_id FROM b JOIN bw USING (bid)")
    df = con.execute(metric_sql("unit_id", "bj")).df()
    utm = g.estimate_utm_crs()
    areas = g.set_index(idf).to_crs(utm).area
    df = g.drop(columns="geometry").rename(columns={idf: "unit_id"}).merge(df, on="unit_id", how="left")
    df["n_buildings"] = df["n_buildings"].fillna(0).astype(int)
    df["tallest_bid"] = df["tallest_bid"].astype("Int64")
    df = finish(df, areas.reindex(df["unit_id"]).reset_index(drop=True), int(cfg["aggregate"]["min_buildings_per_cell"]))
    geoms = g.set_index(idf).geometry.reindex(df["unit_id"]).values
    if export_buildings:
        out = cfg.out_dir / f"buildings_{name}.parquet"
        glob = (cfg.stage3_dir / "*.parquet").as_posix()
        con.execute(f"""COPY (SELECT s.*, bw.unit_id AS {name}_id FROM read_parquet('{glob}', union_by_name=True) s JOIN bw USING (bid))
                        TO '{out.as_posix()}' (FORMAT PARQUET, COMPRESSION ZSTD)""")
        log.info("  [%s] per-building file: %s", name, out)
    con.unregister("bw")
    return df, geoms


def write_outputs(df: pd.DataFrame, cfg: Config, stem: str, geoms=None, gpkg: bool = True):
    import geopandas as gpd

    out = cfg.out_dir
    out.mkdir(parents=True, exist_ok=True)
    df.to_parquet(out / f"{stem}.parquet", index=False)
    df.to_csv(out / f"{stem}.csv", index=False)
    if gpkg and geoms is not None:
        gdf = gpd.GeoDataFrame(df, geometry=list(geoms), crs=4326)
        gdf.to_file(out / f"{stem}.gpkg", layer=stem, driver="GPKG")
    log.info("  wrote %s (.parquet/.csv%s): %d rows", stem, "/.gpkg" if gpkg and geoms is not None else "", len(df))


def run(cfg: Config, levels: list[str] | None = None, export_buildings: bool = False, gpkg: bool = True):
    con = _con(cfg)
    n = con.execute("SELECT COUNT(*) FROM b").fetchone()[0]
    if n == 0:
        raise SystemExit("No stage 3 output found. Run `obh extract` first.")
    log.info("aggregate: %s buildings with stage-3 output", f"{n:,}")
    results = {}
    for res in cfg["aggregate"]["h3_resolutions"]:
        key = f"h3_r{res}"
        if levels and key not in levels:
            continue
        df = h3_level(cfg, con, int(res))
        write_outputs(df, cfg, key, h3_polygons(df["unit_id"]) if gpkg else None, gpkg)
        results[key] = df
    for spec in cfg["aggregate"]["boundaries"] or []:
        if levels and spec["name"] not in levels:
            continue
        df, geoms = boundary_level(cfg, con, spec, export_buildings)
        write_outputs(df, cfg, spec["name"], geoms, gpkg)
        results[spec["name"]] = df
    return results
