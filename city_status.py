"""Where is every city? Reads cities.yaml and the output folders, optionally checks a master list.

  python city_status.py                                   # cities in cities.yaml
  python city_status.py --master Tier1.csv Tier2.csv ...  # also find cities missing from cities.yaml
The master files are the tracker sheet tabs saved as CSV (a column headed City is used).
Writes city_status.csv and prints ready-to-paste commands for what is left.
"""
import argparse
import csv
import re
from pathlib import Path

import yaml


def slugify(name):
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def read_master_cities(path):
    """City names from a sheet exported as CSV. Title rows above the header are skipped."""
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    for i, row in enumerate(rows):
        cells = [c.strip().lower() for c in row]
        if "city" in cells:
            col = cells.index("city")
            return [r[col].strip() for r in rows[i + 1:] if len(r) > col and r[col].strip()]
    return []


def status_rows(registry, outputs, master=None):
    outputs = Path(outputs)
    rows, seen = [], set()
    for city, v in registry.items():
        layers = [wl["name"] for wl in v.get("ward_layers", [])]
        ran = [l for l in layers if (outputs / f"buildings_{l}.parquet").exists()]
        csvs = [l for l in layers if list((outputs / "csv").glob(f"{l}_building_heights*.csv"))]
        if not layers:
            state = "no layer in cities.yaml"
        elif not ran:
            state = "not run yet"
        elif len(csvs) < len(ran):
            state = "run, CSV not exported"
        else:
            state = "run, CSV exported"
        rows.append({"city": city, "in_cities_yaml": "yes", "layers": " ".join(layers), "state": state})
        seen.add(slugify(city))
    for name in (master or []):
        if slugify(name) not in seen:
            rows.append({"city": slugify(name), "in_cities_yaml": "NO", "layers": "", "state": "not configured"})
            seen.add(slugify(name))
    return rows


def batches(items, n=6):
    return [items[i:i + n] for i in range(0, len(items), n)]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cities-file", default="cities.yaml")
    p.add_argument("--outputs", default="C:/obh/work/outputs")
    p.add_argument("--master", nargs="*", default=[])
    a = p.parse_args()
    registry = yaml.safe_load(open(a.cities_file, encoding="utf-8"))
    registry = registry.get("cities", registry)
    master = [c for f in a.master for c in read_master_cities(f)]
    rows = status_rows(registry, a.outputs, master)
    with open("city_status.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["city", "in_cities_yaml", "layers", "state"])
        w.writeheader()
        w.writerows(rows)
    counts = {}
    for r in rows:
        counts[r["state"]] = counts.get(r["state"], 0) + 1
    if master:
        print(f"Master list: {len(set(slugify(c) for c in master))} cities")
    for k, v in sorted(counts.items()):
        print(f"  {v:4d}  {k}")
    todo = [r["city"] for r in rows if r["state"] == "not run yet"]
    if todo:
        print("\nConfigured but not run. Dry run first, then run (type yes):")
        for b in batches(todo):
            print("  python run_cities.py --dry-run " + " ".join(b))
            print("  python run_cities.py " + " ".join(b))
    new = [r["city"] for r in rows if r["state"] == "not configured"]
    if new:
        print("\nNot in cities.yaml yet (needs a boundary first):\n  " + " ".join(new))
    print("\nFull table written to city_status.csv")


if __name__ == "__main__":
    main()
