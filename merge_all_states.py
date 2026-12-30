from pathlib import Path
import pandas as pd

ELEV6_DIR = Path(r"C:\obh\work\elevation_6band")
BASE_DIR = Path(r"C:\obh\work\outputs\BHD-6.7_upload_by_portal_name_enriched")
BANDS = ["dsm", "dsm_std", "dsm_percentile_5", "dsm_percentile_50", "dsm_percentile_95", "dtm"]

files = sorted(p for p in BASE_DIR.rglob("*.csv") if "summary" not in p.name.lower())
print(f"Checking {len(files)} building CSVs across all states/UTs...")

merged = skipped = missing_pq = missing_key = 0

for i, csv_path in enumerate(files, 1):
    rel = csv_path.relative_to(BASE_DIR)

    # Fast header check to skip already-merged files
    with csv_path.open("r", encoding="utf-8", errors="replace") as f:
        header = set(f.readline().strip().split(","))
    missing_cols = [c for c in BANDS if c not in header]

    if not missing_cols:
        skipped += 1
        continue

    if not {"bid", "tile_id"}.issubset(header):
        missing_key += 1
        print(f"[{i}/{len(files)}] SKIP {rel} (missing bid/tile_id)")
        continue

    df = pd.read_csv(csv_path, low_memory=False)
    tiles = df["tile_id"].dropna().astype(str).unique()
    parts = [
        pd.read_parquet(ELEV6_DIR / f"{t}.parquet", columns=["bid"] + missing_cols)
        for t in tiles
        if (ELEV6_DIR / f"{t}.parquet").exists()
    ]

    if not parts:
        missing_pq += 1
        print(f"[{i}/{len(files)}] WARN {rel}: no matching parquets in elevation_6band")
        continue

    e6 = pd.concat(parts, ignore_index=True).drop_duplicates("bid")
    df = df.merge(e6, on="bid", how="left")

    tmp = csv_path.with_suffix(".csv.tmp")
    df.to_csv(tmp, index=False)
    tmp.replace(csv_path)
    merged += 1
    print(f"[{i}/{len(files)}] MERGED {rel}: {len(df):,} rows")

print(f"\nDone | Merged: {merged} | Already complete (skipped): {skipped} | Missing parquets: {missing_pq} | Missing bid/tile_id: {missing_key}")
