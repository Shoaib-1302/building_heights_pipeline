"""First year each building shows up in Open Buildings 2.5D Temporal (test on a sample).
  python year_test.py --tile T0062_0107 --project turnkey-cove-477804-h1
"""
import argparse
import ee
import pandas as pd


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--tile", required=True)
    p.add_argument("--project", required=True)
    p.add_argument("--n", type=int, default=2000)
    p.add_argument("--dataset", default="GOOGLE/Research/open-buildings-temporal/v1")
    p.add_argument("--presence-band", default="building_presence")
    p.add_argument("--threshold", type=float, default=0.5)
    p.add_argument("--polygon", action="store_true")
    a = p.parse_args()
    ee.Initialize(project=a.project)
    d = pd.read_parquet(f"C:/obh/work/stage3_buildings/{a.tile}.parquet", columns=["bid", "lat", "lon", "plus_code", "height_m", "wkt"])
    d = d.sample(min(a.n, len(d)), random_state=1).reset_index(drop=True)
    if a.polygon:
        from shapely import wkt as _w
        from shapely.geometry import mapping as _m
        fc = ee.FeatureCollection([ee.Feature(ee.Geometry(_m(_w.loads(r.wkt))), {"i": int(i)}) for i, r in d.iterrows()])
    else:
        fc = ee.FeatureCollection([ee.Feature(ee.Geometry.Point([float(r.lon), float(r.lat)]), {"i": int(i)}) for i, r in d.iterrows()])
    col = ee.ImageCollection(a.dataset).select(a.presence_band)
    years = list(range(2016, 2024))
    img = ee.Image.cat([col.filterDate(f"{y}-01-01", f"{y + 1}-01-01").mosaic().rename(f"y{y}") for y in years])
    out = img.reduceRegions(collection=fc, reducer=(ee.Reducer.max() if a.polygon else ee.Reducer.first()), scale=4).getInfo()
    r = pd.DataFrame([f["properties"] for f in out["features"]]).set_index("i").sort_index()
    ycols = [f"y{y}" for y in years]
    for c in ycols:
        if c not in r:
            r[c] = float("nan")
    pres = r[ycols].astype(float).fillna(0) >= a.threshold
    first = pres.idxmax(axis=1).where(pres.any(axis=1)).str[1:]
    d["first_year_detected"] = pd.to_numeric(first.reindex(d.index), errors="coerce")
    print(f"{len(d)} buildings sampled; {d['first_year_detected'].notna().mean():.1%} have a first year at threshold {a.threshold}")
    print(d["first_year_detected"].value_counts(dropna=False).sort_index().to_string())
    print("\nshare with a first year, by whether the height layer saw the building:")
    print(d.groupby(d["height_m"].notna())["first_year_detected"].apply(lambda s: s.notna().mean()).round(3).to_string())


if __name__ == "__main__":
    main()
