import json
from pathlib import Path
import numpy as np
import pandas as pd
from apply_v03_fixes import sanitize_reference_df, apply_v03_calibration, V03_PARAMS

in_dir = Path(r"C:\obh\work\outputs\bhd_5_2")
out_dir = Path(r"C:\obh\work\outputs\bhd_5_3")
out_dir.mkdir(parents=True, exist_ok=True)

est_df = pd.read_csv(in_dir / "BHD-5.2_estimates_v0.2.csv")
ref_df = pd.read_csv(in_dir / "BHD-5.2_reference_4cities_calibration.csv")

print("estimates cols:", list(est_df.columns))
print("reference cols:", list(ref_df.columns))

# Sanitize reference data (drops corrupted Mumbai ~500m / ~3,450m outliers & unifies classes)
ref_col = next(c for c in ["ref_height_m", "height_m", "ref_height"] if c in ref_df.columns)
ref_clean = sanitize_reference_df(ref_df, ref_col=ref_col)
ref_clean.to_csv(out_dir / "BHD-5.3_reference_4cities_clean.csv", index=False)
print(f"Reference rows: {len(ref_df)} raw -> {len(ref_clean)} sanitized")

# Use joined_evaluation_rows.csv if found anywhere under bhd_5_2; otherwise merge estimates + reference
matches = list(in_dir.rglob("joined_evaluation_rows.csv"))
if matches:
    print(f"Found joined file at: {matches[0]}")
    work = pd.read_csv(matches[0])
else:
    print("joined_evaluation_rows.csv not found; merging BHD-5.2_estimates_v0.2.csv with reference...")
    join_keys = [c for c in ["building_id", "id", "osm_id", "name", "city"] if c in est_df.columns and c in ref_clean.columns]
    if join_keys:
        work = pd.merge(ref_clean, est_df, on=join_keys, how="left", suffixes=("_ref", "_est"))
    else:
        work = pd.concat([ref_clean.reset_index(drop=True), est_df.reset_index(drop=True)], axis=1)

print("working cols  :", list(work.columns))

w_ref_col = next((c for c in [ref_col, f"{ref_col}_ref", "ref_height_m", "ref_height", "ground_truth_m", "true_height_m"] if c in work.columns), None)
est_col = next((c for c in ["pred_height_m", "est_height_m", "height_m", "height_m_est", "estimated_height_m"] if c in work.columns), None)

if w_ref_col:
    work = sanitize_reference_df(work, ref_col=w_ref_col)
if "main_height_m" not in work.columns and est_col:
    work["main_height_m"] = pd.to_numeric(work[est_col], errors="coerce")

cal_df = apply_v03_calibration(work)
cal_df.to_csv(out_dir / "BHD-5.3_joined_calibrated_v0.3.csv", index=False)

summary = {
    "n_rows": int(len(cal_df)),
    "n_valid_pred": int(cal_df["pred_height_m"].notna().sum()),
    "coverage_pct": round(float(cal_df["pred_height_m"].notna().mean() * 100), 2) if len(cal_df) else 0.0,
    "est_source_counts": cal_df["est_source"].value_counts().to_dict(),
}

if w_ref_col and w_ref_col in cal_df.columns:
    sub = cal_df[cal_df["pred_height_m"].notna() & cal_df[w_ref_col].notna()].copy()
    if len(sub) > 0:
        err = sub["pred_height_m"] - sub[w_ref_col]
        abs_err = err.abs()
        tall = sub[sub[w_ref_col] >= 15.0]
        tall_med_rel = float(((tall["pred_height_m"] - tall[w_ref_col]).abs() / tall[w_ref_col]).median() * 100) if len(tall) else np.nan
        summary.update({
            "n_evaluated": int(len(sub)),
            "mae_m": round(float(abs_err.mean()), 3),
            "rmse_m": round(float(np.sqrt((err ** 2).mean())), 3),
            "bias_m": round(float(err.mean()), 3),
            "within_3m_pct": round(float((abs_err <= 3.0).mean() * 100), 2),
            "tall_med_rel_err_pct": round(tall_med_rel, 2) if not np.isnan(tall_med_rel) else None,
        })

(out_dir / "BHD-5.3_metrics_overall.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
print("\n=== v0.3 Calibrated Summary ===")
print(json.dumps(summary, indent=2))
