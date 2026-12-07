"""Pick candidate buildings for the Hyderabad calibration. YOU fill in the real floor counts.
Run from the code folder:  python make_known_buildings_candidates.py
Writes C:/obh/known_buildings_candidates.csv  (floors column left EMPTY on purpose).
"""
import sys
import numpy as np, pandas as pd
from pathlib import Path

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "C:/obh/work/outputs")
DEST = Path(sys.argv[2] if len(sys.argv) > 2 else "C:/obh/known_buildings_candidates.csv")
rng = np.random.default_rng(42)          # fixed seed: same picks every run

cols = ["bid", "lat", "lon", "area_m2", "height_m"]
b = pd.read_parquet(OUT / "buildings_hyderabad_ghmc_wards.parquet")
ward = next((c for c in b.columns if c.endswith("_id")), None)
b = b[cols + ([ward] if ward else [])].copy()

# (label, how many candidates, filter). Houses/blocks use footprint area ONLY, so buildings
# the model gave no height are included; towers need a detected height (they are rare).
# (label, how many candidates, filter, min spacing in metres, max per ward)
strata = [
    ("house", 22, (b.area_m2.between(30, 120)), 100, 3),
    ("block", 22, (b.area_m2.between(250, 1500)), 100, 3),
    ("tower", 18, (b.height_m >= 40) & (b.area_m2 >= 150), 50, 4),
]

picked = []
used_xy = np.empty((0, 2))
for label, n, mask, spacing, ward_cap in strata:
    pool = b[mask].sample(frac=1.0, random_state=int(rng.integers(1e9)))
    got, per_ward = 0, {}
    for _, r in pool.iterrows():
        xy = np.array([[r.lat * 111320, r.lon * 111320 * np.cos(np.radians(r.lat))]])
        if len(used_xy) and np.min(np.hypot(*(used_xy - xy).T)) < spacing:   # keep picks apart (towers cluster, so closer)
            continue
        w = r[ward] if ward else 0
        if per_ward.get(w, 0) >= ward_cap:                                # spread across wards
            continue
        per_ward[w] = per_ward.get(w, 0) + 1
        used_xy = np.vstack([used_xy, xy])
        got += 1
        picked.append((label, got, r))
        if got >= n:
            break

rows = []
for label, i, r in picked:
    sv = f"https://www.google.com/maps/@?api=1&map_action=pano&viewpoint={r.lat:.6f},{r.lon:.6f}"
    sat = f"https://www.google.com/maps/@{r.lat:.6f},{r.lon:.6f},20z/data=!3m1!1e3"
    rows.append(dict(name=f"{label}_{i:02d}", lat=round(r.lat, 6), lon=round(r.lon, 6),
                     floors="", source="",
                     notes=f"footprint {r.area_m2:.0f} m2 | streetview {sv} | satellite {sat}"))
out = pd.DataFrame(rows)
out.to_csv(DEST, index=False)
print(out.groupby(out.name.str.split("_").str[0]).size().to_string())
print(f"\nwrote {DEST}  ({len(out)} candidates)")
print("Now open it in Excel: fill floors (ground floor = 1) and source for each building you can verify,")
print("DELETE every row you cannot verify, keep >= 30 rows, save as C:/obh/known_buildings_hyderabad.csv")