import glob, os, time, requests
import pandas as pd
import geopandas as gpd

OUT_CSV = "known_buildings_122_cities.csv"
ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

# Locate boundary vector files across common folders
search_globs = [
    "boundaries/**/*.geojson",
    "boundaries/**/*.gpkg",
    "boundaries/**/*.shp",
    "C:/obh/**/*.geojson",
    "C:/obh/**/*.gpkg",
    "C:/obh/**/*.shp",
]
files = []
for pat in search_globs:
    files.extend(glob.glob(pat, recursive=True))
files = sorted(set(files))

existing_df = pd.read_csv(OUT_CSV) if os.path.exists(OUT_CSV) else pd.DataFrame(columns=["name", "lat", "lon", "floors"])
done_cities = set(existing_df["name"].astype(str).str.split(":").str[0].str.lower()) if not existing_df.empty else set()

print(f"Found {len(files)} boundary files | Already have {len(done_cities)} cities in {OUT_CSV}")

for fpath in files:
    base = os.path.splitext(os.path.basename(fpath))[0].lower()
    city = base.split("_")[0]
    if city in done_cities:
        continue

    try:
        gdf = gpd.read_file(fpath)
        if gdf.empty:
            continue
        gdf = gdf.to_crs("EPSG:4326") if gdf.crs else gdf.set_crs("EPSG:4326")
        poly = gdf.geometry.union_all()
        if poly is None or poly.is_empty:
            continue
        minx, miny, maxx, maxy = poly.bounds

        # Bound very large polygons around representative point
        if (maxx - minx) > 0.30 or (maxy - miny) > 0.30:
            rep = poly.representative_point()
            minx, maxx = rep.x - 0.15, rep.x + 0.15
            miny, maxy = rep.y - 0.15, rep.y + 0.15

        ql = (
            f'[out:json][timeout:30];('
            f'way["building"]["building:levels"]({miny:.4f},{minx:.4f},{maxy:.4f},{maxx:.4f});'
            f'way["building"]["height"]({miny:.4f},{minx:.4f},{maxy:.4f},{maxx:.4f});'
            f');out center 1000;'
        )

        elements = []
        for ep in ENDPOINTS:
            try:
                resp = requests.post(ep, data={"data": ql}, timeout=40)
                if resp.status_code == 200:
                    elements = resp.json().get("elements", [])
                    if elements:
                        break
            except Exception:
                pass
            time.sleep(1.5)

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

        if not pts:
            print(f"  {city:<22} -> 0 tagged buildings")
            time.sleep(1.0)
            continue

        df_pts = pd.DataFrame(pts).drop_duplicates(subset=["lat", "lon"])
        pts_gdf = gpd.GeoDataFrame(
            df_pts,
            geometry=gpd.points_from_xy(df_pts["lon"], df_pts["lat"]),
            crs="EPSG:4326",
        )
        inside = pts_gdf[pts_gdf.within(poly)].sort_values("floors")
        if inside.empty:
            print(f"  {city:<22} -> 0 inside polygon")
            continue

        if len(inside) > 30:
            step = len(inside) / 30.0
            inside = inside.iloc[[int(i * step) for i in range(30)]]

        city_rows = inside[["name", "lat", "lon", "floors"]]
        existing_df = pd.concat([existing_df, city_rows], ignore_index=True).drop_duplicates(subset=["lat", "lon"])
        existing_df.to_csv(OUT_CSV, index=False)
        done_cities.add(city)
        print(f"  {city:<22} -> +{len(city_rows)} buildings (total: {len(existing_df)})")
        time.sleep(1.2)

    except Exception as exc:
        print(f"  {city:<22} -> error: {exc}")
