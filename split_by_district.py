"""Split the per-building results into one folder per state and district.

  python split_by_district.py --states GOA SIKKIM          # pilot
  python split_by_district.py --fresh                      # all of India (wipes the output folder first)
Reads C:/obh/work/stage3_buildings/*.parquet, assigns each building to a district polygon
(point in polygon, tile by tile), and writes
  <out>/<State>/<District>/<District>_building_heights[_partN].csv, _summary.csv, README.txt
plus <out>/district_map.csv, all_districts_summary.csv and unassigned_tiles.csv.
Not resumable: rerun with --fresh. Use --states to work in batches.
Heights are observed (Google height layer), not calibrated. Median is from 0.5 m bins (about +/-0.25 m).
"""
import argparse
import re
import shutil
import time
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd

KEEP = ["bid", "plus_code", "lat", "lon", "area_m2", "height_m", "height_max_m", "height_mean_m", "floors_est",
        "height_class", "height_source", "height_flag", "frac_px_with_height", "confidence", "gfa_est_m2", "tile_id", "wkt"]
BIN, NB = 0.5, 800


def slug(s):
    return re.sub(r"[^A-Za-z0-9]+", "_", str(s).strip().title()).strip("_") or "Unknown"


class Stat:
    def __init__(self, folder, name):
        self.folder, self.name = folder, name
        self.n = self.n_h = self.n_f = self.n_ge15 = 0
        self.sum_h = self.sum_f = 0.0
        self.hist = np.zeros(NB, dtype=np.int64)
        self.classes = Counter()
        self.part = self.rows_in_part = 0

    def add(self, sub):
        h = pd.to_numeric(sub["height_m"], errors="coerce").to_numpy(float)
        ok = ~np.isnan(h)
        self.n += len(sub)
        self.n_h += int(ok.sum())
        self.sum_h += float(h[ok].sum())
        self.n_ge15 += int((h[ok] >= 15).sum())
        self.hist += np.bincount(np.minimum((h[ok] / BIN).astype(int), NB - 1), minlength=NB)
        if "floors_est" in sub:
            f = pd.to_numeric(sub["floors_est"], errors="coerce").dropna()
            self.n_f += len(f)
            self.sum_f += float(f.sum())
        if "height_class" in sub:
            self.classes.update(sub["height_class"].fillna("none").astype(str).value_counts().to_dict())

    def write(self, df, max_rows):
        self.folder.mkdir(parents=True, exist_ok=True)
        pos = 0
        while pos < len(df):
            if self.part == 0 or self.rows_in_part >= max_rows:
                self.part += 1
                self.rows_in_part = 0
            take = df.iloc[pos:pos + max_rows - self.rows_in_part]
            p = self.folder / f"{self.name}_building_heights_part{self.part}.csv"
            take.to_csv(p, mode="a", header=self.rows_in_part == 0, index=False)
            self.rows_in_part += len(take)
            pos += len(take)

    def median(self):
        if not self.n_h:
            return None
        c = np.cumsum(self.hist)
        return round((int(np.searchsorted(c, self.n_h / 2)) + 0.5) * BIN, 2)

    def row(self, state, district):
        return {"state": state, "district": district, "buildings": self.n, "with_height": self.n_h,
                "pct_with_height": round(100 * self.n_h / self.n, 1) if self.n else None,
                "mean_height_m": round(self.sum_h / self.n_h, 2) if self.n_h else None,
                "median_height_m_approx": self.median(),
                "pct_15m_or_taller_of_with_height": round(100 * self.n_ge15 / self.n_h, 2) if self.n_h else None,
                "mean_floors_est": round(self.sum_f / self.n_f, 2) if self.n_f else None,
                "height_class_counts": "; ".join(f"{k}={v}" for k, v in sorted(self.classes.items()))}

    def finish(self, state, district):
        """Drop the _part1 suffix when there is only one part; write summary and README."""
        self.folder.mkdir(parents=True, exist_ok=True)
        if self.part == 1:
            p1 = self.folder / f"{self.name}_building_heights_part1.csv"
            if p1.exists():
                p1.replace(self.folder / f"{self.name}_building_heights.csv")
        row = self.row(state, district)
        pd.DataFrame([row]).to_csv(self.folder / f"{self.name}_summary.csv", index=False)
        note = "" if self.n else "\nNo buildings were found inside this district polygon (see district_map.csv).\n"
        (self.folder / "README.txt").write_text(
            f"{district}, {state}\nBuildings: {self.n:,}; with a height: {self.n_h:,}\n\n"
            "Heights are OBSERVED heights from Google's building height layer (Open Buildings 2.5D Temporal),\n"
            "not permissible heights. Not calibrated; provisional until sign-off. Buildings without a height have a blank\n"
            "height_m. Floors (floors_est) are an estimate from height.\n"
            "Credits: Google Open Buildings (CC BY 4.0 / ODbL). District boundaries: INDIA_DISTRICTS.geojson (check licence).\n"
            "Buildings are assigned to districts by their centre point; boundaries may differ from official ones." + note,
            encoding="utf-8")
        return row


def clean_geom(g):
    import shapely
    from shapely.geometry import MultiPolygon
    from shapely.ops import unary_union
    g = shapely.make_valid(g)
    if g.geom_type == "GeometryCollection":
        parts = [x for x in g.geoms if x.geom_type in ("Polygon", "MultiPolygon")]
        g = unary_union(parts) if parts else MultiPolygon()
    return g


def main():
    import geopandas as gpd
    import pyarrow.parquet as pq
    import shapely
    from shapely import STRtree

    p = argparse.ArgumentParser()
    p.add_argument("--districts", default=r"C:\Users\shoai\Downloads\INDIA_DISTRICTS.geojson")
    p.add_argument("--tiles-dir", default="C:/obh/work/stage3_buildings")
    p.add_argument("--out", default="C:/obh/work/outputs/BHD-6.7_District-wise-building")
    p.add_argument("--states", nargs="*")
    p.add_argument("--max-rows", type=int, default=1_000_000)
    p.add_argument("--fresh", action="store_true", help="delete existing state folders in --out first")
    a = p.parse_args()
    out = Path(a.out)

    g = gpd.read_file(a.districts)
    g = g.to_crs(4326) if g.crs else g.set_crs(4326)
    g = g[g["district"].notna() & g["state"].notna()].copy()   # drops the 28 disputed slivers
    g["geometry"] = [clean_geom(x) for x in g.geometry]
    g["state"] = g["state"].where(g["state"].notna(), "").astype(str).str.strip()
    g["district"] = g["district"].where(g["district"].notna(), "").astype(str).str.strip()
    g.loc[g["state"].isin(["", "nan", "None"]), "state"] = "UNNAMED STATE"
    blank = g["district"].isin(["", "nan", "None"])
    g.loc[blank, "district"] = "UNNAMED " + g.loc[blank, "objectid"].astype(str)
    if a.states:
        want = {s.upper() for s in a.states}
        g = g[g["state"].str.upper().isin(want)]
        if g.empty:
            raise SystemExit("No polygons for those states. Check spelling against the 'state' column.")
    g = g.reset_index(drop=True)
    dup = g.duplicated(["state", "district"], keep=False)
    g["folder_name"] = [slug(d) + (f"_{c}" if du else "") for d, c, du in zip(g["district"], g["objectid"], dup)]
    polys = np.array(list(g.geometry), dtype=object)
    shapely.prepare(polys)
    tree = STRtree(polys)

    if a.fresh and out.exists():
        for sub in out.iterdir():
            if sub.is_dir():
                shutil.rmtree(sub)
    out.mkdir(parents=True, exist_ok=True)
    stats = {i: Stat(out / slug(r.state) / r.folder_name, r.folder_name) for i, r in g.iterrows()}

    files = sorted(Path(a.tiles_dir).glob("*.parquet"))
    print(f"{len(g)} district polygons, {len(files)} tile files", flush=True)
    unassigned, t0 = [], time.time()
    for k, f in enumerate(files, 1):
        cols = [c for c in KEEP if c in pq.read_schema(f).names]
        df = pd.read_parquet(f, columns=cols)
        df = df.rename(columns={"plus_code": "full_plus_code"})
        if df.empty:
            continue
        lon, lat = df["lon"].to_numpy(float), df["lat"].to_numpy(float)
        idx = np.full(len(df), -1)
        for ci in tree.query(shapely.box(lon.min(), lat.min(), lon.max(), lat.max())):
            rem = np.where(idx < 0)[0]
            if not len(rem):
                break
            m = shapely.contains_xy(polys[ci], lon[rem], lat[rem])
            idx[rem[m]] = ci
        miss = int((idx < 0).sum())
        if miss:
            unassigned.append({"tile": f.stem, "buildings": miss, "lat": round(float(lat[idx < 0].mean()), 4),
                               "lon": round(float(lon[idx < 0].mean()), 4)})
        df["lat"], df["lon"] = df["lat"].round(6), df["lon"].round(6)
        for c in ("height_m", "height_max_m", "height_mean_m", "frac_px_with_height", "area_m2", "gfa_est_m2"):
            if c in df:
                df[c] = pd.to_numeric(df[c], errors="coerce").round(2)
        for di in np.unique(idx[idx >= 0]):
            sub = df[idx == di]
            stats[int(di)].add(sub)
            stats[int(di)].write(sub, a.max_rows)
        if k % 100 == 0:
            print(f"  {k}/{len(files)} tiles, {(time.time() - t0) / 60:.1f} min", flush=True)

    rows = []
    for i, r in g.iterrows():
        row = stats[i].finish(r.state, r.district)
        row.update({"folder": f"{slug(r.state)}/{r.folder_name}", "d_code": r.get("D_CODE"), "remarks": r.get("remarks")})
        rows.append(row)
    summ = pd.DataFrame(rows)
    summ.to_csv(out / "all_districts_summary.csv", index=False)
    summ[["state", "district", "folder", "d_code", "remarks", "buildings"]].to_csv(out / "district_map.csv", index=False)
    pd.DataFrame(unassigned).to_csv(out / "unassigned_tiles.csv", index=False)
    print(f"\n{summ['buildings'].sum():,} buildings in {(summ['buildings'] > 0).sum()} districts; "
          f"{(summ['buildings'] == 0).sum()} districts with none")
    print(f"Buildings in no selected district: {sum(u['buildings'] for u in unassigned):,}"
          + (" (expected when --states is used)" if a.states else " (coast, islands, boundary gaps; see unassigned_tiles.csv)"))
    low = summ[(summ["buildings"] > 0) & (summ["pct_with_height"] < 40)]
    print(f"{len(low)} districts have under 40% of buildings with a height")


if __name__ == "__main__":
    main()
