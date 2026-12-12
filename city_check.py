"""Ward summary for any city layer (Mumbai etc.). Run from the code folder:
    python city_check.py mumbai_bmc_wards_227
    python city_check.py mumbai_bmc_wards_24
Optional 2nd arg: outputs folder (default C:/obh/work/outputs)
"""
import sys
from pathlib import Path
import pandas as pd, geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

stem = sys.argv[1] if len(sys.argv) > 1 else "mumbai_bmc_wards_227"
OUT = Path(sys.argv[2] if len(sys.argv) > 2 else "C:/obh/work/outputs")
w = gpd.read_file(OUT / f"{stem}.gpkg")
print(f"{len(w)} wards in {stem}")
ok = w[~w["low_sample"]] if "low_sample" in w else w
print(f"wards with too few buildings (stats suppressed): {len(w) - len(ok)}")
tot = w["n_buildings"].sum()
print(f"buildings in wards: {tot:,}   median per ward: {w['n_buildings'].median():,.0f}")
if "n_with_height" in w:
    print(f"overall share with a height: {w['n_with_height'].sum() / tot:.1%}")
name = next((c for c in ("admin_ward", "ward", "name") if c in w.columns and c != "unit_id"), None)
cols = ["unit_id"] + ([name] if name else []) + ["n_buildings", "pct_with_height", "floors_p90", "floors_p99",
        "pct_highrise_15m", "observed_far"]
cols = [c for c in cols if c in w.columns]
print("\n=== 10 highest wards by floors_p99 (then high-rise share) ===")
print(ok.sort_values(["floors_p99", "pct_highrise_15m"], ascending=False).head(10)[cols].round(1).to_string(index=False))
print("\n=== 10 highest wards by high-rise share (>= 15 m) ===")
print(ok.sort_values("pct_highrise_15m", ascending=False).head(10)[cols].round(1).to_string(index=False))
print("\n=== 10 wards with the LOWEST share of buildings with a height ===")
print(ok.sort_values("pct_with_height").head(10)[cols].round(1).to_string(index=False))
fig, ax = plt.subplots(1, 2, figsize=(14, 9))
for a, col, title, cm in [(ax[0], "floors_p90", "P90 floors per ward", "viridis"),
                          (ax[1], "pct_with_height", "% of buildings with a height", "magma")]:
    w.plot(column=col, ax=a, cmap=cm, legend=True, edgecolor="white", linewidth=0.2,
           missing_kwds={"color": "lightgrey"})
    a.set_title(title); a.set_axis_off()
fig.text(0.5, 0.01, "Observed building height, not permissible. Building data: Google Open Buildings (CC BY 4.0 / ODbL). "
         "Ward boundaries: DataMeet Municipal Spatial Data (CC BY-SA 2.5 IN)", ha="center", fontsize=8)
png = OUT / f"{stem}_map.png"
fig.savefig(png, dpi=150, bbox_inches="tight")
print(f"\nwrote {png}")