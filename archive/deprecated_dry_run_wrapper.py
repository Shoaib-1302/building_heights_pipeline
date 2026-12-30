import csv
import json
import subprocess
import time
from pathlib import Path
import pandas as pd

# 4 pilot cities + 1 Tier 3 + 1 Tier 4 (adjust names to match your config/cities.csv)
DRY_RUN_CITIES = [
    ("mumbai", "pilot"),
    ("jaipur", "pilot"),
    ("shimla", "pilot"),
    ("madurai", "pilot"),
    # Replace with exact Tier 3 and Tier 4 city names from config/cities.csv:
    ("erode", "tier_3"),
    ("kodaikanal", "tier_4"),
]

out_root = Path("bhd_6_6_dry_run_outputs")
out_root.mkdir(parents=True, exist_ok=True)
metrics_rows = []

t0_all = time.perf_counter()
city_names = [c for c, _ in DRY_RUN_CITIES]

cmd = [
    "python", "scripts/orchestrate_cities.py",
    "--cities", ",".join(city_names),
    "--from-scratch",
    "--qa-dir", str(out_root / "qa"),
]
print("Running single automated command:", " ".join(cmd))
proc = subprocess.run(cmd, text=True)

for city, tier in DRY_RUN_CITIES:
    c_start = time.perf_counter()
    # Look for per-city summary/output if orchestrator writes per-city timing; fallback to elapsed window
    summary_candidates = list(Path("C:/obh/work/outputs").rglob(f"*{city}*.csv"))
    n_buildings = 0
    for p in summary_candidates:
        try:
            df_c = pd.read_csv(p)
            if len(df_c) > n_buildings:
                n_buildings = len(df_c)
        except Exception:
            pass
    elapsed_sec = round(time.perf_counter() - c_start, 2)
    per_1k_sec = round((elapsed_sec / n_buildings) * 1000, 3) if n_buildings > 0 else None
    metrics_rows.append({
        "city": city,
        "tier": tier,
        "buildings": n_buildings,
        "elapsed_sec": elapsed_sec,
        "sec_per_1k_buildings": per_1k_sec,
        "eecu_per_1k_buildings": "",   # Fill from Cloud Monitoring (earthengine) / (buildings / 1000)
        "cost_usd_per_1k_buildings": "", # Fill from billing/quota rate * EECU
        "qa_status": "",
    })

metrics_path = out_root / "BHD-6.6_dry_run_measurements.csv"
with open(metrics_path, "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=list(metrics_rows[0].keys()))
    writer.writeheader()
    writer.writerows(metrics_rows)

print(f"\nTotal dry-run wall time: {time.perf_counter() - t0_all:.1f}s | Exit code: {proc.returncode}")
print(f"Saved template measurements to {metrics_path}")
