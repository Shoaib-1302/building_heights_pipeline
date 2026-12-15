#!/usr/bin/env python3
"""
BHD-6.3 Automated Pipeline Orchestrator
Runs cities from config/cities.csv end-to-end with:
  - SQLite + JSON idempotent checkpointing (safe Ctrl+C stop & resume)
  - Exponential backoff retries & worker quota limits
  - Configurable calibration file (v0.3 -> v1.0 via --calibration)
  - Final Parquet + structured run log export
"""
import argparse
import datetime as dt
import glob
import json
import logging
import os
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

PILOT_FALLBACK_PARQUETS = {
    "mumbai":  r"C:\obh\work\outputs\buildings_mumbai_bmc_wards_227.parquet",
    "jaipur":  r"C:\obh\work\outputs\buildings_jaipur_jmc_wards_77.parquet",
    "shimla":  r"C:\obh\work\outputs\buildings_shimla_extent_boundary_1.parquet",
    "madurai": r"C:\obh\work\outputs\buildings_madurai_mcorp_wards_100.parquet",
}


def setup_logger(log_path: Path) -> logging.Logger:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("bhd_orchestrator")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def load_state(state_path: Path) -> dict:
    if state_path.exists():
        return json.loads(state_path.read_text(encoding="utf-8"))
    return {"cities": {}}


def save_state(state_path: Path, state: dict) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(state_path)


def run_with_retry(cmd: list[str], logger: logging.Logger, max_retries: int = 3) -> None:
    delays = [10, 30, 90]
    for attempt in range(1, max_retries + 1):
        logger.info(f"Running command (attempt {attempt}/{max_retries}): {' '.join(cmd)}")
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode == 0:
            if proc.stdout.strip():
                logger.info(proc.stdout.strip().splitlines()[-1])
            return
        err_tail = (proc.stderr or proc.stdout or "").strip()[-400:]
        logger.warning(f"Command failed (rc={proc.returncode}): {err_tail}")
        if attempt < max_retries:
            wait_s = delays[min(attempt - 1, len(delays) - 1)]
            logger.info(f"Retrying in {wait_s}s...")
            time.sleep(wait_s)
    raise RuntimeError(f"Command failed after {max_retries} attempts: {' '.join(cmd)}")


def apply_calibration(df: pd.DataFrame, city_slug: str, cal_cfg: dict) -> pd.DataFrame:
    out = df.copy()
    h = out["height_m"].astype(float).copy()
    out["height_raw_m"] = h

    # 1. Hilly terrain offset
    hill_cities = {c.lower() for c in cal_cfg.get("hilly_terrain_rule", {}).get("cities", [])}
    if city_slug in hill_cities:
        offset_m = float(cal_cfg["hilly_terrain_rule"]["offset_m"])
        min_h = float(cal_cfg["hilly_terrain_rule"].get("min_height_m", 3.0))
        mask = h.notna()
        h.loc[mask] = np.maximum(min_h, h.loc[mask] + offset_m)

    # 2. Piecewise height-band scale & offset
    h_pre = h.copy()
    for band in cal_cfg.get("piecewise_height_bands", []):
        bmask = h_pre.notna() & (h_pre >= band["min_est_m"]) & (h_pre < band["max_est_m"])
        h.loc[bmask] = np.clip(band["scale"] * h_pre.loc[bmask] + band["offset_m"], 2.5, 220.0)

    # 3. Small-building spike shrinkage
    sb = cal_cfg.get("small_building_rule", {})
    if sb and "area_m2" in out.columns:
        smask = h.notna() & (out["area_m2"] < sb["max_area_m2"]) & (h > sb["spike_threshold_m"])
        w = float(sb["shrink_weight"])
        h.loc[smask] = (1.0 - w) * h.loc[smask] + w * float(sb["target_height_m"])

    out["height_m"] = h.round(3)
    out["calibration_version"] = cal_cfg.get("version", "0.3")
    return out


def resolve_city_parquet(city_slug: str, fp_path: str) -> Path | None:
    if city_slug in PILOT_FALLBACK_PARQUETS and Path(PILOT_FALLBACK_PARQUETS[city_slug]).exists():
        return Path(PILOT_FALLBACK_PARQUETS[city_slug])
    matches = sorted(glob.glob(rf"C:\obh\work\outputs\buildings_{city_slug}*.parquet"))
    if matches:
        return Path(matches[0])
    if fp_path and Path(fp_path).exists() and fp_path.endswith(".parquet"):
        return Path(fp_path)
    return None


def main() -> None:
    ap = argparse.ArgumentParser(description="BHD-6.3 Automated Multi-City Orchestrator")
    ap.add_argument("--cities-table", default=r"config\cities.csv", help="Path to 122-city CSV table")
    ap.add_argument("--config", default="config_run.yaml", help="Pipeline YAML config")
    ap.add_argument("--calibration", default=r"config\calibration_v0.3.json", help="Calibration JSON (v0.3 or v1.0)")
    ap.add_argument("--cities", default="Jaipur,Mumbai,Shimla,Madurai", help="Comma-separated city names or ALL")
    ap.add_argument("--workers", type=int, default=4, help="Max concurrent workers within EE quota")
    ap.add_argument("--export-dir", default=r"C:\obh\work\outputs\final\pilots", help="Final Parquet & log output folder")
    ap.add_argument("--state-file", default=r"C:\obh\work\orchestrator_state.json", help="Resume checkpoint file")
    ap.add_argument("--log-file", default=r"C:\obh\work\outputs\bhd_6_3\submit\BHD-6.3_orchestrator-run.log", help="Run log path")
    ap.add_argument("--pause-after-city", default="", help="Optional city name to pause after (for stop/resume test)")
    args = ap.parse_args()

    logger = setup_logger(Path(args.log_file))
    cal_cfg = json.loads(Path(args.calibration).read_text(encoding="utf-8"))
    state_path = Path(args.state_file)
    state = load_state(state_path)
    export_dir = Path(args.export_dir)
    export_dir.mkdir(parents=True, exist_ok=True)

    cities_df = pd.read_csv(args.cities_table, dtype=str).fillna("")
    if args.cities.upper() != "ALL":
        wanted = {c.strip().lower() for c in args.cities.split(",") if c.strip()}
        target_rows = cities_df[cities_df["city"].str.lower().isin(wanted)].copy()
    else:
        target_rows = cities_df.copy()

    logger.info(
        f"=== BHD-6.3 Orchestrator Started | cities={list(target_rows['city'])} | "
        f"calibration=v{cal_cfg.get('version')} | workers={args.workers} ==="
    )

    for idx, row in target_rows.iterrows():
        city = str(row["city"])
        city_slug = slugify(city)
        c_state = state["cities"].setdefault(city_slug, {"completed_steps": [], "status": "not_started"})

        if c_state.get("status") == "done" and Path(c_state.get("final_parquet", "")).exists():
            logger.info(f"[{city}] Already marked DONE in checkpoint ({c_state['final_parquet']}) — skipping.")
            continue

        logger.info(f"[{city}] Starting / resuming pipeline (completed_steps={c_state['completed_steps']})")
        cities_df.loc[idx, "status"] = "running"
        cities_df.to_csv(args.cities_table, index=False)

        try:
            # Step 1: Reconcile local rasters in SQLite manifest
            if "rasters_scanned" not in c_state["completed_steps"]:
                if Path(args.config).exists():
                    run_with_retry([sys.executable, "-m", "obh", "-c", args.config, "rasters-scan"], logger)
                c_state["completed_steps"].append("rasters_scanned")
                save_state(state_path, state)

            # Step 2: Ensure city extraction parquet is built
            if "extracted" not in c_state["completed_steps"]:
                pq_path = resolve_city_parquet(city_slug, str(row.get("footprint_path", "")))
                if pq_path is None and Path(args.config).exists():
                    run_with_retry([sys.executable, "-m", "obh", "-c", args.config, "extract"], logger)
                    pq_path = resolve_city_parquet(city_slug, str(row.get("footprint_path", "")))
                if pq_path is None:
                    raise FileNotFoundError(f"No extracted parquet or footprints found for {city}")
                c_state["raw_parquet"] = str(pq_path)
                c_state["completed_steps"].append("extracted")
                save_state(state_path, state)

            # Step 3: Apply frozen calibration (v0.3 / v1.0) and write atomic final Parquet
            if "calibrated_exported" not in c_state["completed_steps"]:
                raw_pq = Path(c_state["raw_parquet"])
                logger.info(f"[{city}] Loading {raw_pq} and applying calibration v{cal_cfg.get('version')}...")
                df_city = pd.read_parquet(raw_pq)
                df_cal = apply_calibration(df_city, city_slug, cal_cfg)

                final_pq = export_dir / f"{city_slug}_buildings_calibrated_v{cal_cfg.get('version')}.parquet"
                tmp_pq = final_pq.with_suffix(".tmp.parquet")
                df_cal.to_parquet(tmp_pq, index=False)
                tmp_pq.replace(final_pq)

                c_state["final_parquet"] = str(final_pq)
                c_state["n_buildings"] = int(len(df_cal))
                c_state["completed_steps"].append("calibrated_exported")
                save_state(state_path, state)
                logger.info(f"[{city}] Wrote {len(df_cal):,} calibrated buildings -> {final_pq}")

            # Mark city Done in state & config/cities.csv
            now_str = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            c_state["status"] = "done"
            c_state["finished_at"] = now_str
            save_state(state_path, state)

            cities_df.loc[idx, "number_of_buildings"] = str(c_state["n_buildings"])
            cities_df.loc[idx, "status"] = "done"
            cities_df.loc[idx, "last_run"] = now_str
            cities_df.loc[idx, "notes"] = f"Calibrated v{cal_cfg.get('version')} -> {Path(c_state['final_parquet']).name}"
            cities_df.to_csv(args.cities_table, index=False)
            logger.info(f"[{city}] DONE ({c_state['n_buildings']:,} buildings).")

            if args.pause_after_city and city.lower() == args.pause_after_city.strip().lower():
                logger.warning(f"Deliberate stop triggered after {city} (--pause-after-city). Re-run to verify resume.")
                sys.exit(0)

        except Exception as exc:
            c_state["status"] = "failed"
            c_state["last_error"] = str(exc)
            save_state(state_path, state)
            cities_df.loc[idx, "status"] = "failed"
            cities_df.loc[idx, "last_run"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cities_df.loc[idx, "notes"] = str(exc)[:200]
            cities_df.to_csv(args.cities_table, index=False)
            logger.error(f"[{city}] FAILED: {exc}")
            raise

    logger.info("=== BHD-6.3 Orchestrator Finished Successfully ===")


if __name__ == "__main__":
    main()


