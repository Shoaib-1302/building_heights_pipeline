"""50/50 city-split cross-validation comparing raw estimates vs. regional linear calibration."""
import numpy as np
import pandas as pd


def pick_col(df, candidates, label):
    for c in candidates:
        if c in df.columns:
            return c
    raise KeyError(f"Could not find {label} column. Available columns: {list(df.columns)}")


def load_data():
    matches = pd.read_csv("calibrate_matches.csv")
    status = pd.read_csv("calibration_status.csv")[["city", "group"]]
    known_ref = pd.read_csv("known_buildings_all_cities.csv")

    est_col = pick_col(matches, ("floors_est", "est_floors", "estimated_floors", "pred_floors"), "estimated floors")
    known_col = pick_col(matches, ("floors_known", "known_floors", "floors", "osm_floors"), "known floors")

    if "matched" in matches.columns:
        matches = matches[matches["matched"].astype(bool)].copy()
    if "dist_m" in matches.columns:
        matches = matches[matches["dist_m"] <= 15.0].copy()

    if "city" not in matches.columns and "name" in matches.columns and "name" in known_ref.columns and "city" in known_ref.columns:
        matches = matches.merge(known_ref[["name", "city"]].drop_duplicates("name"), on="name", how="left")
    if "city" not in matches.columns and "name" in matches.columns:
        matches["city"] = matches["name"].astype(str).str.rsplit("_", n=1).str[0]

    df = matches.dropna(subset=[est_col, known_col, "city"]).copy()
    df = df.merge(status, on="city", how="inner")
    df = df.rename(columns={est_col: "est", known_col: "known"})
    return df


def fit_ols(est: np.ndarray, known: np.ndarray):
    if len(est) < 5 or np.std(est) < 1e-6:
        return 1.0, 0.0
    slope, intercept = np.polyfit(est, known, 1)
    return float(slope), float(intercept)


def metrics(est: np.ndarray, known: np.ndarray):
    err = est - known
    return {
        "n": len(known),
        "bias": float(np.mean(err)),
        "mae": float(np.mean(np.abs(err))),
        "within_1": float(np.mean(np.abs(err) <= 1.0)),
    }


def main(n_splits: int = 20):
    df = load_data()
    print(f"Loaded {len(df)} matched rows across {df['city'].nunique()} cities in {df['group'].nunique()} groups.\n")

    raw_runs, cal_runs, cal_round_runs = [], [], []
    band_raw, band_cal = [], []

    bins = [0, 2, 5, 10, 20, 999]
    labels = ["1-2", "3-5", "6-10", "11-20", "21+"]
    df["known_band"] = pd.cut(df["known"], bins=bins, labels=labels)

    for seed in range(n_splits):
        rng = np.random.default_rng(seed)
        train_cities = set()

        for grp, gdf in df.groupby("group"):
            cities = np.array(sorted(gdf["city"].unique()))
            perm = rng.permutation(cities)
            n_train = max(1, len(perm) // 2)
            train_cities.update(perm[:n_train])

        train = df[df["city"].isin(train_cities)]
        test = df[~df["city"].isin(train_cities)].copy()

        global_slope, global_int = fit_ols(train["est"].to_numpy(), train["known"].to_numpy())
        group_params = {}
        for grp, gdf in train.groupby("group"):
            group_params[grp] = fit_ols(gdf["est"].to_numpy(), gdf["known"].to_numpy())

        slopes = test["group"].map(lambda g: group_params.get(g, (global_slope, global_int))[0]).to_numpy()
        ints = test["group"].map(lambda g: group_params.get(g, (global_slope, global_int))[1]).to_numpy()

        est_raw = test["est"].to_numpy()
        est_cal = np.clip(slopes * est_raw + ints, 1.0, None)
        est_cal_round = np.rint(est_cal)
        known = test["known"].to_numpy()

        raw_runs.append(metrics(est_raw, known))
        cal_runs.append(metrics(est_cal, known))
        cal_round_runs.append(metrics(est_cal_round, known))

        test["est_cal"] = est_cal
        for b in labels:
            sub = test[test["known_band"] == b]
            if len(sub) > 0:
                r = metrics(sub["est"].to_numpy(), sub["known"].to_numpy())
                c = metrics(sub["est_cal"].to_numpy(), sub["known"].to_numpy())
                r["band"] = b
                c["band"] = b
                band_raw.append(r)
                band_cal.append(c)

    summary = pd.DataFrame({
        "Method": ["Raw (Uncalibrated)", "Regional OLS (Continuous)", "Regional OLS (Rounded Int)"],
        "HeldOut_N": [np.mean([r["n"] for r in raw_runs])] * 3,
        "Mean_Bias": [
            np.mean([r["bias"] for r in raw_runs]),
            np.mean([r["bias"] for r in cal_runs]),
            np.mean([r["bias"] for r in cal_round_runs]),
        ],
        "HeldOut_MAE": [
            np.mean([r["mae"] for r in raw_runs]),
            np.mean([r["mae"] for r in cal_runs]),
            np.mean([r["mae"] for r in cal_round_runs]),
        ],
        "Within_1_Floor": [
            np.mean([r["within_1"] for r in raw_runs]),
            np.mean([r["within_1"] for r in cal_runs]),
            np.mean([r["within_1"] for r in cal_round_runs]),
        ],
    })
    print(f"=== Held-Out Test Performance (Mean over {n_splits} Stratified 50/50 City Splits) ===")
    print(summary.to_string(index=False, float_format=lambda x: f"{x:.3f}"))

    b_raw = pd.DataFrame(band_raw).groupby("band", observed=False)[["n", "bias", "mae", "within_1"]].mean()
    b_cal = pd.DataFrame(band_cal).groupby("band", observed=False)[["bias", "mae", "within_1"]].mean()
    comp = b_raw.join(b_cal, lsuffix="_raw", rsuffix="_cal")
    print("\n=== Held-Out Breakdown by Known Floor Band ===")
    print(comp.to_string(float_format=lambda x: f"{x:.3f}"))


if __name__ == "__main__":
    main()
