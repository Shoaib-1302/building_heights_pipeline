"""Stage 5: QA report + calibration against buildings with known floor counts."""
from __future__ import annotations

import json
import logging

import duckdb
import numpy as np
import pandas as pd

from .config import Config
from .manifest import Manifest

log = logging.getLogger("obh.qa")


def report(cfg: Config) -> dict:
    man = Manifest(cfg.manifest_path)
    s = man.summary()
    glob = (cfg.stage3_dir / "*.parquet").as_posix()
    con = duckdb.connect()
    q = lambda sql: con.execute(sql.replace("{B}", f"read_parquet('{glob}', union_by_name=True)")).df()  # noqa: E731
    overall = q("""SELECT COUNT(*) n, COUNT(height_m) n_h, ROUND(100.0*COUNT(height_m)/COUNT(*),1) pct_h,
                   ROUND(MEDIAN(height_m),1) med_h, ROUND(QUANTILE_CONT(height_m,0.99),1) p99_h,
                   ROUND(MAX(height_m),1) max_h, SUM(CASE WHEN height_flag='implausible' THEN 1 ELSE 0 END) n_implausible
                   FROM {B}""").iloc[0].to_dict()
    by_source = q("SELECT height_source, COUNT(*) n FROM {B} GROUP BY 1 ORDER BY 2 DESC")
    by_class = q("SELECT COALESCE(height_class,'no_height') height_class, COUNT(*) n FROM {B} GROUP BY 1 ORDER BY 1")
    by_floors = q("SELECT floors_est, COUNT(*) n FROM {B} WHERE floors_est IS NOT NULL GROUP BY 1 ORDER BY 1 LIMIT 60")
    tallest = q("""SELECT bid, tile_id, ROUND(lat,6) lat, ROUND(lon,6) lon, height_m, height_max_m, floors_est,
                   ROUND(area_m2,0) area_m2 FROM {B} WHERE height_m IS NOT NULL ORDER BY height_m DESC LIMIT 25""")
    tallest["check_on_map"] = [f"https://www.google.com/maps/@{a},{b},19z/data=!3m1!1e3"
                               for a, b in zip(tallest.lat, tallest.lon)]
    low_tiles = q("""SELECT tile_id, COUNT(*) n, ROUND(100.0*COUNT(height_m)/COUNT(*),1) pct_h FROM {B}
                     GROUP BY 1 HAVING COUNT(*)>=500 ORDER BY pct_h ASC LIMIT 15""")
    problems = man.tiles("n_buildings>0 AND extract_status IN ('failed','no_raster','pending')")

    lines = ["# Open Buildings heights: QA report", "",
             f"* CSV files: {s['csv']}",
             f"* Tiles with buildings: {s['tiles_total']:,}; raster status {s['raster']}; extract status {s['extract']}",
             f"* Buildings ingested (stage 1): {s['buildings_total']:,}",
             f"* Buildings with stage-3 output: {int(overall['n']):,}; with a height: {int(overall['n_h']):,} ({overall['pct_h']}%)",
             f"* Height (m): median {overall['med_h']}, p99 {overall['p99_h']}, max {overall['max_h']}; "
             f"flagged implausible: {int(overall['n_implausible'])}",
             "", "## Height source", by_source.to_markdown(index=False),
             "", "## Height classes", by_class.to_markdown(index=False),
             "", "## Floors (estimated)", by_floors.to_markdown(index=False),
             "", "## 25 tallest buildings: eyeball these on satellite", tallest.to_markdown(index=False),
             "", "## Tiles with the lowest share of buildings with a height (>=500 buildings)",
             low_tiles.to_markdown(index=False),
             "", f"## Tiles needing attention: {len(problems)}"]
    for t in problems[:200]:
        lines.append(f"* {t['tile_id']}: raster={t['raster_status']} extract={t['extract_status']} "
                     f"{(t['error'] or '')[:160]}")
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    (cfg.out_dir / "qa_report.md").write_text("\n".join(lines), encoding="utf-8")
    js = {"summary": s, "overall": {k: (float(v) if v is not None else None) for k, v in overall.items()},
          "problem_tiles": len(problems)}
    (cfg.out_dir / "qa_summary.json").write_text(json.dumps(js, indent=2, default=str), encoding="utf-8")
    log.info("QA report: %s", cfg.out_dir / "qa_report.md")
    return js


def calibrate(cfg: Config, known_csv: str, search_m: float = 15.0) -> pd.DataFrame:
    """known_csv columns: name, lat, lon, floors (above ground, ground floor = 1).
    Matches each point to the building whose centroid is nearest (within
    search_m), then reports error and the floor height that best fits."""
    known = pd.read_csv(known_csv)
    need = {"name", "lat", "lon", "floors"}
    if not need.issubset(known.columns):
        raise SystemExit(f"{known_csv} needs columns {sorted(need)}")
    glob = (cfg.stage3_dir / "*.parquet").as_posix()
    con = duckdb.connect()
    rows = []
    d = search_m / 111_320.0 * 1.5
    for r in known.itertuples():
        m = con.execute(f"""
            SELECT bid, lat, lon, height_m, floors_est, area_m2,
                   ((lat-{r.lat})*111320)^2 + ((lon-{r.lon})*111320*cos(radians({r.lat})))^2 AS d2
            FROM read_parquet('{glob}', union_by_name=True)
            WHERE lat BETWEEN {r.lat - d} AND {r.lat + d} AND lon BETWEEN {r.lon - d} AND {r.lon + d}
            ORDER BY d2 LIMIT 1""").df()
        if m.empty or m.d2.iloc[0] > search_m ** 2:
            rows.append({"name": r.name, "floors_known": r.floors, "matched": False})
            continue
        m = m.iloc[0]
        rows.append({"name": r.name, "floors_known": r.floors, "matched": True, "bid": int(m.bid),
                     "dist_m": round(float(np.sqrt(m.d2)), 1), "height_m": m.height_m,
                     "floors_est": m.floors_est, "area_m2": round(float(m.area_m2))})
    out = pd.DataFrame(rows)
    ok = out[out.get("matched", False) & out.get("height_m").notna()] if "height_m" in out else out.iloc[0:0]
    summary = {"n_points": len(out), "n_matched_with_height": len(ok)}
    if len(ok):
        err = ok.floors_est - ok.floors_known
        summary.update({
            "floors_mae": round(float(err.abs().mean()), 2),
            "floors_bias": round(float(err.mean()), 2),
            "within_1_floor_pct": round(float((err.abs() <= 1).mean() * 100), 1),
            "best_fit_floor_height_m": round(float(np.median(ok.height_m / ok.floors_known)), 2),
        })
    cfg.out_dir.mkdir(parents=True, exist_ok=True)
    out.to_csv(cfg.out_dir / "calibration_matches.csv", index=False)
    (cfg.out_dir / "calibration_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    for k, v in summary.items():
        print(f"{k:26s}: {v}")
    return out
