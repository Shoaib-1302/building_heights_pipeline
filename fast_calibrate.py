"""Fast check of height-layer floors against known floor counts (e.g. OpenStreetMap levels).

  python fast_calibrate.py known_levels_only.csv --search-m 15
Each known point is matched only against the tile file(s) that contain it, so it reads a few hundred
small files, not the whole country. Writes calibrate_matches.csv and prints a summary.
known csv columns: name, lat, lon, floors.
"""
import argparse
import math
import time
from pathlib import Path

import numpy as np
import pandas as pd

TILE_DEG, BUF_DEG, LON0, LAT0 = 0.25, 0.002, 60.0, 0.0
COLS = ["bid", "lat", "lon", "area_m2", "height_m", "height_max_m", "floors_est", "height_source",
        "height_flag", "n_px", "frac_px_with_height"]
BANDS = [(1, 2, "1-2"), (3, 5, "3-5"), (6, 10, "6-10"), (11, 20, "11-20"), (21, 99, "21+")]


def tile_for(lat, lon):
    """Tile id from a position: row follows longitude, column follows latitude (checked on your cities)."""
    return f"T{int(math.floor((lon - LON0) / TILE_DEG)):04d}_{int(math.floor((lat - LAT0) / TILE_DEG)):04d}"


def candidate_tiles(lat, lon, buf=BUF_DEG):
    """The tile holding the point plus any neighbour whose buffered edge also covers it."""
    return {tile_for(lat + dy, lon + dx) for dx in (-buf, 0, buf) for dy in (-buf, 0, buf)}


def to_xy(lat, lon, lat0):
    k = 111_320.0
    return np.asarray(lon, float) * k * math.cos(math.radians(lat0)), np.asarray(lat, float) * 110_574.0


def nearest(pts_lat, pts_lon, b_lat, b_lon):
    """Index of the nearest building and its distance in metres, for each point."""
    lat0 = float(np.mean(pts_lat))
    px, py = to_xy(pts_lat, pts_lon, lat0)
    bx, by = to_xy(b_lat, b_lon, lat0)
    try:
        from scipy.spatial import cKDTree
        d, i = cKDTree(np.c_[bx, by]).query(np.c_[px, py])
        return i, d
    except ImportError:
        idx, dist = [], []
        for x, y in zip(px, py):
            dd = np.hypot(bx - x, by - y)
            j = int(dd.argmin())
            idx.append(j)
            dist.append(float(dd[j]))
        return np.array(idx), np.array(dist)


def band(f):
    for lo, hi, name in BANDS:
        if lo <= f <= hi:
            return name
    return "other"


def summarise(m):
    """m: one row per known point with matched, floors_known, floors_est, height_m, dist_m."""
    out = {"points": len(m), "matched": int(m["matched"].sum())}
    mm = m[m["matched"]]
    out["matched_share"] = round(len(mm) / len(m), 3) if len(m) else None
    has = mm[mm["floors_est"].notna()]
    out["matched_with_height"] = len(has)
    if len(has):
        err = has["floors_est"] - has["floors_known"]
        out["mean_error_floors"] = round(float(err.mean()), 2)
        out["mean_abs_error_floors"] = round(float(err.abs().mean()), 2)
        out["within_1_floor"] = round(float((err.abs() <= 1).mean()), 3)
    rows = []
    for _, _, name in BANDS:
        g = has[has["floors_known"].map(band) == name]
        if len(g):
            e = g["floors_est"] - g["floors_known"]
            rows.append({"known_floors": name, "n": len(g), "mean_error": round(float(e.mean()), 2),
                         "mean_abs_error": round(float(e.abs().mean()), 2), "within_1": round(float((e.abs() <= 1).mean()), 3)})
    return out, pd.DataFrame(rows)


def run(known, stage3, search_m, log=print):
    known = known.reset_index(drop=True)
    by_tile = {}
    for i, r in known.iterrows():
        for t in candidate_tiles(r["lat"], r["lon"]):
            by_tile.setdefault(t, []).append(i)
    best = {}                                  # point index -> (distance, building row dict)
    t0 = time.time()
    for n, (tile, idxs) in enumerate(sorted(by_tile.items()), 1):
        f = Path(stage3) / f"{tile}.parquet"
        if not f.exists():
            continue
        b = pd.read_parquet(f, columns=COLS)
        if b.empty:
            continue
        sub = known.loc[idxs]
        ib, d = nearest(sub["lat"].to_numpy(), sub["lon"].to_numpy(), b["lat"].to_numpy(), b["lon"].to_numpy())
        for k, j, dist in zip(idxs, ib, d):
            if dist <= search_m and (k not in best or dist < best[k][0]):
                best[k] = (float(dist), b.iloc[int(j)].to_dict(), tile)
        if n % 50 == 0:
            log(f"  {n}/{len(by_tile)} tiles read ({time.time() - t0:.0f}s)")
    rows = []
    for i, r in known.iterrows():
        row = {"name": r["name"], "lat": r["lat"], "lon": r["lon"], "floors_known": r["floors"], "matched": i in best}
        if i in best:
            dist, b, tile = best[i]
            row.update({"dist_m": round(dist, 1), "tile": tile, **{k: b[k] for k in COLS if k not in ("lat", "lon")}})
        rows.append(row)
    return pd.DataFrame(rows)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("known_csv")
    p.add_argument("--stage3", default="C:/obh/work/stage3_buildings")
    p.add_argument("--search-m", type=float, default=15.0)
    p.add_argument("--limit", type=int)
    p.add_argument("--out", default="calibrate_matches.csv")
    a = p.parse_args()
    known = pd.read_csv(a.known_csv)
    if a.limit:
        known = known.sample(min(a.limit, len(known)), random_state=1)
    t = time.time()
    m = run(known, a.stage3, a.search_m)
    m.to_csv(a.out, index=False)
    s, bands = summarise(m)
    print(f"\n{time.time() - t:.0f}s. Summary: {s}")
    print(bands.to_string(index=False))
    print(f"\nPer-point results in {a.out}")


if __name__ == "__main__":
    main()
