from pathlib import Path
import pandas as pd
import geopandas as gpd
from shapely import wkt

ELEV6_DIR = Path(r"C:\obh\work\elevation_6band")
TN_DIR = Path(r"C:\obh\work\outputs\BHD-6.7_upload_by_portal_name_enriched\Tamil Nadu")
GEOJSON_DIR = TN_DIR  # Change if you want GeoJSONs written elsewhere

BANDS = ["dsm", "dsm_std", "dsm_percentile_5", "dsm_percentile_50", "dsm_percentile_95", "dtm"]

files = sorted(p for p in TN_DIR.rglob("*.csv") if "summary" not in p.name.lower())
print(f"Processing {len(files)} Tamil Nadu building CSVs")

for i, csv_path in enumerate(files, 1):
    df = pd.read_csv(csv_path, low_memory=False)
    if "bid" not in df.columns or "tile_id" not in df.columns:
        print(f"[{i}/{len(files)}] SKIP {csv_path.name} (missing bid/tile_id)")
        continue

    # 1. Merge the 6 DSM/DTM columns in-place if missing
    missing_cols = [c for c in BANDS if c not in df.columns]
    if missing_cols:
        tiles = df["tile_id"].dropna().astype(str).unique()
        parts = [
            pd.read_parquet(ELEV6_DIR / f"{t}.parquet", columns=["bid"] + missing_cols)
            for t in tiles
            if (ELEV6_DIR / f"{t}.parquet").exists()
        ]
        if parts:
            e6 = pd.concat(parts, ignore_index=True).drop_duplicates("bid")
            df = df.merge(e6, on="bid", how="left")
            tmp = csv_path.with_suffix(".csv.tmp")
            df.to_csv(tmp, index=False)
            tmp.replace(csv_path)
            print(f"[{i}/{len(files)}] MERGED {csv_path.relative_to(TN_DIR)} ({len(df):,} rows)")
        else:
            print(f"[{i}/{len(files)}] WARN {csv_path.name}: no matching parquets in elevation_6band")

    # 2. Export GeoJSON (uses building polygon WKT if present, else Point(lon, lat))
    geojson_path = (GEOJSON_DIR / csv_path.relative_to(TN_DIR)).with_suffix(".geojson")
    if geojson_path.exists():
        print(f"[{i}/{len(files)}] SKIP GeoJSON {geojson_path.name} (already exists)")
        continue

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
        print(f"[{i}/{len(files)}] SKIP GeoJSON {csv_path.name} (no wkt or lon/lat)")
        continue

    gdf.to_file(geojson_path, driver="GeoJSON")
    print(f"[{i}/{len(files)}] GEOJSON OK {geojson_path.relative_to(TN_DIR)} ({len(gdf):,} features)")
