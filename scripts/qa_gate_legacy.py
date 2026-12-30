import json
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


def run_city_qa(
    city: str,
    df: pd.DataFrame,
    expected_footprint_count: int,
    out_dir: Path,
    tile_jump_threshold: float = 0.50,
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    reasons = []
    checks = {}

    # 1. Row count == footprint count
    row_count = len(df)
    c1 = (row_count == expected_footprint_count)
    checks["row_count_matches_footprint"] = c1
    if not c1:
        reasons.append(f"Row count {row_count:,} != expected footprint count {expected_footprint_count:,}")

    # Normalize height & confidence columns flexibly
    h_col = next((c for c in ["height_m", "height", "pred_height_m"] if c in df.columns), None)
    if h_col is None:
        heights = pd.Series(dtype=float)
        valid_h = pd.Series([], dtype=bool)
    else:
        heights = pd.to_numeric(df[h_col], errors="coerce")
        valid_h = heights.notna()

    # 2. >= 98% of buildings have a height
    height_share = float(valid_h.mean()) if row_count > 0 else 0.0
    c2 = (height_share >= 0.98)
    checks["height_coverage_ge_98pct"] = c2
    if not c2:
        reasons.append(f"Height coverage {height_share * 100:.2f}% < 98.00%")

    # 3. All heights between 2 m and 400 m (evaluated on present heights)
    present_h = heights[valid_h]
    in_bounds = (present_h >= 2.0) & (present_h <= 400.0)
    c3 = bool(in_bounds.all()) if len(present_h) > 0 else False
    checks["heights_between_2m_and_400m"] = c3
    if not c3:
        out_cnt = int((~in_bounds).sum())
        reasons.append(f"{out_cnt:,} building heights outside [2m, 400m]")

    # 4. No duplicate building_id
    id_col = next((c for c in ["building_id", "id", "full_plus_code"] if c in df.columns), None)
    if id_col and row_count > 0:
        dup_cnt = int(df[id_col].duplicated().sum())
    else:
        dup_cnt = 0
    c4 = (dup_cnt == 0)
    checks["no_duplicate_building_id"] = c4
    if not c4:
        reasons.append(f"{dup_cnt:,} duplicate building IDs found")

    # 5. Low-confidence buildings < 15%
    conf_col = next((c for c in ["confidence", "conf", "height_confidence"] if c in df.columns), None)
    flag_col = next((c for c in ["low_confidence", "is_low_conf"] if c in df.columns), None)
    if flag_col and row_count > 0:
        low_conf_share = float(df[flag_col].astype(bool).mean())
    elif conf_col and row_count > 0:
        conf_vals = pd.to_numeric(df[conf_col], errors="coerce")
        low_conf_share = float((conf_vals < 0.75).mean())
    else:
        low_conf_share = 0.0
    c5 = (low_conf_share < 0.15)
    checks["low_confidence_lt_15pct"] = c5
    if not c5:
        reasons.append(f"Low-confidence share {low_conf_share * 100:.2f}% >= 15.00%")

    # 6. No unusual jump between neighbouring tiles
    tile_col = next((c for c in ["tile_id", "tile", "h3_r7", "h3_r8"] if c in df.columns), None)
    max_jump = 0.0
    c6 = True
    if tile_col and len(present_h) > 0:
        t_df = df.loc[valid_h, [tile_col]].copy()
        t_df["h"] = present_h.values
        medians = t_df.groupby(tile_col)["h"].median().sort_values()
        if len(medians) > 1:
            diffs = medians.diff().dropna().abs()
            prevs = medians.shift(1).dropna().replace(0, np.nan)
            rel_jumps = (diffs / prevs).dropna()
            if len(rel_jumps) > 0:
                max_jump = float(rel_jumps.max())
                c6 = (max_jump <= tile_jump_threshold)
    checks["no_neighbour_tile_jump"] = c6
    if not c6:
        reasons.append(f"Max neighbouring tile median jump {max_jump * 100:.1f}% > {tile_jump_threshold * 100:.0f}%")

    status = "pass" if all(checks.values()) else "needs review"
    reason_str = "; ".join(reasons) if reasons else "All 6 checks passed"

    # Generate 1-page QA report + histogram PNG
    hist_path = out_dir / f"{city}_height_hist.png"
    fig, ax = plt.subplots(figsize=(7, 3.2), dpi=150)
    plot_h = present_h[(present_h >= 0) & (present_h <= 120)]
    if len(plot_h) > 0:
        ax.hist(plot_h, bins=30, color="#2563eb", edgecolor="white")
    ax.set_title(f"{city} — Building Height Distribution (Status: {status.upper()})")
    ax.set_xlabel("Height (m)")
    ax.set_ylabel("Buildings")
    fig.tight_layout()
    fig.savefig(hist_path)
    plt.close(fig)

    report_path = out_dir / f"{city}_qa_report.md"
    lines = [
        f"# QA Report — {city}",
        f"**Status:** `{status}`",
        f"**Reason:** {reason_str}",
        "",
        "## Check Summary",
        "| Check | Result |",
        "|---|---|",
    ]
    for k, v in checks.items():
        lines.append(f"| `{k}` | {'PASS' if v else 'FAIL'} |")
    lines += [
        "",
        "## Height Histogram",
        f"![{city} height histogram]({hist_path.name})",
    ]
    report_path.write_text("\n".join(lines), encoding="utf-8")

    return {
        "city": city,
        "status": status,
        "reason": reason_str,
        "rows": row_count,
        "expected_rows": expected_footprint_count,
        "height_coverage_pct": round(height_share * 100, 2),
        "low_conf_pct": round(low_conf_share * 100, 2),
        "max_tile_jump_pct": round(max_jump * 100, 2),
        "report_path": str(report_path),
    }


def self_test():
    qa_out = Path("qa_output_test")
    good_df = pd.DataFrame({
        "building_id": [f"b_{i}" for i in range(100)],
        "tile_id": ["T1"] * 50 + ["T2"] * 50,
        "height_m": np.clip(np.random.default_rng(42).normal(12.0, 4.0, 100), 3.0, 80.0),
        "confidence": np.full(100, 0.90),
    })
    res_good = run_city_qa("pilot_good_city", good_df, expected_footprint_count=100, out_dir=qa_out)

    # Deliberately broken file: duplicate IDs, missing heights, out-of-range height (650m), wrong row count
    broken_df = good_df.copy()
    broken_df.loc[0:9, "height_m"] = np.nan
    broken_df.loc[10, "height_m"] = 650.0
    broken_df.loc[11, "building_id"] = broken_df.loc[12, "building_id"]
    res_bad = run_city_qa("pilot_broken_city", broken_df, expected_footprint_count=120, out_dir=qa_out)

    print("GOOD:", json.dumps(res_good, indent=2))
    print("BROKEN:", json.dumps(res_bad, indent=2))
    assert res_good["status"] == "pass"
    assert res_bad["status"] == "needs review"


if __name__ == "__main__":
    self_test()
