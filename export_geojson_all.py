from pathlib import Path
import pandas as pd
import geopandas as gpd
from shapely import wkt

BASE_DIR = Path(r"C:\obh\work\outputs\BHD-6.7_upload_by_portal_name_enriched")
GEOJSON_DIR = BASE_DIR  # Change to another drive/folder (e.g. Path(r"D:\geojson_all")) if C: is tight

files = sorted(p for p in BASE_DIR.rglob("*.csv") if "summary" not in p.name.lower())
print(f"Checking {len(files)} building CSVs for GeoJSON export...")

created = skipped = failed = 0

for i, csv_path in enumerate(files, 1):
    rel = csv_path.relative_to(BASE_DIR)
    geojson_path = (GEOJSON_DIR / rel).with_suffix(".geojson")

    if geojson_path.exists():
        skipped += 1
        continue

    try:
        df = pd.read_csv(csv_path, low_memory=False)
        geojson_path.parent.mkdir(parents=True, exist_ok=True)

        if "wkt" in df.columns and df["wkt"].notna().any():
            geom = df["wkt"].apply(lambda s: wkt.loads(s) if isinstance(s, str) else None)
            gdf = gpd.GeoDataFrame(df.drop(columns=["wkt"]), geometry=geom, crs="EPSG:4326")
        elif {"lon", "lat"}.issubset(df.columns):
            gdf = gpd.GeoDataFrame(
                df,
                geometry=gpd.points_from_xy(df["lon"], df["lat"]),
                crs="EPSG:4326",
            )
        else:
            print(f"[{i}/{len(files)}] SKIP {rel} (no wkt or lon/lat)")
            skipped += 1
            continue

        tmp = geojson_path.with_suffix(".geojson.tmp")
        gdf.to_file(tmp, driver="GeoJSON")
        tmp.replace(geojson_path)
        created += 1
        print(f"[{i}/{len(files)}] OK {rel} -> {geojson_path.name} ({len(gdf):,} features)")
    except Exception as ex:
        failed += 1
        print(f"[{i}/{len(files)}] FAIL {rel}: {ex}")

print(f"\nDone | Created: {created} | Skipped (already existed/no geom): {skipped} | Failed: {failed}")
