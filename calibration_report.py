"""Turn calibrate_matches.csv into error tables by city, calibration basis and group.

  python calibration_report.py
Needs calibrate_matches.csv (from fast_calibrate.py), known_buildings_all_cities.csv (for the city of
each point) and calibration_status.csv. Writes calibration_report_city.csv and calibration_report_group.csv.
"""
import argparse

import numpy as np
import pandas as pd

BANDS = [(1, 2, "1-2"), (3, 5, "3-5"), (6, 10, "6-10"), (11, 20, "11-20"), (21, 99, "21+")]


def band(f):
    for lo, hi, name in BANDS:
        if lo <= f <= hi:
            return name
    return "21+" if f > 99 else "other"


def stats(g):
    e = g["floors_est"] - g["floors_known"]
    return pd.Series({"n": len(g), "mean_error": round(e.mean(), 2), "mean_abs_error": round(e.abs().mean(), 2),
                      "within_1": round((e.abs() <= 1).mean(), 3)})


def line_fit(g):
    """known = slope * estimate + intercept, with the number of points."""
    if len(g) < 30 or g["floors_est"].nunique() < 3:
        return pd.Series({"slope": np.nan, "intercept": np.nan})
    s, i = np.polyfit(g["floors_est"], g["floors_known"], 1)
    return pd.Series({"slope": round(float(s), 2), "intercept": round(float(i), 2)})


def prepare(matches, known, status, max_dist=15.0):
    m = matches[matches["matched"] & matches["floors_est"].notna() & (matches["dist_m"] <= max_dist)].copy()
    m = m.merge(known[["name", "city"]], on="name", how="left").merge(
        status[["city", "basis", "group"]], on="city", how="left")
    m["est_band"] = m["floors_est"].round().astype(int).map(band)
    m["known_band"] = m["floors_known"].map(band)
    return m


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--matches", default="calibrate_matches.csv")
    p.add_argument("--known", default="known_buildings_all_cities.csv")
    p.add_argument("--status", default="calibration_status.csv")
    p.add_argument("--max-dist", type=float, default=15.0)
    a = p.parse_args()
    m = prepare(pd.read_csv(a.matches), pd.read_csv(a.known), pd.read_csv(a.status), a.max_dist)
    print(f"{len(m):,} matched points with a height (within {a.max_dist:g} m)")
    print("\nOverall:", stats(m).to_dict())
    city = m.groupby("city").apply(stats, include_groups=False).sort_values("n", ascending=False)
    big = city[city["n"] >= 30]
    print(f"Mean of city means ({len(big)} cities with 30+ points): bias {big['mean_error'].mean():.2f}, "
          f"abs error {big['mean_abs_error'].mean():.2f}")

    print("\nBy the ESTIMATED floors (what the layer says -> what the tags say):")
    eb = m.groupby("est_band").agg(n=("floors_known", "size"), mean_estimate=("floors_est", "mean"),
                                   mean_known=("floors_known", "mean")).round(2)
    print(eb.reindex([b[2] for b in BANDS]).dropna(how="all").to_string())

    print("\nBy the KNOWN floors (note: this view exaggerates the pattern, see message):")
    print(m.groupby("known_band").apply(stats, include_groups=False).reindex([b[2] for b in BANDS]).dropna(how="all").to_string())

    print("\nBy calibration basis:")
    print(m.groupby("basis").apply(stats, include_groups=False).to_string())
    grp = m.groupby("group").apply(stats, include_groups=False).join(m.groupby("group").apply(line_fit, include_groups=False))
    print("\nBy group (slope/intercept: known = slope x estimate + intercept):")
    print(grp.to_string())
    city.join(m.groupby("city").apply(line_fit, include_groups=False)).to_csv("calibration_report_city.csv")
    grp.to_csv("calibration_report_group.csv")
    print("\nWrote calibration_report_city.csv and calibration_report_group.csv")


if __name__ == "__main__":
    main()
