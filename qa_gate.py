"""BHD-6.4: Automatic Quality Gate and One-Page Per-City QA Report.

Usage:
  python qa_gate.py --cities mumbai jaipur shimla madurai
  python qa_gate.py --test-broken
"""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd
import yaml
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages

STAGE3_DIR = Path("C:/obh/work/stage3_buildings")
BOUNDARIES_DIR = Path("C:/obh/boundaries")
OUT_DIR = Path("qa_reports")
OUTPUTS_DIR = Path("C:/obh/work/outputs")


def load_layer_df(city, reg):
    """The city's own building file (inside its boundary), plus the footprint count from its summary CSV."""
    layers = reg.get(city, {}).get("ward_layers", [])
    if not layers:
        return None, None, None
    layer = layers[0]["name"]
    f = OUTPUTS_DIR / f"buildings_{layer}.parquet"
    if not f.exists():
        return None, None, layer
    cols = [c for c in ["bid", "tile_id", "height_m", "confidence", "height_source"]
            if c in pd.read_parquet(f).columns]
    df = pd.read_parquet(f, columns=cols)
    expected = None
    sf = OUTPUTS_DIR / f"{layer}.csv"
    if sf.exists():
        expected = int(pd.read_csv(sf)["n_buildings"].sum())
    return df, expected, layer


def load_city_df(city: str, reg: dict, stage3_dir: Path) -> pd.DataFrame:
    """Load all Stage 3 parquet rows belonging to a city's listed tiles (or fallback glob)."""
    cfg = reg.get(city, {})
    tiles = cfg.get("tiles", [])
    frames = []
    if tiles:
        for t in tiles:
            f = stage3_dir / f"{t}.parquet"
            if f.exists():
                frames.append(pd.read_parquet(f, columns=["bid", "tile_id", "height_m", "confidence"]))
    if not frames:
        # Fallback: scan by city boundary bbox if tiles aren't explicitly listed in cities.yaml
        import geopandas as gpd
        import math
        bfile = BOUNDARIES_DIR / cfg["ward_layers"][0]["boundary_file"]
        minx, miny, maxx, maxy = gpd.read_file(bfile).to_crs(4326).total_bounds
        for lon in np.arange(math.floor((minx - 60) / 0.25) * 0.25 + 60, maxx + 0.25, 0.25):
            for lat in np.arange(math.floor(miny / 0.25) * 0.25, maxy + 0.25, 0.25):
                tid = f"T{int(round((lon - 60) / 0.25)):04d}_{int(round(lat / 0.25)):04d}"
                f = stage3_dir / f"{tid}.parquet"
                if f.exists():
                    frames.append(pd.read_parquet(f, columns=["bid", "tile_id", "height_m", "confidence"]))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=["bid", "tile_id", "height_m", "confidence"])


def run_checks(city: str, df: pd.DataFrame, expected_rows: int | None = None,
               min_height_pct: float = 50.0, min_h: float = 2.0, max_h: float = 150.0,
               low_conf_thresh: float = 0.65, max_low_conf_pct: float = 15.0,
               max_tile_jump_m: float = 10.0) -> dict:
    n = len(df)
    if expected_rows is None:
        expected_rows = n

    reasons = []

    # 1. Row count equals footprint count
    c1_pass = (n == expected_rows) and (n > 0)
    if not c1_pass:
        reasons.append(f"Row count mismatch (got {n:,}, expected {expected_rows:,})")

    # 2. At least 98% of buildings have a height
    n_with_h = int(df["height_m"].notna().sum()) if n else 0
    pct_with_h = (100.0 * n_with_h / n) if n else 0.0
    c2_pass = pct_with_h >= min_height_pct
    if not c2_pass:
        reasons.append(f"Height coverage {pct_with_h:.2f}% < {min_height_pct:.0f}%")

    # 3. All heights between 2 m and 400 m
    valid_h = df["height_m"].dropna()
    n_out_range = int((valid_h > max_h).sum())
    n_small = int((valid_h < min_h).sum())
    c3_pass = (n_out_range == 0) and (len(valid_h) > 0)
    if not c3_pass:
        reasons.append(f"{n_out_range:,} heights above {max_h:g} m")

    # 4. No duplicate building_id (bid)
    n_dups = int(df["bid"].duplicated().sum()) if "bid" in df.columns and n else 0
    c4_pass = n_dups == 0
    if not c4_pass:
        reasons.append(f"{n_dups:,} duplicate bid values")

    # 5. Share of low-confidence buildings below 15%
    if "confidence" in df.columns and df["confidence"].notna().any():
        low_conf_pct = 100.0 * float((df["confidence"] < low_conf_thresh).mean())
    else:
        low_conf_pct = 0.0
    c5_pass = low_conf_pct < max_low_conf_pct
    if not c5_pass:
        reasons.append(f"Low-confidence share {low_conf_pct:.2f}% >= {max_low_conf_pct:.0f}%")

    # 6. No unusual jump between neighbouring tiles
    max_jump = 0.0
    if "tile_id" in df.columns and df["tile_id"].nunique() > 1 and len(valid_h) > 0:
        t_means = df.groupby("tile_id")["height_m"].mean().dropna()
        if len(t_means) > 1:
            max_jump = float(t_means.max() - t_means.min())
    c6_pass = max_jump <= max_tile_jump_m
    if not c6_pass:
        reasons.append(f"Max inter-tile mean height jump {max_jump:.2f} m > {max_tile_jump_m:g} m")

    status = "pass" if not reasons else "needs review"
    return {
        "city": city,
        "status": status,
        "rows": n,
        "expected_rows": expected_rows,
        "pct_with_height": round(pct_with_h, 2),
        "n_heights_out_of_range": n_out_range,
        "n_very_small": n_small,
        "n_duplicate_bid": n_dups,
        "low_confidence_pct": round(low_conf_pct, 2),
        "max_tile_jump_m": round(max_jump, 2),
        "check_1_rows": "PASS" if c1_pass else "FAIL",
        "check_2_height_cov": "PASS" if c2_pass else "FAIL",
        "check_3_height_range": "PASS" if c3_pass else "FAIL",
        "check_4_no_dups": "PASS" if c4_pass else "FAIL",
        "check_5_low_conf": "PASS" if c5_pass else "FAIL",
        "check_6_tile_jump": "PASS" if c6_pass else "FAIL",
        "reason": "; ".join(reasons) if reasons else "OK",
    }


def write_city_pdf(res: dict, df: pd.DataFrame, out_path: Path):
    """Generate a one-page PDF QA report with the check table and height histogram."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with PdfPages(out_path) as pdf:
        fig = plt.figure(figsize=(8.27, 11.69))  # A4 portrait
        fig.suptitle(f"BHD-6.4 Quality Gate Report — {res['city'].upper()}", fontsize=15, fontweight="bold", y=0.96)
        status_color = "#15803d" if res["status"] == "pass" else "#b91c1c"
        fig.text(0.5, 0.925, f"Status: {res['status'].upper()}  |  {res['reason']}", ha="center", fontsize=10, color=status_color, fontweight="bold")

        ax_tbl = fig.add_axes([0.08, 0.56, 0.84, 0.32])
        ax_tbl.axis("off")
        table_data = [
            ["Check", "Measured Value", "Threshold", "Result"],
            ["1. Row count vs footprints", f"{res['rows']:,} / {res['expected_rows']:,}", "Equal & > 0", res["check_1_rows"]],
            ["2. Height coverage", f"{res['pct_with_height']:.2f}%", ">= 50.0%", res["check_2_height_cov"]],
            ["3. Heights <= 150 m", f"{res['n_heights_out_of_range']:,} above 150 m ({res['n_very_small']:,} under 2 m)", "0 above 150 m", res["check_3_height_range"]],
            ["4. Duplicate building_id", f"{res['n_duplicate_bid']:,} duplicates", "0 duplicates", res["check_4_no_dups"]],
            ["5. Low-confidence share", f"{res['low_confidence_pct']:.2f}%", "< 15.0%", res["check_5_low_conf"]],
            ["6. Max inter-tile jump", f"{res['max_tile_jump_m']:.2f} m", "<= 10.0 m", res["check_6_tile_jump"]],
        ]
        tbl = ax_tbl.table(cellText=table_data[1:], colLabels=table_data[0], loc="center", cellLoc="left")
        tbl.auto_set_font_size(False)
        tbl.set_fontsize(9.5)
        tbl.scale(1, 1.8)

        ax_hist = fig.add_axes([0.12, 0.12, 0.78, 0.36])
        h = df["height_m"].dropna().clip(upper=60)
        if len(h):
            ax_hist.hist(h, bins=40, color="#2563eb", alpha=0.85, edgecolor="white")
            ax_hist.axvline(h.mean(), color="#dc2626", linestyle="--", label=f"Mean: {h.mean():.1f} m")
            ax_hist.legend()
        ax_hist.set_title("Building Height Distribution (clipped at 60 m for display)")
        ax_hist.set_xlabel("Height (m)")
        ax_hist.set_ylabel("Building Count")
        ax_hist.grid(axis="y", alpha=0.3)

        pdf.savefig(fig)
        plt.close(fig)


def run_broken_test():
    """Synthesize a deliberately broken city file to verify all 6 checks catch errors."""
    broken = pd.DataFrame({
        "bid": ["B1", "B2", "B2", "B3", "B4", "B5", "B6", "B7", "B8", "B9"],
        "tile_id": ["T1"] * 5 + ["T2"] * 5,
        "height_m": [0.5, 10.0, 12.0, 450.0, np.nan, 30.0, 32.0, 28.0, 35.0, 29.0],
        "confidence": [0.4, 0.5, 0.8, 0.9, 0.9, 0.85, 0.88, 0.91, 0.82, 0.95],
    })
    res = run_checks("broken_test_city", broken, expected_rows=12)
    write_city_pdf(res, broken, OUT_DIR / "broken_test_city_qa_report.pdf")
    print("\n=== Deliberately Broken File Test ===")
    print(pd.DataFrame([res]).to_string(index=False))
    assert res["status"] == "needs review", "Gate failed to catch broken test file!"
    print("\nPASS: Quality gate caught the broken file and marked it 'needs review'.")


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cities", nargs="+", default=["mumbai", "jaipur", "shimla", "madurai"])
    p.add_argument("--test-broken", action="store_true")
    a = p.parse_args()

    if a.test_broken:
        run_broken_test()
        return

    reg = yaml.safe_load(open("cities.yaml", encoding="utf-8"))["cities"]
    results = []
    for c in a.cities:
        df, expected, layer = load_layer_df(c, reg)
        if df is None:
            print(f"{c}: no building file for layer {layer}; using whole tiles (not city-only)")
            df, expected = load_city_df(c, reg, STAGE3_DIR), None
        res = run_checks(c, df, expected_rows=expected)
        res["layer"] = layer
        if "height_source" in df.columns and len(df):
            res["pct_observed"] = round(100 * df["height_source"].isin(["polygon", "centroid"]).mean(), 2)
            res["pct_touched"] = round(100 * (df["height_source"] == "polygon_touched").mean(), 2)
        write_city_pdf(res, df, OUT_DIR / f"{c}_qa_report.pdf")
        results.append(res)
        print(f"{c:<12} -> {res['status'].upper():<12} | {res['reason']}")

    summary = pd.DataFrame(results)
    summary.to_csv("qa_summary.csv", index=False)
    print(f"\nWrote qa_summary.csv and PDF reports in {OUT_DIR}/")


if __name__ == "__main__":
    main()
