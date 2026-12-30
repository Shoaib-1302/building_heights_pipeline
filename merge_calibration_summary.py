"""Merge city status, city metrics, and group pool metrics into a single 122-city summary CSV."""
import pandas as pd


def main():
    status = pd.read_csv("calibration_status.csv")
    city_rep = pd.read_csv("calibration_report_city.csv")
    group_rep = pd.read_csv("calibration_report_group.csv")

    if "points" in status.columns and "levels_points" not in status.columns:
        status = status.rename(columns={"points": "levels_points"})
    if "city" not in city_rep.columns:
        city_rep = city_rep.rename(columns={city_rep.columns[0]: "city"})
    if "group" not in group_rep.columns:
        group_rep = group_rep.rename(columns={group_rep.columns[0]: "group"})

    city_metric_cols = [
        c for c in city_rep.columns
        if c not in status.columns or c == "city"
    ]
    df = status.merge(city_rep[city_metric_cols], on="city", how="left")

    group_rename = {
        c: f"pool_{c}" if not c.startswith("pool_") else c
        for c in group_rep.columns
        if c != "group"
    }
    group_prefixed = group_rep.rename(columns=group_rename)
    df = df.merge(group_prefixed, on="group", how="left")

    if "n" in df.columns and "matched_with_height" not in df.columns:
        df = df.rename(columns={"n": "matched_with_height"})
    if "matched_with_height" in df.columns:
        df["matched_with_height"] = df["matched_with_height"].fillna(0).astype(int)

    def make_note(row):
        notes = []
        basis = str(row.get("basis", ""))
        grp = str(row.get("group", ""))
        pts = int(row.get("levels_points", 0))

        if row["city"] == "warangal":
            notes.append("OSM points extracted using +5 km urban buffer around tight central polygon")
        if row["city"] == "port_blair":
            notes.append("Ingested without mainland country_boundary clip (Andaman Islands)")

        if basis == "city":
            notes.append("Direct city-level validation (>=30 strict levels-only OSM points)")
        elif basis == "city-low":
            notes.append("Low-sample city validation (10-29 strict levels-only OSM points)")
        elif basis.startswith("pooled:"):
            if pts == 0:
                notes.append(f"0 OSM levels points inside boundary; evaluated via {grp} regional pool")
            else:
                notes.append(f"Sparse OSM data ({pts} levels points); evaluated via {grp} regional pool")
            if grp in ("northeast", "hill_towns"):
                notes.append("Indicative only: regional pool has ~300 matched points concentrated in 1-2 anchor cities")

        return "; ".join(notes)

    df["calibration_note"] = df.apply(make_note, axis=1)

    preferred_order = [
        "city",
        "group",
        "basis",
        "levels_points",
        "matched_with_height",
        "mean_error",
        "mean_abs_error",
        "within_1",
        "slope",
        "intercept",
        "pool_points",
        "pool_n",
        "pool_mean_error",
        "pool_mean_abs_error",
        "pool_within_1",
        "pool_slope",
        "pool_intercept",
        "pool_top_city_share",
        "calibration_note",
    ]
    ordered_cols = [c for c in preferred_order if c in df.columns] + [
        c for c in df.columns if c not in preferred_order
    ]
    df = df[ordered_cols]

    out_path = "final_122_cities_calibration.csv"
    df.to_csv(out_path, index=False)
    print(f"Wrote {out_path}: {len(df)} cities, {len(df.columns)} columns")


if __name__ == "__main__":
    main()
