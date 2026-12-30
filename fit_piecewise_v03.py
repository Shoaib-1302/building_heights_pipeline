import json
from pathlib import Path
import numpy as np
import pandas as pd

p = Path(r"C:\obh\work\outputs\bhd_5_2\baseline_v0.2\calibration\joined_evaluation_rows.csv")
out_dir = Path(r"C:\obh\work\outputs\bhd_5_3")
out_dir.mkdir(parents=True, exist_ok=True)

df = pd.read_csv(p)
ref = pd.to_numeric(df["ref_height_m"], errors="coerce")
est = pd.to_numeric(df["est_height_m"], errors="coerce")

clean = df[ref.between(2.0, 400.0) & est.notna()].copy()
clean["ref_h"] = ref[clean.index]
clean["est_h"] = est[clean.index]

rng = np.random.default_rng(42)
is_train = rng.random(len(clean)) < 0.80
tr = clean[is_train].copy()
va = clean[~is_train].copy()

# Fit linear mapping h_cal = a * est + b per est_h regime on train split
regimes = {
    "low_lt_10": tr["est_h"] < 10.0,
    "mid_10_25": (tr["est_h"] >= 10.0) & (tr["est_h"] < 25.0),
    "tall_ge_25": tr["est_h"] >= 25.0,
}

params = {}
for name, mask in regimes.items():
    sub = tr[mask]
    if len(sub) >= 5 and sub["est_h"].nunique() > 1:
        a, b = np.polyfit(sub["est_h"], sub["ref_h"], 1)
    else:
        a, b = 1.0, float((sub["ref_h"] - sub["est_h"]).mean()) if len(sub) else 0.0
    params[name] = {"a": round(float(a), 5), "b": round(float(b), 5), "n_train": int(len(sub))}

def predict_piecewise(s_est: pd.Series) -> np.ndarray:
    out = np.empty(len(s_est), dtype=float)
    m_low = s_est < 10.0
    m_mid = (s_est >= 10.0) & (s_est < 25.0)
    m_tall = s_est >= 25.0
    out[m_low] = params["low_lt_10"]["a"] * s_est[m_low] + params["low_lt_10"]["b"]
    out[m_mid] = params["mid_10_25"]["a"] * s_est[m_mid] + params["mid_10_25"]["b"]
    out[m_tall] = params["tall_ge_25"]["a"] * s_est[m_tall] + params["tall_ge_25"]["b"]
    return np.clip(out, 2.0, 400.0)

va_pred = predict_piecewise(va["est_h"])
err = va_pred - va["ref_h"]
tall_mask = va["ref_h"] >= 15.0
tall_rel = ((va_pred[tall_mask] - va.loc[tall_mask, "ref_h"]).abs() / va.loc[tall_mask, "ref_h"]).median() * 100

metrics_val = {
    "val_n": int(len(va)),
    "val_mae_m": round(float(err.abs().mean()), 3),
    "val_rmse_m": round(float(np.sqrt((err**2).mean())), 3),
    "val_bias_m": round(float(err.mean()), 3),
    "val_within_3m_pct": round(float((err.abs() <= 3.0).mean() * 100), 2),
    "val_tall_med_rel_err_pct": round(float(tall_rel), 2),
}

(out_dir / "BHD-5.3_piecewise_fit.json").write_text(json.dumps({"regimes": params, "holdout": metrics_val}, indent=2), encoding="utf-8")
print("Piecewise parameters:", json.dumps(params, indent=2))
print("Hold-out metrics    :", json.dumps(metrics_val, indent=2))
