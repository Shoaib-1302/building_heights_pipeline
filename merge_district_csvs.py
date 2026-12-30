from pathlib import Path
import pandas as pd

ELEV_DIR = Path(r"C:\obh\work\elevation")
YEAR_DIR = Path(r"C:\obh\work\stage3_with_year")
CSV_DIR = Path(r"C:\obh\work\outputs\BHD-6.7_upload_by_portal_name")
OUT_DIR = Path(r"C:\obh\work\outputs\BHD-6.7_upload_by_portal_name_enriched")
OUT_DIR.mkdir(parents=True, exist_ok=True)

csv_files = sorted(CSV_DIR.rglob("*.csv"))
print(f"Found {len(csv_files)} CSV files under {CSV_DIR}")

for i, csv_path in enumerate(csv_files, 1):
    rel = csv_path.relative_to(CSV_DIR)
    out_path = OUT_DIR / rel
    out_path.parent.mkdir(parents=True, exist_ok=True)

    df = pd.read_csv(csv_path, low_memory=False)
    if "tile_id" not in df.columns or "bid" not in df.columns:
        print(f"[{i}/{len(csv_files)}] SKIP {rel} (missing bid/tile_id)")
        continue

    tiles = df["tile_id"].dropna().unique()

    elev_parts = [
        pd.read_parquet(
            ELEV_DIR / f"{t}.parquet",
            columns=["bid", "ground_elevation_m", "surface_elevation_m", "elevation_source"],
        )
        for t in tiles
        if (ELEV_DIR / f"{t}.parquet").exists()
    ]
    year_parts = [
        pd.read_parquet(
            YEAR_DIR / f"{t}.parquet",
            columns=["bid", "first_year_detected", "first_year_source"],
        )
        for t in tiles
        if (YEAR_DIR / f"{t}.parquet").exists()
    ]

    if elev_parts:
        elev = pd.concat(elev_parts, ignore_index=True).drop_duplicates("bid")
        df = df.merge(elev, on="bid", how="left")
    if year_parts:
        yr = pd.concat(year_parts, ignore_index=True).drop_duplicates("bid")
        df = df.merge(yr, on="bid", how="left")

    df.to_csv(out_path, index=False)
    print(f"[{i}/{len(csv_files)}] OK {rel}: {len(df):,} rows")
