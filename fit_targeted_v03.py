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

# Estimate empirical offsets on train split for height_basis and Shimla
basis_bias = (tr["est_h"] - tr["ref_h"]).groupby(tr["height_basis"]).median().to_dict() if "height_basis" in tr.columns else {}
shimla_tr = tr[tr["city"].astype(str).str.lower() == "shimla"]
shimla_offset = float((shimla_tr["est_h"] - shimla_tr["ref_h"]).median()) if len(shimla_tr) > 0 else 0.0

def calibrate_v03_series(d: pd.DataFrame) -> np.ndarray:
    h = d["est_h"].to_numpy(dtype=float).copy()
    if "height_basis" in d.columns:
        # Remove systematic positive bias on osm_height (~ +3.39m)
        m_oh = d["height_basis"].astype(str).str.lower() == "osm_height"
        h[m_oh] = h[m_oh] - float(basis_bias.get("osm_height", 0.0))
    if "city" in d.columns:
        # Remove steep-slope positive bias in Shimla (~ +3.12m)
        m_sh = d["city"].astype(str).str.lower() == "shimla"
        h[m_sh] = h[m_sh] - shimla_offset
    return np.clip(h, 2.0, 400.0)

va_cal = calibrate_v03_series(va)
err = va_cal - va["ref_h"].to_numpy(dtype=float)
tall_mask = va["ref_h"].to_numpy(dtype=float) >= 15.0
tall_rel = np.median(np.abs(va_cal[tall_mask] - va["ref_h"].to_numpy(dtype=float)[tall_mask]) / va["ref_h"].to_numpy(dtype=float)[tall_mask]) * 100

result = {
    "train_basis_medians": {k: round(float(v), 3) for k, v in basis_bias.items()},
    "train_shimla_median_err": round(float(shimla_offset), 3),
    "val_n": int(len(va)),
    "val_mae_m": round(float(np.mean(np.abs(err))), 3),
    "val_rmse_m": round(float(np.sqrt(np.mean(err**2))), 3),
    "val_bias_m": round(float(np.mean(err)), 3),
    "val_within_3m_pct": round(float(np.mean(np.abs(err) <= 3.0) * 100), 2),
    "val_tall_med_rel_err_pct": round(float(tall_rel), 2),
}

(out_dir / "BHD-5.3_targeted_v03.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
print(json.dumps(result, indent=2))
