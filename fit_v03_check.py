import json
from pathlib import Path
import numpy as np
import pandas as pd

in_path = Path(r"C:\obh\work\outputs\bhd_5_2\baseline_v0.2\calibration\joined_evaluation_rows.csv")
out_dir = Path(r"C:\obh\work\outputs\bhd_5_3")
out_dir.mkdir(parents=True, exist_ok=True)

df = pd.read_csv(in_path)
raw_n = len(df)
df["ref_height_m"] = pd.to_numeric(df["ref_height_m"], errors="coerce")
df["est_height_m"] = pd.to_numeric(df["est_height_m"], errors="coerce")

# Inspect dropped vs kept rows
clean = df[df["ref_height_m"].between(2.0, 400.0) & df["est_height_m"].notna()].copy()
print(f"Kept {len(clean)} / {raw_n} rows (dropped {raw_n - len(clean)})")

# Baseline (un-rescaled est_height_m on the same 2,610 rows)
err0 = clean["est_height_m"] - clean["ref_height_m"]
tall0 = clean[clean["ref_height_m"] >= 15.0]
print("Clean v0.2 baseline:", {
    "mae_m": round(float(err0.abs().mean()), 3),
    "rmse_m": round(float(np.sqrt((err0**2).mean())), 3),
    "bias_m": round(float(err0.mean()), 3),
    "within_3m_pct": round(float((err0.abs() <= 3.0).mean() * 100), 2),
    "tall_med_rel_err_pct": round(float(((tall0["est_height_m"] - tall0["ref_height_m"]).abs() / tall0["ref_height_m"]).median() * 100), 2),
})

# Fit linear/piecewise calibration (h_cal = a * est + b) on 80% train split, evaluate on 20% hold-out
rng = np.random.default_rng(42)
mask_train = rng.random(len(clean)) < 0.80
train = clean[mask_train].copy()
val = clean[~mask_train].copy()

a, b = np.polyfit(train["est_height_m"], train["ref_height_m"], 1)
val_pred = np.clip(a * val["est_height_m"] + b, 2.0, 400.0)
err_v = val_pred - val["ref_height_m"]
tall_v = val[val["ref_height_m"] >= 15.0]
tall_v_pred = np.clip(a * tall_v["est_height_m"] + b, 2.0, 400.0)

fitted = {
    "slope_a": round(float(a), 5),
    "intercept_b": round(float(b), 5),
    "val_n": int(len(val)),
    "val_mae_m": round(float(err_v.abs().mean()), 3),
    "val_rmse_m": round(float(np.sqrt((err_v**2).mean())), 3),
    "val_bias_m": round(float(err_v.mean()), 3),
    "val_within_3m_pct": round(float((err_v.abs() <= 3.0).mean() * 100), 2),
    "val_tall_med_rel_err_pct": round(float(((tall_v_pred - tall_v["ref_height_m"]).abs() / tall_v["ref_height_m"]).median() * 100), 2),
}
(out_dir / "BHD-5.3_fitted_linear_check.json").write_text(json.dumps(fitted, indent=2), encoding="utf-8")
print("\nFitted 80/20 linear check on hold-out:")
print(json.dumps(fitted, indent=2))
