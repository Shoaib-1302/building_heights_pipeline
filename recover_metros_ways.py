import time, yaml, requests
import numpy as np
import pandas as pd
import geopandas as gpd
from shapely.geometry import box

TARGET_METROS = {
    "chennai", "surat", "gaya", "nizamabad", "warangal",
    "buxar", "datia", "gumla", "kasganj", "bhongir", "pehowa", "chilakaluripet"
}

MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
]

with open("config_run.yaml", "r", encoding="utf-8") as f:
    cfg = yaml.safe_load(f)

existing = pd.read_csv("known_buildings_122_cities.csv")
boundaries = [
    b for b in cfg["aggregate"]["boundaries"]
    if b["name"].split("_")[0].lower() in TARGET_METROS
]

print(f"Running tiled way-only Overpass query across {len(boundaries)} metro/target cities...")
new_rows = []

for b in sorted(boundaries, key=lambda x: x["name"]):
    city = b["name"].split("_")[0].lower()
    gdf = gpd.read_file(b["path"]).to_crs("EPSG:4326")
    poly = gdf.geometry.union_all().buffer(0.03)
    minx, miny, maxx, maxy = poly.bounds

    xs = np.arange(minx, maxx, 0.10)
    ys = np.arange(miny, maxy, 0.10)
    pts = []

    for x0 in xs:
        for y0 in ys:
            x1, y1 = min(x0 + 0.10, maxx), min(y0 + 0.10, maxy)
            if not poly.intersects(box(x0, y0, x1, y1)):
                continue
            q = (
                f'[out:json][timeout:30];('
                f'way["building"]["building:levels"]({y0:.4f},{x0:.4f},{y1:.4f},{x1:.4f});'
                f'way["building"]["height"]({y0:.4f},{x0:.4f},{y1:.4f},{x1:.4f});'
                f');out center 1000;'
            )
            for url in MIRRORS:
                try:
                    r = requests.post(url, data={"data": q}, timeout=40)
                    if r.status_code == 200:
                        for el in r.json().get("elements", []):
                            lat = el.get("lat") or el.get("center", {}).get("lat")
                            lon = el.get("lon") or el.get("center", {}).get("lon")
                            tags = el.get("tags", {})
                            if lat is None or lon is None:
                                continue
                            floors = None
                            lvl = str(tags.get("building:levels", "")).strip()
                            h_raw = str(tags.get("height", "")).replace("m", "").strip()
                            try:
                                if lvl:
                                    floors = int(round(float(lvl)))
                                elif h_raw:
                                    floors = int(round(float(h_raw) / 3.15))
                            except ValueError:
                                pass
                            if floors and 1 <= floors <= 60:
                                pts.append({
                                    "name": f"{city}:{el['id']}",
                                    "lat": round(lat, 6),
                                    "lon": round(lon, 6),
                                    "floors": floors,
                                })
                        break
                except Exception:
                    pass
                time.sleep(1.0)
            time.sleep(0.8)

    if not pts:
        print(f"  {city}: 0 way-tagged buildings in OSM")
        continue

    df_pts = pd.DataFrame(pts).drop_duplicates(subset=["lat", "lon"])
    pts_gdf = gpd.GeoDataFrame(
        df_pts,
        geometry=gpd.points_from_xy(df_pts["lon"], df_pts["lat"]),
        crs="EPSG:4326",
    )
    clipped = pts_gdf[pts_gdf.within(poly)].sort_values("floors")
    if clipped.empty:
        print(f"  {city}: 0 inside buffered polygon")
        continue

    if len(clipped) > 30:
        step = len(clipped) / 30.0
        clipped = clipped.iloc[[int(i * step) for i in range(30)]]

    new_rows.append(clipped[["name", "lat", "lon", "floors"]])
    print(f"  {city}: RECOVERED {len(clipped)} buildings (floors {clipped['floors'].min()}..{clipped['floors'].max()})")

if new_rows:
    final_df = pd.concat([existing] + new_rows, ignore_index=True).drop_duplicates(subset=["lat", "lon"])
    final_df.to_csv("known_buildings_122_cities.csv", index=False)
    print(f"\nUpdated known_buildings_122_cities.csv -> {len(final_df)} total buildings across {final_df['name'].str.split(':').str[0].nunique()} cities.")
else:
    print("\nNo new buildings added.")
