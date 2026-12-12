#!/usr/bin/env python
"""Run the pipeline for one or more cities from cities.yaml: height export, extract, ward/hexagon summaries, QA, ward report.
    python run_cities.py --dry-run all
    python run_cities.py surat patna
    python run_cities.py kochi --steps extract aggregate        # only some steps
Safe to re-run: finished tiles are skipped. It builds config_run.yaml (your config.yaml plus every ward layer in cities.yaml).
Run it in a plain PowerShell window with sleep turned off; each tile takes about a minute to download.
"""
import argparse, shutil, sqlite3, subprocess, sys, time
from datetime import datetime
from pathlib import Path
import yaml

STEPS = ["export", "extract", "aggregate", "qa", "report"]


def load(p):
    return yaml.safe_load(Path(p).read_text(encoding="utf-8"))


def merged_config(cfg_path, reg, out_path):
    cfg = load(cfg_path)
    bds = cfg.setdefault("aggregate", {}).setdefault("boundaries", [])
    have = {b["name"] for b in bds}
    for c in reg["cities"].values():
        for lay in c.get("ward_layers", []):
            f = Path(reg["paths"]["boundaries_dir"]) / lay["boundary_file"]
            if lay["name"] in have or not f.exists():
                continue
            spec = dict(name=lay["name"], path=str(f).replace("\\", "/"), id_field=lay.get("id_field", "ward_no"))
            if lay.get("name_field"):
                spec["name_field"] = lay["name_field"]
            if lay.get("extra_fields"):
                spec["extra_fields"] = lay["extra_fields"]
            bds.append(spec)
    Path(out_path).write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    return cfg


def tile_status(db, tiles):
    out = {}
    for t in tiles:
        r = db.execute("SELECT n_buildings, raster_status, extract_status FROM tiles WHERE tile_id=?", (t,)).fetchone()
        out[t] = r
    return out


def run(cmd, log):
    print("   $", " ".join(cmd), flush=True)
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    for line in p.stdout:
        print("   " + line.rstrip(), flush=True); log.write(line); log.flush()
    if p.wait() != 0:
        raise RuntimeError(f"command failed with exit code {p.returncode}: {' '.join(cmd)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cities", nargs="+")
    ap.add_argument("--registry", default="cities.yaml"); ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--steps", nargs="+", default=STEPS, choices=STEPS)
    ap.add_argument("--dry-run", action="store_true"); ap.add_argument("--yes", action="store_true")
    ap.add_argument("--min-free-gb", type=float, default=30)
    a = ap.parse_args()
    reg = load(a.registry)
    names = list(reg["cities"]) if a.cities == ["all"] else a.cities
    bad = [c for c in names if c not in reg["cities"]]
    if bad:
        raise SystemExit(f"Not in {a.registry}: {bad}")
    cfg_run = Path("config_run.yaml")
    cfg = merged_config(a.config, reg, cfg_run)
    work = Path(cfg["work_dir"])
    if not (work / "manifest.sqlite").exists():
        raise SystemExit(f"No manifest at {work / 'manifest.sqlite'}: run ingest first, or check work_dir in {a.config}.")
    db = sqlite3.connect(work / "manifest.sqlite")
    raw = Path(reg["paths"].get("raw_csv_dir", cfg.get("raw_csv_dir", "")))
    base = [sys.executable, "-m", "obh", "-c", str(cfg_run)]

    plan, todo_tiles = [], 0
    for c in names:
        spec = reg["cities"][c]
        tiles = spec.get("tiles", [])
        miss_csv = [t for t in spec.get("footprint_tokens", []) if not (raw / f"{t}_buildings.csv").exists() and not (raw / f"{t}_buildings.csv.gz").exists()]
        st = tile_status(db, tiles)
        no_b = [t for t, r in st.items() if not r or not r[0]]
        need_ex = [t for t, r in st.items() if r and r[0] and r[1] in ("pending", "failed")]
        need_xt = [t for t, r in st.items() if r and r[0] and r[2] != "done"]
        layers = [l["name"] for l in spec.get("ward_layers", []) if (Path(reg["paths"]["boundaries_dir"]) / l["boundary_file"]).exists()]
        print(f"\n== {c}: {len(tiles)} tiles | export needed {len(need_ex)} | extract needed {len(need_xt)} | ward layers ready: {layers or 'none'}")
        if miss_csv:
            print(f"   footprint CSV not found in {raw}: {miss_csv} -> ingest first, skipping {c}")
        if no_b:
            print(f"   tiles with no buildings in the manifest (not ingested or outside the data): {no_b}")
        plan.append((c, tiles, need_ex, need_xt, layers, bool(miss_csv)))
        todo_tiles += len(need_ex) if "export" in a.steps else 0
    free = shutil.disk_usage(work).free / 2**30
    print(f"\nTiles to download: {todo_tiles} (about {todo_tiles} minutes). Free disk space: {free:.0f} GB.")
    if a.dry_run:
        return
    if free < a.min_free_gb:
        raise SystemExit(f"Less than {a.min_free_gb:.0f} GB free; stopping.")
    if not a.yes and todo_tiles and input("Start the Earth Engine downloads now? Type yes: ").strip().lower() != "yes":
        return
    logdir = Path(work).parent / "logs"; logdir.mkdir(exist_ok=True, parents=True)
    log = open(logdir / f"run_cities_{datetime.now():%Y%m%d_%H%M}.log", "a", encoding="utf-8")
    for c, tiles, need_ex, need_xt, layers, skip in plan:
        if skip:
            continue
        print(f"\n######## {c}", flush=True)
        try:
            if "export" in a.steps and need_ex:
                run(base + ["ee-export", "--mode", "direct", "--tiles", *need_ex], log)
            if "extract" in a.steps and need_xt:
                run(base + ["extract", "--tiles", *need_xt], log)
            if "aggregate" in a.steps and layers:
                run(base + ["aggregate", "--levels", *layers, "--export-buildings"], log)
            if "qa" in a.steps:
                run(base + ["qa"], log)
            if "report" in a.steps:
                for l in layers:
                    run([sys.executable, "city_check.py", l, str(work / "outputs")], log)
        except RuntimeError as e:
            print(f"!! {c} stopped: {e}\n   Fix it and re-run the same command; finished work is skipped.", flush=True)
    print("\nDone. Publish with: python publish_to_drive.py --folder-id <id> --cities " + " ".join(names))


if __name__ == "__main__":
    main()
