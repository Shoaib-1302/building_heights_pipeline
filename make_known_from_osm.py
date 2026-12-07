"""Build a calibration CSV from OpenStreetMap building:levels tags (no Street View needed).
Run from the code folder:   python make_known_from_osm.py
Needs internet (queries the public Overpass API). Writes C:/obh/known_buildings_hyderabad_osm.csv
Optional args: <outputs folder> <destination csv> <saved overpass json>
"""
import sys, json, re, time, urllib.request, urllib.parse
from pathlib import Path
import numpy as np, pandas as pd, geopandas as gpd

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "C:/obh/work/outputs")
DEST = Path(sys.argv[2] if len(sys.argv) > 2 else "C:/obh/known_buildings_hyderabad_osm.csv")
SAVED = Path(sys.argv[3]) if len(sys.argv) > 3 else None
BBOX = (17.29, 78.24, 17.56, 78.62)               # south, west, north, east
ENDPOINTS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]

def fetch():
    if SAVED and SAVED.exists():
        return json.loads(SAVED.read_text(encoding="utf-8"))
    q = f'[out:json][timeout:180];way["building"]["building:levels"]({BBOX[0]},{BBOX[1]},{BBOX[2]},{BBOX[3]});out center tags;'
    for url in ENDPOINTS:
        try:
            req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": q}).encode(),
                                         headers={"User-Agent": "obh-calibration/1.0"})
            with urllib.request.urlopen(req, timeout=240) as r:
                data = json.loads(r.read().decode("utf-8"))
            Path("C:/obh/osm_levels_raw.json").write_text(json.dumps(data), encoding="utf-8") if not SAVED else None
            return data
        except Exception as e:
            print("endpoint failed:", url, e); time.sleep(5)
    raise SystemExit("Could not reach Overpass. Check your internet and try again later.")

els = fetch().get("elements", [])
rows = []
for e in els:
    t = e.get("tags", {}); c = e.get("center")
    lv = t.get("building:levels", "")
    if not c or not re.fullmatch(r"\d{1,2}(\.0)?", lv.strip()):
        continue                                    # skip ranges like "3;4", text, decimals
    n = int(float(lv))
    if 1 <= n <= 60:
        rows.append(dict(osm_id=e["id"], lat=c["lat"], lon=c["lon"], floors=n, name_osm=t.get("name", "")))
o = pd.DataFrame(rows)
print(f"{len(els)} OSM buildings returned, {len(o)} with a clean building:levels value")

# keep only OSM buildings that sit on a pipeline footprint (same 15 m rule as `calibrate`)
b = pd.read_parquet(OUT / "buildings_hyderabad_ghmc_wards.parquet", columns=["bid", "lat", "lon", "area_m2"])
g_b = gpd.GeoDataFrame(b, geometry=gpd.points_from_xy(b.lon, b.lat), crs=4326).to_crs(32644)
g_o = gpd.GeoDataFrame(o, geometry=gpd.points_from_xy(o.lon, o.lat), crs=4326).to_crs(32644)
j = gpd.sjoin_nearest(g_o, g_b[["bid", "area_m2", "geometry"]], max_distance=15, distance_col="dist_m", how="inner")
j = j.sort_values("dist_m").drop_duplicates("osm_id").drop_duplicates("bid")   # one OSM building per footprint
print(f"{len(j)} match a pipeline footprint within 15 m")
j = pd.DataFrame(j.drop(columns="geometry"))

# stratified sample by floors; keep picks 60 m apart
rng = np.random.default_rng(42)
bands = [("low 1-3", 1, 3, 12), ("mid 4-9", 4, 9, 12), ("high 10+", 10, 60, 12)]
picked, xy = [], np.empty((0, 2))
for label, lo, hi, n in bands:
    pool = j[j.floors.between(lo, hi)].sample(frac=1.0, random_state=int(rng.integers(1e9)))
    got = 0
    for _, r in pool.iterrows():
        p = np.array([[r.lat * 111320, r.lon * 111320 * np.cos(np.radians(r.lat))]])
        if len(xy) and np.min(np.hypot(*(xy - p).T)) < 60:
            continue
        xy = np.vstack([xy, p]); picked.append((label, r)); got += 1
        if got >= n: break
    print(f"{label}: {got} picked (of {len(pool)} available)")

out = pd.DataFrame([dict(name=f"osm_{int(r.osm_id)}", lat=round(r.lat, 6), lon=round(r.lon, 6),
                         floors=int(r.floors), source="osm_building_levels",
                         notes=f"{lab}; footprint {r.area_m2:.0f} m2; osm way {int(r.osm_id)}"
                               + (f"; {r.name_osm}" if r.name_osm else "")) for lab, r in picked])
out.to_csv(DEST, index=False)
print(f"\nwrote {DEST}  ({len(out)} rows)")
print("BEFORE you use it: open 6-8 rows in Google Maps (satellite/Street View) and check the floor count is believable.")