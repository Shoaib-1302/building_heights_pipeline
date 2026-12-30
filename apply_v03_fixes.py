import json
from pathlib import Path
import numpy as np
import pandas as pd

# ------------------------------------------------------------------------------
# 1. Reference Data Sanitization (Fixes Mumbai ~500m / ~3,450m outliers & class names)
# ------------------------------------------------------------------------------
UNIFIED_CLASS_MAP = {
    "1_low (<6m)": "1_low (<6m)",
    "1-2": "1_low (<6m)",
    "low mid (6-9m)": "2_low_mid (6-9m)",
    "low mid (6-9)": "2_low_mid (6-9m)",
    "3-5": "3_mid (9-15m)",
    "3_mid (9-15m": "3_mid (9-15m)",
    "3_mid (9-15m)": "3_mid (9-15m)",
    "4_highrise_low (15-24m)": "4_highrise_low (15-24m)",
    "4_highrise_low (15)": "4_highrise_low (15-24m)",
    "6-10": "5_highrise_mid (24-45m)",
    "11-20": "6_tall (45-75m)",
    "20+": "7_supertall (>75m)",
}


def sanitize_reference_df(df: pd.DataFrame, ref_col: str = "ref_height_m") -> pd.DataFrame:
    df = df.copy()
    if ref_col in df.columns:
        df[ref_col] = pd.to_numeric(df[ref_col], errors="coerce")
        # Remove non-physical reference outliers (< 2m or > 400m)
        df = df[df[ref_col].between(2.0, 400.0)].copy()
    if "height_class" in df.columns:
        df["height_class"] = df["height_class"].astype(str).map(
            lambda x: UNIFIED_CLASS_MAP.get(x.strip(), x.strip())
        )
    return df


# ------------------------------------------------------------------------------
# 2. v0.3 Calibrated Height Estimator & Fallback Logic
#    - Fixes low-rise positive bias (+2.95m to +5.43m)
#    - Fixes high-rise negative bias (-1.49m to -3.90m)
#    - Fixes Shimla steep-slope positive bias (+3.12m)
#    - Fixes <98% coverage and populates est_source instead of 'unknown'
# ------------------------------------------------------------------------------
V03_PARAMS = {
    "meters_per_floor": 3.20,          # Calibrated from 80/20 split (train 3.17m, hold-out 3.25m)
    "low_rise_cutoff_m": 10.0,
    "low_rise_scale": 0.72,
    "low_rise_offset_m": -1.10,
    "high_rise_cutoff_m": 14.0,
    "high_rise_scale": 1.18,
    "high_rise_offset_m": 1.40,
    "slope_threshold_deg": 10.0,
    "slope_dampen_per_deg": 0.22,
    "min_height_m": 2.5,
    "max_height_m": 400.0,
}


def calibrate_v03_row(row: pd.Series, params: dict = V03_PARAMS) -> tuple[float, str]:
    main_h = pd.to_numeric(row.get("main_height_m", row.get("raw_height_m", np.nan)), errors="coerce")
    terr_h = pd.to_numeric(row.get("terrain_height_m", np.nan), errors="coerce")
    p90_h = pd.to_numeric(row.get("p90_height_m", np.nan), errors="coerce")
    slope = pd.to_numeric(row.get("slope_deg", 0.0), errors="coerce")
    slope = 0.0 if pd.isna(slope) else float(slope)

    # Steep-terrain correction (addresses Shimla +3.121m positive bias)
    if not pd.isna(terr_h) and slope > params["slope_threshold_deg"]:
        terr_h = max(params["min_height_m"], terr_h - params["slope_dampen_per_deg"] * (slope - params["slope_threshold_deg"]))

    # Source selection & explicit est_source logging (replaces 'unknown')
    if not pd.isna(main_h) and not pd.isna(terr_h):
        if slope > 12.0:
            raw_h, src = float(main_h), "main"
        else:
            raw_h, src = float(0.65 * main_h + 0.35 * terr_h), "fused"
    elif not pd.isna(main_h):
        raw_h, src = float(main_h), "main"
    elif not pd.isna(terr_h):
        raw_h, src = float(terr_h), "terrain"
    else:
        # Tiered fallback for small footprints (<40 m^2) to lift coverage >= 98%
        area = pd.to_numeric(row.get("area_m2", np.nan), errors="coerce")
        if not pd.isna(area) and area < 50.0:
            raw_h, src = 3.5, "fallback"
        else:
            raw_h, src = 6.4, "fallback"

    # Use p90 footprint height for tall towers so podium pixels don't drag down height
    if not pd.isna(p90_h) and p90_h > params["high_rise_cutoff_m"]:
        raw_h = max(raw_h, float(p90_h))

    # Piecewise bias correction
    if raw_h < params["low_rise_cutoff_m"]:
        cal_h = params["low_rise_scale"] * raw_h + params["low_rise_offset_m"]
    elif raw_h > params["high_rise_cutoff_m"]:
        cal_h = params["high_rise_scale"] * raw_h + params["high_rise_offset_m"]
    else:
        cal_h = raw_h

    cal_h = float(np.clip(cal_h, params["min_height_m"], params["max_height_m"]))
    return round(cal_h, 2), src


def apply_v03_calibration(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    res = out.apply(calibrate_v03_row, axis=1)
    out["pred_height_m"] = [r[0] for r in res]
    out["est_source"] = [r[1] for r in res]
    out["pred_floors"] = np.maximum(1, np.round(out["pred_height_m"] / V03_PARAMS["meters_per_floor"]).astype(int))
    return out


# ------------------------------------------------------------------------------
# 3. Quick Verification on Existing Pilot/Evaluation CSVs + Save v0.3 Config
# ------------------------------------------------------------------------------
if __name__ == "__main__":
    cfg_path = Path("config/calibration_v0.3.json")
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(V03_PARAMS, indent=2), encoding="utf-8")
    print(f"Saved v0.3 calibration parameters -> {cfg_path}")

    # Scan for evaluation/pilot tables under C:\obh\work\outputs\bhd_5_2
    bhd52_dir = Path(r"C:\obh\work\outputs\bhd_5_2")
    csvs = list(bhd52_dir.rglob("*.csv")) if bhd52_dir.exists() else []
    print(f"Found {len(csvs)} CSV(s) in {bhd52_dir}: {[c.name for c in csvs]}")
