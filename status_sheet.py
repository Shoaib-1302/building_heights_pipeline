"""One row per city for the status sheet (paste status_sheet.csv into Google Sheets).

  python city_status.py; python check_layers.py; python calibration_status.py   # refresh inputs
  python status_sheet.py
Inputs (any missing one is skipped): C:/obh/work/orchestrator_state.json, city_status.csv,
layer_check.csv, calibration_status.csv. Output: status_sheet.csv
A city's error column is filled only when its status is not done; a leftover last_error on a
done city goes to warning.
"""
import csv
import json
from pathlib import Path


def boundary_type(layer):
    l = (layer or "").lower()
    if "extent_boundary" in l:
        return "approximate built-up extent"
    if "adm3_areas" in l:
        return "ADM3 area (not wards)"
    if "ulb_boundary" in l or l.endswith("_wards_1"):
        return "single city boundary"
    if "_wards_" in l:
        return "wards"
    return "check"


def read_rows(path, key="city"):
    p = Path(path)
    if not p.exists():
        return {}
    with open(p, newline="", encoding="utf-8") as f:
        return {r[key]: r for r in csv.DictReader(f)}


def build(state, status, layers, calib):
    rows = []
    for city in sorted(set(status) | set(state)):
        s = state.get(city, {})
        st = status.get(city, {})
        lc = layers.get(city, {})
        layer = lc.get("layer") or (st.get("layers", "").split() or [""])[0]
        run_state = s.get("status") or st.get("state", "not configured")
        err = s.get("last_error", "") if run_state not in ("done", "run, CSV exported", "run, CSV not exported") else ""
        warn = s.get("last_error", "") if err == "" else ""
        rows.append({
            "city": city, "status": run_state,
            "steps_done": " ".join(s.get("completed_steps", [])),
            "buildings": s.get("n_buildings") or lc.get("buildings", ""),
            "finished_at": s.get("finished_at", ""),
            "error": err, "warning": warn,
            "layer": layer, "boundary_type": boundary_type(layer),
            "area_km2": lc.get("area_km2", ""), "layer_flag": lc.get("flag", ""),
            "calibration_basis": calib.get(city, {}).get("basis", ""),
            "calibration_points": calib.get(city, {}).get("points", ""),
        })
    return rows


def main():
    sp = Path("C:/obh/work/orchestrator_state.json")
    state = json.loads(sp.read_text(encoding="utf-8")).get("cities", {}) if sp.exists() else {}
    rows = build(state, read_rows("city_status.csv"), read_rows("layer_check.csv"), read_rows("calibration_status.csv"))
    with open("status_sheet.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} cities -> status_sheet.csv")
    for k in ("done", "run, CSV exported", "run, CSV not exported", "not run yet", "not configured"):
        n = sum(1 for r in rows if r["status"] == k)
        if n:
            print(f"  {n:4d}  {k}")
    print("  with a real error:", sum(1 for r in rows if r["error"]), "| flagged layers:", sum(1 for r in rows if r["layer_flag"]))


if __name__ == "__main__":
    main()
