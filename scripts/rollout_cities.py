import argparse
import csv
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
import yaml

TASK_CODE = "BHD-6.7"
CITIES_YAML = Path("cities.yaml")
BOUNDARY_GEOJSON = Path(r"C:\Users\shoai\Downloads\INDIA_DISTRICTS.geojson")
RAW_CSV_DIR = Path(r"C:\obh\raw")
OUTPUT_ROOT = Path(r"C:\obh\work\outputs\BHD-6.7_District-wise-building")
RAW_OUTPUTS_DIR = Path(r"C:\obh\work\outputs")
TRACKER_CSV = Path(r".\bhd_6_7_progress.csv")
DISTRICTS_CSV = Path(r".\india_districts_789.csv")

PILOT_COMPLETED_STATES = {
    "Maharashtra",
    "Rajasthan",
    "Himachal Pradesh",
    "Tamil Nadu",
}

REMAINING_STATES = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh",
    "Goa", "Gujarat", "Haryana", "Jharkhand", "Karnataka", "Kerala",
    "Madhya Pradesh", "Manipur", "Meghalaya", "Mizoram", "Nagaland",
    "Odisha", "Punjab", "Sikkim", "Telangana", "Tripura", "Uttar Pradesh",
    "Uttarakhand", "West Bengal", "Andaman and Nicobar Islands", "Chandigarh",
    "Dadra and Nagar Haveli and Daman and Diu", "Jammu and Kashmir",
    "Ladakh", "Lakshadweep", "Delhi", "Puducherry",
]


def load_configured_cities() -> dict[str, dict]:
    if not CITIES_YAML.exists():
        return {}
    data = yaml.safe_load(CITIES_YAML.read_text(encoding="utf-8")) or {}
    return {
        str(k).strip().lower(): (v or {})
        for k, v in (data.get("cities") or {}).items()
    }


def load_completed(csv_path: Path) -> set[tuple[str, str]]:
    done = set()
    if not csv_path.exists():
        return done
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("status") == "Completed":
                done.add((row["state"].strip(), row["district"].strip()))
    return done


def append_log(csv_path: Path, state: str, district: str, status: str, file_count: int, note: str = ""):
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    write_header = not csv_path.exists()
    with csv_path.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=["timestamp", "state", "district", "status", "file_count", "note"]
        )
        if write_header:
            writer.writeheader()
        writer.writerow({
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "state": state,
            "district": district,
            "status": status,
            "file_count": file_count,
            "note": note,
        })


def split_tokens_or_tiles(raw_val: str) -> list[str]:
    if not raw_val:
        return []
    for sep in ["|", ";", " "]:
        if sep in raw_val:
            return [x.strip() for x in raw_val.split(sep) if x.strip()]
    return [raw_val.strip()]


def run_cmd(cmd: list[str]) -> tuple[bool, str]:
    print(f"      CMD: {' '.join(cmd)}")
    res = subprocess.run(cmd, check=False)
    if res.returncode != 0:
        return False, f"Exit code {res.returncode} from {' '.join(cmd[:3])}"
    return True, "OK"


def run_pipeline_for_district(
    row: dict,
    dist_dir: Path,
    configured_cities: dict[str, dict],
    workers: int = 2,
    export_buildings: bool = False,
) -> tuple[bool, str]:
    dist_dir.mkdir(parents=True, exist_ok=True)
    district = row["district"].strip()
    key = district.lower().replace(" ", "_")

    tokens = split_tokens_or_tiles(row.get("tokens", ""))
    tiles = split_tokens_or_tiles(row.get("tiles", ""))
    boundary_layer = (row.get("boundary_layer") or "").strip()

    match_cfg = configured_cities.get(key) or configured_cities.get(district.lower())
    if match_cfg:
        if not tokens:
            tokens = [str(t).strip() for t in (match_cfg.get("footprint_tokens") or []) if str(t).strip()]
        if not tiles:
            tiles = [str(t).strip() for t in (match_cfg.get("tiles") or []) if str(t).strip()]
        if not boundary_layer:
            layers = match_cfg.get("ward_layers") or []
            if layers and isinstance(layers[0], dict) and layers[0].get("name"):
                boundary_layer = str(layers[0]["name"]).strip()

    if not tokens and not tiles:
        return False, f"No tokens/tiles mapped for '{district}' (boundary: {BOUNDARY_GEOJSON})"

    if tokens and RAW_CSV_DIR.exists() and not any(RAW_CSV_DIR.glob("*")):
        return False, f"No raw files found in {RAW_CSV_DIR}"

    if tokens:
        ok, err = run_cmd(["python", "-m", "obh", "ingest", "--only", *tokens])
        if not ok:
            return False, err

    extract_cmd = ["python", "-m", "obh", "extract", "--workers", str(workers)]
    if tiles:
        extract_cmd += ["--tiles", *tiles]
    ok, err = run_cmd(extract_cmd)
    if not ok:
        return False, err

    agg_cmd = ["python", "-m", "obh", "aggregate"]
    levels = ["h3_r8"] + ([boundary_layer] if boundary_layer else [])
    agg_cmd += ["--levels", *levels]
    if export_buildings:
        agg_cmd.append("--export-buildings")
    ok, err = run_cmd(agg_cmd)
    if not ok:
        return False, err

    ok, err = run_cmd(["python", "-m", "obh", "qa"])
    if not ok:
        return False, err

    copied = 0
    if RAW_OUTPUTS_DIR.exists():
        search_terms = [key, district.lower()] + [t.lower() for t in tokens] + [t.lower() for t in tiles]
        for p in RAW_OUTPUTS_DIR.rglob("*"):
            if p.is_file() and p.stat().st_size > 0 and OUTPUT_ROOT not in p.parents:
                name_l = p.name.lower()
                if any(term and term in name_l for term in search_terms):
                    dest = dist_dir / p.name
                    if not dest.exists():
                        shutil.copy2(p, dest)
                        copied += 1

    return True, f"OK (copied {copied} file(s))"


def count_valid_files(dist_dir: Path) -> int:
    if not dist_dir.exists():
        return 0
    return sum(1 for p in dist_dir.iterdir() if p.is_file() and p.stat().st_size > 0)


def main():
    parser = argparse.ArgumentParser(description="BHD-6.7 all-districts runner using obh CLI")
    parser.add_argument("--state", type=str, help="Run a single state (optional)")
    parser.add_argument("--all-states", action="store_true", help="Include pilot states too (all 36 states/UTs)")
    parser.add_argument("--workers", type=int, default=2, help="Workers for obh extract")
    parser.add_argument("--export-buildings", action="store_true", help="Pass --export-buildings to obh aggregate")
    parser.add_argument("--list-states", action="store_true", help="Print remaining states and exit")
    args = parser.parse_args()

    if args.list_states:
        for idx, st in enumerate(REMAINING_STATES, 1):
            print(f"{idx:2d}. {st}")
        return

    if not DISTRICTS_CSV.exists():
        raise FileNotFoundError(f"Missing {DISTRICTS_CSV}. Expected columns: state,district,tokens,tiles,boundary_layer,bbox")

    configured_cities = load_configured_cities()
    skip_states = set() if args.all_states else {s.lower() for s in PILOT_COMPLETED_STATES}

    by_state: dict[str, list[dict]] = {}
    with DISTRICTS_CSV.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            st = (row.get("state") or "").strip()
            dist = (row.get("district") or "").strip()
            if st and dist and st.lower() not in skip_states:
                by_state.setdefault(st, []).append(row)

    completed = load_completed(TRACKER_CSV)
    target_states = [k for k in by_state.keys() if k.lower() == args.state.strip().lower()] if args.state else list(by_state.keys())

    for st in target_states:
        rows = by_state.get(st, [])
        print(f"\n=== {st} ({len(rows)} districts) ===")
        for row in rows:
            dist = row["district"].strip()
            if (st, dist) in completed:
                print(f"  [SKIP] {dist} (already Completed)")
                continue
            dist_dir = OUTPUT_ROOT / st / dist
            append_log(TRACKER_CSV, st, dist, "In process", 0)
            ok, msg = run_pipeline_for_district(
                row,
                dist_dir,
                configured_cities,
                workers=args.workers,
                export_buildings=args.export_buildings,
            )
            n_files = count_valid_files(dist_dir)
            if ok and n_files > 0:
                append_log(TRACKER_CSV, st, dist, "Completed", n_files, msg)
                completed.add((st, dist))
                print(f"  [DONE] {dist} ({n_files} file(s)) - {msg}")
            else:
                reason = msg if not ok else "No output file generated"
                append_log(TRACKER_CSV, st, dist, "In process", n_files, reason)
                print(f"  [FAIL] {dist} -> {reason}")


if __name__ == "__main__":
    main()
