from pathlib import Path
import pandas as pd

ELEV_DIR = Path(r"C:\obh\work\elevation")
BASE_DIR = Path(r"C:\obh\work\outputs\BHD-6.7_upload_by_portal_name_enriched")
STATES = ["Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal"]

files = []
for st in STATES:
    p = BASE_DIR / st
    if p.exists():
        files.extend(sorted(p.rglob("*.csv")))

print(f"Checking {len(files)} CSVs across {len(STATES)} states")

for i, csv_path in enumerate(files, 1):
    df = pd.read_csv(csv_path, low_memory=False)
    if "tile_id" not in df.columns or "bid" not in df.columns:
        continue
    if "ground_elevation_m" in df.columns:
        print(f"[{i}/{len(files)}] SKIP {csv_path.name} (already has elevation)")
        continue

    tiles = df["tile_id"].dropna().unique()
    parts = [
        pd.read_parquet(
            ELEV_DIR / f"{t}.parquet",
            columns=["bid", "ground_elevation_m", "surface_elevation_m", "elevation_source"],
        )
        for t in tiles
        if (ELEV_DIR / f"{t}.parquet").exists()
    ]
    if parts:
        elev = pd.concat(parts, ignore_index=True).drop_duplicates("bid")
        df = df.merge(elev, on="bid", how="left")

    tmp = csv_path.with_suffix(".csv.tmp")
    df.to_csv(tmp, index=False)
    tmp.replace(csv_path)
    print(f"[{i}/{len(files)}] OK {csv_path.relative_to(BASE_DIR)}: {len(df):,} rows")
