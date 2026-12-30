import argparse
import sys
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages

# Accuracy targets from BHD-1.1 / BHD-5.1 specification
TARGETS = {
    "mae_max": 3.0,
    "bias_min": -1.0,
    "bias_max": 1.0,
    "within_3m_min": 75.0,
    "tall_med_rel_err_max": 25.0,
    "coverage_min": 98.0,
}

def compute_metrics(df: pd.DataFrame, total_ref_count: int | None = None) -> dict:
    n_total = total_ref_count if total_ref_count is not None else len(df)
    valid = df.dropna(subset=["est_height_m", "ref_height_m"]).copy()
    n_valid = len(valid)
    coverage = (n_valid / n_total * 100.0) if n_total > 0 else np.nan

    if n_valid == 0:
        return {
            "n_ref": n_total, "n_valid": 0, "coverage_pct": 0.0,
            "mae_m": np.nan, "rmse_m": np.nan, "bias_m": np.nan, "r2": np.nan,
            "within_3m_pct": np.nan, "n_tall_30m": 0, "tall_med_rel_err_pct": np.nan,
            "pass_targets": False,
        }

    err = valid["est_height_m"] - valid["ref_height_m"]
    abs_err = err.abs()
    mae = float(abs_err.mean())
    rmse = float(np.sqrt((err ** 2).mean()))
    bias = float(err.mean())
    within_3m = float((abs_err <= 3.0).mean() * 100.0)

    ss_res = float((err ** 2).sum())
    ss_tot = float(((valid["ref_height_m"] - valid["ref_height_m"].mean()) ** 2).sum())
    r2 = float(1.0 - ss_res / ss_tot) if ss_tot > 0 else np.nan

    tall = valid[valid["ref_height_m"] >= 30.0]
    if len(tall) > 0:
        rel_err = ((tall["est_height_m"] - tall["ref_height_m"]).abs() / tall["ref_height_m"]) * 100.0
        tall_med_rel = float(rel_err.median())
    else:
        tall_med_rel = np.nan

    passed = (
        mae <= TARGETS["mae_max"]
        and TARGETS["bias_min"] <= bias <= TARGETS["bias_max"]
        and within_3m >= TARGETS["within_3m_min"]
        and (np.isnan(tall_med_rel) or tall_med_rel <= TARGETS["tall_med_rel_err_max"])
        and coverage >= TARGETS["coverage_min"]
    )

    return {
        "n_ref": int(n_total),
        "n_valid": int(n_valid),
        "coverage_pct": round(coverage, 2),
        "mae_m": round(mae, 3),
        "rmse_m": round(rmse, 3),
        "bias_m": round(bias, 3),
        "r2": round(r2, 4) if not np.isnan(r2) else np.nan,
        "within_3m_pct": round(within_3m, 2),
        "n_tall_30m": int(len(tall)),
        "tall_med_rel_err_pct": round(tall_med_rel, 2) if not np.isnan(tall_med_rel) else np.nan,
        "pass_targets": bool(passed),
    }

def grouped_metrics(df: pd.DataFrame, group_col: str) -> pd.DataFrame:
    rows = []
    for val, grp in df.groupby(group_col, dropna=False):
        m = compute_metrics(grp, total_ref_count=len(grp))
        rows.append({group_col: val, **m})
    return pd.DataFrame(rows)

def standardize_estimates(est: pd.DataFrame) -> pd.DataFrame:
    cols = {c.lower(): c for c in est.columns}
    id_col = next((cols[k] for k in ["building_id", "id", "osm_way_id"] if k in cols), None)
    h_col = next((cols[k] for k in ["est_height_m", "height_m", "pred_height_m", "height", "bhd_height_m"] if k in cols), None)
    src_col = next((cols[k] for k in ["source", "height_source", "method", "estimator"] if k in cols), None)

    if id_col is None or h_col is None:
        raise KeyError(f"Estimates file must contain building_id and height columns. Found: {list(est.columns)}")

    out = pd.DataFrame({
        "building_id": est[id_col].astype(str).str.strip(),
        "est_height_m": pd.to_numeric(est[h_col], errors="coerce"),
        "est_source": est[src_col].astype(str).str.lower() if src_col else "unknown",
    })
    return out.drop_duplicates(subset=["building_id"])

def build_report(merged: pd.DataFrame, tables: dict[str, pd.DataFrame], out_dir: Path, split_label: str):
    valid = merged.dropna(subset=["est_height_m", "ref_height_m"]).copy()
    valid["error_m"] = valid["est_height_m"] - valid["ref_height_m"]
    valid["abs_error_m"] = valid["error_m"].abs()

    # 1. Scatter plot: Estimate vs Reference
    fig_scatter, ax = plt.subplots(figsize=(7.5, 6.5))
    max_val = max(valid["ref_height_m"].max(), valid["est_height_m"].max(), 40) * 1.05
    for city, grp in valid.groupby("city"):
        ax.scatter(grp["ref_height_m"], grp["est_height_m"], alpha=0.55, s=18, label=f"{city} (n={len(grp)})")
    grid = np.linspace(0, max_val, 200)
    ax.plot(grid, grid, "k-", lw=1.2, label="1:1 Perfect Match")
    ax.fill_between(grid, np.maximum(0, grid - 3), grid + 3, color="green", alpha=0.12, label="Â±3 m Target Band")
    ax.set_xlim(0, max_val)
    ax.set_ylim(0, max_val)
    ax.set_xlabel("Reference Height (m)")
    ax.set_ylabel("Estimated Height (m)")
    ax.set_title(f"Estimated vs. Reference Building Height ({split_label})")
    ax.grid(True, linestyle="--", alpha=0.35)
    ax.legend(loc="upper left", fontsize=8)
    fig_scatter.tight_layout()
    fig_scatter.savefig(out_dir / "scatter_est_vs_ref.png", dpi=180)

    # 2. Error by Height Class
    class_order = ["<=6m (1-2F)", "6-15m (3-5F)", "15-30m (6-10F)", ">30m (>10F)"]
    present_classes = [c for c in class_order if c in valid["height_class"].unique()]
    if not present_classes:
        present_classes = sorted(valid["height_class"].unique())

    fig_box, ax = plt.subplots(figsize=(8, 5.2))
    data_by_class = [valid.loc[valid["height_class"] == c, "error_m"].values for c in present_classes]
    ax.boxplot(data_by_class, tick_labels=present_classes, showfliers=True, patch_artist=True,
               boxprops=dict(facecolor="#cfe2f3", color="#2b5c8f"))
    ax.axhline(0, color="black", lw=1.1)
    ax.axhspan(-3, 3, color="green", alpha=0.12, label="Â±3 m Tolerance")
    ax.set_ylabel("Height Error: Estimate - Reference (m)")
    ax.set_title(f"Residual Error Distribution by Height Class ({split_label})")
    ax.grid(True, axis="y", linestyle="--", alpha=0.35)
    ax.legend(loc="upper left", fontsize=8)
    fig_box.tight_layout()
    fig_box.savefig(out_dir / "error_by_height_class.png", dpi=180)

    # 3. Spatial Maps of Large Errors per City
    cities = sorted(valid["city"].unique())
    n_cities = len(cities)
    cols_n = 2
    rows_n = max(1, (n_cities + 1) // 2)
    fig_maps, axes = plt.subplots(rows_n, cols_n, figsize=(11, 4.8 * rows_n))
    axes_flat = np.array(axes).reshape(-1)

    for idx, city in enumerate(cities):
        ax_m = axes_flat[idx]
        c_df = valid[valid["city"] == city].sort_values("abs_error_m")
        small = c_df[c_df["abs_error_m"] <= 3.0]
        large = c_df[c_df["abs_error_m"] > 3.0]

        ax_m.scatter(small["lon"], small["lat"], c="#9ecae1", s=14, alpha=0.65, label=f"<=3 m (n={len(small)})")
        sc = ax_m.scatter(
            large["lon"], large["lat"], c=large["error_m"], cmap="coolwarm",
            vmin=-15, vmax=15, s=34, edgecolors="black", linewidths=0.4,
            label=f">3 m Large Error (n={len(large)})"
        )
        plt.colorbar(sc, ax=ax_m, fraction=0.046, pad=0.04, label="Error (m)")
        ax_m.set_title(f"{city}: Spatial Error Map ({len(large)}/{len(c_df)} > 3 m)")
        ax_m.set_xlabel("Longitude")
        ax_m.set_ylabel("Latitude")
        ax_m.grid(True, linestyle=":", alpha=0.35)
        ax_m.legend(loc="best", fontsize=7.5)

    for extra_ax in axes_flat[n_cities:]:
        extra_ax.axis("off")

    fig_maps.tight_layout()
    fig_maps.savefig(out_dir / "city_large_error_maps.png", dpi=180)

    # 4. Combine tables & charts into a single multi-page PDF report
    pdf_path = out_dir / "evaluation_report.pdf"
    with PdfPages(pdf_path) as pdf:
        # Page 1: Summary Metrics Tables
        fig_tbl, ax_t = plt.subplots(figsize=(11, 8.5))
        ax_t.axis("off")
        ax_t.set_title(f"Building Height Evaluation Report â€” {split_label.upper()}", fontsize=14, fontweight="bold", pad=16)

        y_cursor = 0.92
        for title, tbl in tables.items():
            ax_t.text(0.01, y_cursor, title, fontsize=10.5, fontweight="bold", transform=ax_t.transAxes)
            y_cursor -= 0.02
            display_tbl = tbl.copy()
            table_height = min(0.24, 0.032 * (len(display_tbl) + 1))
            t = ax_t.table(
                cellText=display_tbl.values,
                colLabels=display_tbl.columns,
                bbox=[0.01, y_cursor - table_height, 0.98, table_height],
                cellLoc="center",
            )
            t.auto_set_font_size(False)
            t.set_fontsize(7.5)
            y_cursor -= (table_height + 0.045)

        pdf.savefig(fig_tbl)
        plt.close(fig_tbl)

        for fig in [fig_scatter, fig_box, fig_maps]:
            pdf.savefig(fig)
            plt.close(fig)

    print(f"PDF report written -> {pdf_path}")

def main():
    parser = argparse.ArgumentParser(description="Evaluate estimated building heights against reference dataset.")
    parser.add_argument("--reference", required=True, help="Path to reference_v1_calibration.csv or reference_v1_holdout.csv")
    parser.add_argument("--estimates", required=True, help="Path to estimated heights CSV (must include building_id and height)")
    parser.add_argument("--out-dir", default="outputs/evaluation", help="Directory to write metrics CSVs, charts, and PDF report")
    parser.add_argument("--mode", choices=["evaluate", "calibrate"], default="evaluate",
                        help="Execution mode. Calibration/tuning is strictly blocked on hold-out files.")
    args = parser.parse_args()

    ref_path = Path(args.reference)
    is_holdout = "holdout" in ref_path.name.lower()

    # Hold-out protection rule (BHD-3.3 / BHD-5.1)
    if is_holdout and args.mode == "calibrate":
        sys.exit("ERROR [HOLD-OUT PROTECTION]: Refusing to run calibration/tuning on the hold-out dataset!")

    split_label = "holdout" if is_holdout else "calibration"
    out_dir = Path(args.out_dir) / split_label
    out_dir.mkdir(parents=True, exist_ok=True)

    ref = pd.read_csv(ref_path)
    ref["building_id"] = ref["building_id"].astype(str).str.strip()
    ref["ref_height_m"] = pd.to_numeric(ref["height_m"], errors="coerce")

    est = standardize_estimates(pd.read_csv(args.estimates))
    merged = ref.merge(est, on="building_id", how="left")

    overall_df = pd.DataFrame([{"scope": "OVERALL", **compute_metrics(merged, total_ref_count=len(ref))}])
    city_df = grouped_metrics(merged, "city")
    class_df = grouped_metrics(merged, "height_class")
    source_df = grouped_metrics(merged.dropna(subset=["est_height_m"]), "est_source")

    overall_df.to_csv(out_dir / "metrics_overall.csv", index=False)
    city_df.to_csv(out_dir / "metrics_by_city.csv", index=False)
    class_df.to_csv(out_dir / "metrics_by_height_class.csv", index=False)
    source_df.to_csv(out_dir / "metrics_by_source.csv", index=False)
    merged.to_csv(out_dir / "joined_evaluation_rows.csv", index=False)

    print(f"\n=== EVALUATION SUMMARY ({split_label.upper()}) ===")
    print(overall_df.to_string(index=False))
    print("\n--- By City ---")
    print(city_df.to_string(index=False))

    build_report(
        merged,
        {
            "Overall Accuracy vs. Targets (MAE<=3.0m, Bias [-1,+1]m, >=75% within Â±3m, Tall MedRel<=25%, Cov>=98%)": overall_df,
            "Accuracy by City": city_df,
            "Accuracy by Height Class": class_df,
            "Accuracy by Estimation Source (main / terrain / fused)": source_df,
        },
        out_dir,
        split_label,
    )

if __name__ == "__main__":
    main()
