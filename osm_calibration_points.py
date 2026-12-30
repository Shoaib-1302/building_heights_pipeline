"""All-India OpenStreetMap buildings with floors or height, assigned to your cities.

  python osm_calibration_points.py C:/obh/osm/tagged.geojsonseq --cap 300
Writes known_buildings_all_cities.csv: name, lat, lon, floors (same columns as before) plus
city, levels, height_m, floors_source. Random sample per city (not stratified by floors).
Credit: (c) OpenStreetMap contributors, ODbL.
"""
import argparse
import json
import re
from pathlib import Path

import pandas as pd

FT = 0.3048


def parse_levels(tag):
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*", str(tag)) if tag is not None else None
    v = float(m.group(1).replace(",", ".")) if m else None
    return v if v and v > 0 else None


def parse_height(tag):
    if tag is None:
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(m|meters?|metres?|ft|feet|')?", str(tag).strip().lower().replace(",", "."))
    if not m:
        return None
    v = float(m.group(1)) * (FT if m.group(2) in ("ft", "feet", "'") else 1)
    return v if v > 0 else None


def to_floors(levels, height_m, metres_per_floor=3.15):
    """Floors from the levels tag if present, else from the height tag. Returns (floors, source)."""
    if levels is not None:
        f = int(round(levels))
        src = "levels"
    elif height_m is not None:
        f = int(round(height_m / metres_per_floor))
        src = "height"
    else:
        return None, None
    return (f, src) if 1 <= f <= 60 else (None, None)


def cap_per_city(df, cap, seed=1):
    """Random sample of at most `cap` rows per city."""
    parts = [g.sample(min(len(g), cap), random_state=seed) for _, g in df.groupby("city")]
    return pd.concat(parts, ignore_index=True) if parts else df.iloc[0:0]


def read_tagged(path):
    from shapely.geometry import shape
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip().lstrip("\x1e")
            if not line:
                continue
            feat = json.loads(line)
            props = feat.get("properties") or {}
            if "building" not in props or props.get("building") == "no":
                continue
            levels = parse_levels(props.get("building:levels"))
            height = parse_height(props.get("height") or props.get("building:height"))
            floors, src = to_floors(levels, height)
            if floors is None or not feat.get("geometry"):
                continue
            pt = shape(feat["geometry"]).representative_point()
            rows.append({"osm_id": feat.get("id", ""), "lat": round(pt.y, 6), "lon": round(pt.x, 6),
                         "levels": levels, "height_m": height, "floors": floors, "floors_source": src})
    return pd.DataFrame(rows)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("geojsonseq")
    p.add_argument("--cities-file", default="cities.yaml")
    p.add_argument("--boundaries", default="C:/obh/boundaries")
    p.add_argument("--cap", type=int, default=300)
    p.add_argument("--out", default="known_buildings_all_cities.csv")
    a = p.parse_args()
    import geopandas as gpd
    import yaml

    pts = pd.read_csv(a.geojsonseq) if str(a.geojsonseq).lower().endswith(".csv") else read_tagged(a.geojsonseq)
    print(f"{len(pts):,} tagged buildings in India")
    registry = yaml.safe_load(open(a.cities_file, encoding="utf-8"))
    registry = registry.get("cities", registry)
    polys = []
    for city, v in registry.items():
        for wl in v.get("ward_layers", []):
            f = Path(a.boundaries) / wl["boundary_file"]
            if f.exists():
                g = gpd.read_file(f)
                g = g.to_crs(4326) if g.crs else g.set_crs(4326)
                polys.append({"city": city, "geometry": g.geometry.make_valid().union_all()})
    cities = gpd.GeoDataFrame(polys, crs=4326)
    gp = gpd.GeoDataFrame(pts, geometry=gpd.points_from_xy(pts["lon"], pts["lat"]), crs=4326)
    joined = gpd.sjoin(gp, cities, predicate="within", how="inner").drop_duplicates("osm_id")
    df = pd.DataFrame(joined.drop(columns=["geometry", "index_right"]))
    counts = df["city"].value_counts()
    out = cap_per_city(df, a.cap)
    out["name"] = out["city"].str.split("_").str[0] + ":" + out["osm_id"].astype(str)
    out = out[["name", "lat", "lon", "floors", "city", "levels", "height_m", "floors_source"]]
    out.to_csv(a.out, index=False)
    print(f"{out['city'].nunique()} of {len(registry)} cities have data; {len(out):,} rows -> {a.out}")
    missing = [c for c in registry if c not in counts.index]
    print("No tagged buildings in:", " ".join(missing))
    print("Fewer than 10:", " ".join(f"{c}({n})" for c, n in counts.items() if n < 10))


if __name__ == "__main__":
    main()
