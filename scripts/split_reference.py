import re
from pathlib import Path
import pandas as pd
from sklearn.model_selection import train_test_split

SEED = 42  # Fixed seed â€” record this in your task update and commit message
DATA_DIR = Path("data")
OUT_DIR = Path("outputs/reference")
OUT_DIR.mkdir(parents=True, exist_ok=True)

files = sorted(DATA_DIR.glob("BHD-3.2*.csv"))
if len(files) != 4:
    raise FileNotFoundError(f"Expected 4 BHD-3.2*.csv files in {DATA_DIR}, found {[f.name for f in files]}")

def normalize_file(path: Path) -> pd.DataFrame:
    raw = pd.read_csv(path)
    m = re.search(r"BHD-3\.2\.\d+_([A-Za-z]+)", path.name)
    city = m.group(1).title() if m else path.stem
    prefix = city[:3].upper()

    # Format A: Mumbai / Jaipur (building_id, osm_id, lon, lat, height_m, storeys, height_class, height_basis, source)
    if "height_m" in raw.columns:
        out = pd.DataFrame({
            "city": city,
            "building_id": raw["building_id"].astype(str),
            "osm_way_id": raw["osm_id"].astype(str).str.replace(r"^way/", "", regex=True),
            "lon": pd.to_numeric(raw["lon"], errors="coerce"),
            "lat": pd.to_numeric(raw["lat"], errors="coerce"),
            "height_m": pd.to_numeric(raw["height_m"], errors="coerce"),
            "storeys": pd.to_numeric(raw["storeys"], errors="coerce"),
            "raw_height_class": raw["height_class"].astype(str),
            "height_basis": raw["height_basis"].astype(str),
            "source": raw["source"].astype(str),
            "source_file": path.name,
        })
    # Format B: Shimla / Madurai (ID, OSM Way ID, Latitude, Longitude, Floors (est.), Height (m), Height Class (per 30))
    else:
        out = pd.DataFrame({
            "city": city,
            "building_id": [f"{prefix}_REF_{int(i):04d}" for i in raw["ID"]],
            "osm_way_id": raw["OSM Way ID"].astype(str).str.strip(),
            "lon": pd.to_numeric(raw["Longitude"], errors="coerce"),
            "lat": pd.to_numeric(raw["Latitude"], errors="coerce"),
            "height_m": pd.to_numeric(raw["Height (m)"], errors="coerce"),
            "storeys": pd.to_numeric(raw["Floors (est.)"], errors="coerce"),
            "raw_height_class": raw["Height Class (per 30)"].astype(str),
            "height_basis": "manual_measurement",
            "source": "osm_manual",
            "source_file": path.name,
        })
    return out

df = pd.concat([normalize_file(f) for f in files], ignore_index=True)

# 1. Generate 10% random audit sample per city (30 buildings/city = 120 total) for Shreyas
sample_10pct = df.groupby("city", group_keys=False).sample(frac=0.10, random_state=SEED)
sample_10pct.to_csv(OUT_DIR / "reference_10pct_audit_sample.csv", index=False)
print(f"10% audit sample saved ({len(sample_10pct)} rows) -> {OUT_DIR / 'reference_10pct_audit_sample.csv'}")

# 2. Quality-check and clean bad rows (log every change)
n_start = len(df)
missing_mask = df["height_m"].isna() | df["lat"].isna() | df["lon"].isna()
n_missing = int(missing_mask.sum())
df = df[~missing_mask].copy()

range_mask = (df["height_m"] <= 0) | (df["height_m"] > 300)
n_range = int(range_mask.sum())
df = df[~range_mask].copy()

n_dups = int(df.duplicated(subset=["city", "osm_way_id"]).sum())
df = df.drop_duplicates(subset=["city", "osm_way_id"]).copy()

print(f"QA Summary: {n_start} -> {len(df)} rows (dropped missing={n_missing}, out_of_range={n_range}, dup_osm_way_id={n_dups})")

# 3. Unified height class across all 4 cities for balanced stratification
df["height_class"] = pd.cut(
    df["height_m"],
    bins=[0, 6, 15, 30, 1000],
    labels=["<=6m (1-2F)", "6-15m (3-5F)", "15-30m (6-10F)", ">30m (>10F)"],
).astype(str)

strat = df["city"] + "_" + df["height_class"]
if strat.value_counts().min() < 2:
    print("Warning: stratum with <2 rows detected; falling back to city stratification.")
    strat = df["city"]

# 4. Stratified 70% calibration / 30% hold-out split
cal_df, holdout_df = train_test_split(
    df,
    test_size=0.30,
    random_state=SEED,
    stratify=strat,
)

cal_df.to_csv(OUT_DIR / "reference_v1_calibration.csv", index=False)
holdout_df.to_csv(OUT_DIR / "reference_v1_holdout.csv", index=False)

print(f"Saved calibration ({len(cal_df)} rows) -> {OUT_DIR / 'reference_v1_calibration.csv'}")
print(f"Saved hold-out    ({len(holdout_df)} rows) -> {OUT_DIR / 'reference_v1_holdout.csv'}")
print("\nStratification breakdown (City x Height Class):")
print(pd.crosstab([df["city"], df["height_class"]], pd.Series(df.index.isin(cal_df.index), index=df.index).map({True: "cal_70", False: "holdout_30"})))
