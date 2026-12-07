"""Step 12.5 without QGIS: ward ranking, choropleth PNG, tallest-25 sanity check.
Run from the code folder:  python pilot_check.py            (uses C:/obh/work/outputs)
                           python pilot_check.py <outputs-folder>
"""
import sys, re
from pathlib import Path
import pandas as pd
import geopandas as gpd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT = Path(sys.argv[1] if len(sys.argv) > 1 else "C:/obh/work/outputs")
EXPECT_TALL = ["HITEC", "GACHIBOWLI", "KONDAPUR", "MADHAPUR", "NANAKRAMGUDA"]

w = gpd.read_file(OUT / "hyderabad_ghmc_wards.gpkg")
print(f"{len(w)} rows in ward file")
# keep the 150 numbered GHMC wards, drop Cantonment / GPs / OU / Bandlaguda
w = w[w["unit_id"].astype(str).str.match(r"^\d+-")].copy()
print(f"{len(w)} numbered wards kept (should be 150)")
w.drop(columns="geometry").to_csv(OUT / "hyderabad_ghmc_wards_150.csv", index=False)
print("wrote hyderabad_ghmc_wards_150.csv  <- send this one to Shreyas")

cols = ["unit_id", "ZONE", "n_buildings", "pct_with_height", "floors_p90",
        "pct_highrise_15m", "observed_far", "low_sample"]
cols = [c for c in cols if c in w.columns]
ok = w[~w["low_sample"]] if "low_sample" in w else w
print(f"\nwards with too few buildings (stats suppressed): {len(w) - len(ok)}")

print("\n=== 15 TALLEST wards by floors_p90 ===")
top = ok.sort_values(["floors_p90", "pct_highrise_15m"], ascending=False).head(15)
print(top[cols].to_string(index=False))
print("\n=== 10 LOWEST wards by floors_p90 ===")
print(ok.sort_values("floors_p90").head(10)[cols].to_string(index=False))

print("\n=== expected tall areas: where do they rank? ===")
ok = ok.assign(rank_p90=ok["floors_p90"].rank(ascending=False, method="min"))
for name in EXPECT_TALL:
    m = ok[ok["unit_id"].str.upper().str.contains(name)]
    if m.empty:
        print(f"{name:13s} no ward name contains this; look it up by hand")
    else:
        for _, r in m.iterrows():
            print(f"{name:13s} {r['unit_id']:32s} floors_p90={r['floors_p90']}  rank {int(r['rank_p90'])} of {len(ok)}")

# choropleth
fig, ax = plt.subplots(1, 2, figsize=(16, 8))
for a, col, title in [(ax[0], "floors_p90", "P90 floors per ward"),
                      (ax[1], "pct_with_height", "% of buildings with a height")]:
    w.plot(column=col, ax=a, cmap="viridis" if col != "pct_with_height" else "magma",
           legend=True, edgecolor="white", linewidth=0.2,
           missing_kwds={"color": "lightgrey"})
    a.set_title(title); a.set_axis_off()
fig.text(0.5, 0.01, "Observed building height, not permissible. "
         "Building data: Google Open Buildings (CC BY 4.0 / ODbL)", ha="center", fontsize=9)
png = OUT / "ward_map_floors_p90.png"
fig.savefig(png, dpi=150, bbox_inches="tight")
print(f"\nwrote {png}  <- screenshot/send this instead of the QGIS map")

# tallest 25 buildings sanity check
bp = OUT / "buildings_hyderabad_ghmc_wards.parquet"
if bp.exists():
    b = pd.read_parquet(bp, columns=["bid", "lat", "lon", "area_m2", "height_m", "floors_est"])
    t = b.dropna(subset=["height_m"]).nlargest(25, "height_m").copy()
    t["small_fragment?"] = (t["area_m2"] < 100)
    t["maps"] = [f"https://www.google.com/maps/@{la:.6f},{lo:.6f},19z/data=!3m1!1e3" for la, lo in zip(t.lat, t.lon)]
    print("\n=== 25 tallest buildings ===")
    print(t[["bid", "lat", "lon", "height_m", "area_m2", "small_fragment?"]].to_string(index=False))
    print(f"\n{int(t['small_fragment?'].sum())} of 25 have a footprint under 100 m2 (suspicious for 90 m+ towers)")
    t.to_csv(OUT / "tallest25_check.csv", index=False)
    try:
        import folium
        m = folium.Map(location=[t.lat.mean(), t.lon.mean()], zoom_start=12, tiles=None)
        folium.TileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                         attr="Esri World Imagery", name="Satellite").add_to(m)
        for _, r in t.iterrows():
            folium.CircleMarker([r.lat, r.lon], radius=6, color="red", fill=True,
                                popup=f"{r.height_m} m, {r.area_m2:.0f} m2").add_to(m)
        m.save(OUT / "tallest25_map.html")
        print(f"wrote {OUT / 'tallest25_map.html'}  (open it in your browser: satellite view with the 25 markers)")
    except ImportError:
        print("optional: pip install folium   then re-run, for a satellite map of the 25 buildings")
else:
    print("no per-building file found; run: python -m obh -c config.yaml aggregate --export-buildings")