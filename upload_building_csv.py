"""Upload the building-height CSVs into each city's tier folder on Drive, under <city>/buildings.

Run from the pipeline folder (it uses upload_to_tiers.py from there):
  python upload_building_csv.py --folder-id <id>                 # preview
  python upload_building_csv.py --folder-id <id> --apply         # upload
Skips a file already on Drive with the same name and size, so it is safe to rerun.
"""
import argparse
from pathlib import Path

import yaml

import upload_to_tiers as u


def layer_to_city(registry):
    return {wl["name"]: city for city, v in registry.items() for wl in v.get("ward_layers", [])}


def csv_layer(filename):
    """jaipur_x_building_heights.csv or ..._part2.csv -> jaipur_x"""
    stem = Path(filename).stem
    if "_building_heights" not in stem:
        return None
    return stem.split("_building_heights")[0]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--folder-id", required=True)
    p.add_argument("--csv-dir", default="C:/obh/work/outputs/csv")
    p.add_argument("--cities-file", default="cities.yaml")
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()

    registry = yaml.safe_load(open(a.cities_file, encoding="utf-8"))
    registry = registry.get("cities", registry)
    owner = layer_to_city(registry)
    drive = u.connect()
    tier_full, tier_stripped = {}, {}
    for tier in u.children(drive, a.folder_id):
        if tier["mimeType"] == u.FOLDER and tier["name"].startswith("Tier "):
            for f in u.children(drive, tier["id"]):
                if f["mimeType"] == u.FOLDER:
                    entry = (f["id"], f"{tier['name']}/{f['name']}")
                    tier_full.setdefault(u.norm_full(f["name"]), []).append(entry)
                    tier_stripped.setdefault(u.norm(f["name"]), []).append(entry)

    done, problems, cache = 0, [], {}
    for f in sorted(Path(a.csv_dir).glob("*_building_heights*.csv")):
        layer = csv_layer(f.name)
        city = owner.get(layer)
        if city is None:
            problems.append(f"{f.name}: layer not in cities.yaml")
            continue
        matches = tier_full.get(u.norm_full(city)) or tier_stripped.get(u.norm(city), [])
        if len(matches) != 1:
            problems.append(f"{f.name}: found {len(matches)} tier folders for {city}, expected 1")
            continue
        dest, label = matches[0]
        print(f"{f.name} ({f.stat().st_size / 1e6:,.0f} MB) -> {label}/buildings")
        if not a.apply:
            continue
        if dest not in cache:
            cache[dest] = u.make_folder(drive, dest, "buildings")
        parent = cache[dest]
        same = [x for x in u.children(drive, parent) if x["name"] == f.name and int(x.get("size", -1)) == f.stat().st_size]
        if same:
            print("   already there, skipped")
            continue
        u.upload(drive, f, parent)
        done += 1
    if problems:
        print("\nNeeds attention:\n  " + "\n  ".join(problems))
    print(f"\nUploaded {done} file(s)." if a.apply else "\nPreview only. Add --apply to upload.")


if __name__ == "__main__":
    main()
