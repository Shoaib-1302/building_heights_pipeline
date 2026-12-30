import glob, os, time, requests
import pandas as pd
import geopandas as gpd

OUT_CSV = "known_buildings_122_cities.csv"
ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

files = sorted(set(
    glob.glob("boundaries/**/*.geojson", recursive=True)
    + glob.glob("boundaries/**/*.gpkg", recursive=True)
    + glob.glob("boundaries/**/*.shp", recursive=True)
    + glob.glob("C:/obh/**/*.geojson", recursive=True)
    + glob.glob("C:/obh/**/*.gpkg", recursive=True)
    + glob.glob("C:/obh/**/*.shp", recursive=True)
))

df_existing = pd.read_csv(OUT_CSV) if os.path.exists(OUT_CSV) else pd.DataFrame(columns=["name", "lat", "lon", "floors"])
done_cities = set(df_existing["name"].astype(str).str.split(":").str[0].str.lower()) if not df_existing.empty else set()
seen_files = set()

for fpath in files:
    base = os.path.splitext(os.path.basename(fpath))[0].lower()
    city = base.split("_")[0]
    if city in done_cities or city in seen_files:
        continue

    try:
        gdf = gpd.read_file(fpath)
        if gdf.empty:
            continue
        gdf = gdf.to_crs("EPSG:4326") if gdf.crs else gdf.set_crs("EPSG:4326")
        poly = gdf.geometry.union_all()
        if poly is None or poly.is_empty:
            continue

        # Use a focused ~12km x 12km (+/- 0.06 deg) box around representative point so Overpass doesn't time out
        pt = poly.representative_point()
        minx, maxx = pt.x - 0.06, pt.x + 0.06
        miny, maxy = pt.y - 0.06, pt.y + 0.06

        ql = (
            f'[out:json][timeout:20];('
            f'way["building"]["building:levels"]({miny:.4f},{minx:.4f},{maxy:.4f},{maxx:.4f});'
            f'way["building"]["height"]({miny:.4f},{minx:.4f},{maxy:.4f},{maxx:.4f});'
            f');out center 500;'
        )

        elements = []
        for ep in ENDPOINTS:
            try:
                r = requests.post(ep, data={"data": ql}, timeout=25)
                if r.status_code == 200:
                    elements = r.json().get("elements", [])
                    if elements:
                        break
            except Exception:
                pass
            time.sleep(0.8)

        pts = []
        for el in elements:
            c = el.get("center") or {}
            lat = el.get("lat") if el.get("lat") is not None else c.get("lat")
            lon = el.get("lon") if el.get("lon") is not None else c.get("lon")
            tags = el.get("tags") or {}
            if lat is None or lon is None:
                continue

            floors = None
            lvl = str(tags.get("building:levels", "")).strip()
            h_val = str(tags.get("height", "")).replace("m", "").strip()
            try:
                if lvl:
                    floors = int(round(float(lvl)))
                elif h_val:
                    floors = int(round(float(h_val) / 3.15))
            except ValueError:
                floors = None

            if floors is not None and 1 <= floors <= 60:
                pts.append({
                    "name": f"{city}:{el['id']}",
                    "lat": round(float(lat), 6),
                    "lon": round(float(lon), 6),
                    "floors": floors,
                })

        # Only record and save cities that actually have tagged buildings
        if not pts:
            continue

        df_pts = pd.DataFrame(pts).drop_duplicates(subset=["lat", "lon"]).sort_values("floors")
        if len(df_pts) > 30:
            step = len(df_pts) / 30.0
            df_pts = df_pts.iloc[[int(i * step) for i in range(30)]]

        df_existing = pd.concat([df_existing, df_pts[["name", "lat", "lon", "floors"]]], ignore_index=True).drop_duplicates(subset=["lat", "lon"])
        df_existing.to_csv(OUT_CSV, index=False)
        done_cities.add(city)
        seen_files.add(city)
        print(f"+ {city:<22} {len(df_pts):2d} buildings (total cities: {len(done_cities)}, rows: {len(df_existing)})")
        time.sleep(0.8)

    except Exception:
        continue

print(f"\nDone. Total cities with OSM height data: {len(done_cities)} | Total rows: {len(df_existing)}")
