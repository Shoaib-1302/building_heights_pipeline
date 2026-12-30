from pathlib import Path
import csv
import pandas as pd

YEAR_DIR = Path(r"C:\obh\work\stage3_with_year")
BASE_DIR = Path(r"C:\obh\work\outputs\BHD-6.7_upload_by_portal_name_enriched")

files = sorted(p for p in BASE_DIR.rglob("*.csv") if "summary" not in p.name.lower())
targets = []
for p in files:
    with p.open("r", encoding="utf-8", errors="replace") as f:
        header = set(next(csv.reader(f), []))
    if "first_year_detected" not in header and {"bid", "tile_id"}.issubset(header):
        targets.append(p)

print(f"Found {len(targets)} CSVs missing first_year_detected")

for i, csv_path in enumerate(targets, 1):
    df = pd.read_csv(csv_path, low_memory=False)
    tiles = df["tile_id"].dropna().unique()

    parts = [
        pd.read_parquet(
            YEAR_DIR / f"{t}.parquet",
            columns=["bid", "first_year_detected", "first_year_source"],
        )
        for t in tiles
        if (YEAR_DIR / f"{t}.parquet").exists()
    ]
    if parts:
        yr = pd.concat(parts, ignore_index=True).drop_duplicates("bid")
        df = df.merge(yr, on="bid", how="left")

    tmp = csv_path.with_suffix(".csv.tmp")
    df.to_csv(tmp, index=False)
    tmp.replace(csv_path)
    print(f"[{i}/{len(targets)}] OK {csv_path.relative_to(BASE_DIR)}: {len(df):,} rows")
