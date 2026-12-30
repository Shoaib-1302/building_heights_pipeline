"""Which cities have no (or too few) calibration buildings?

  python calibration_gaps.py
Compares cities.yaml with known_buildings_122_cities.csv (name = <city>:<osm id>).
"""
import argparse
import csv
from collections import Counter

import yaml


def city_key(city):
    """The collector names rows by the first word of the boundary file, so port_blair -> port."""
    return city.split("_")[0].lower()


def gap_table(city_names, csv_names, thin=10):
    counts = Counter(n.split(":")[0].lower() for n in csv_names)
    rows = [{"city": c, "key": city_key(c), "rows": counts.get(city_key(c), 0)} for c in city_names]
    return rows, [r for r in rows if r["rows"] == 0], [r for r in rows if 0 < r["rows"] < thin]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cities-file", default="cities.yaml")
    p.add_argument("--csv", default="known_buildings_122_cities.csv")
    p.add_argument("--thin", type=int, default=10)
    a = p.parse_args()
    registry = yaml.safe_load(open(a.cities_file, encoding="utf-8"))
    registry = registry.get("cities", registry)
    with open(a.csv, newline="", encoding="utf-8") as f:
        names = [r["name"] for r in csv.DictReader(f)]
    rows, none, thin = gap_table(list(registry), names, a.thin)
    print(f"{len(rows)} cities; {len(none)} with no rows; {len(thin)} with fewer than {a.thin}")
    print("\nNo rows:\n  " + " ".join(r["city"] for r in none))
    print(f"\nFewer than {a.thin}:\n  " + " ".join(f"{r['city']}({r['rows']})" for r in thin))
    with open("calibration_gaps.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["city", "key", "rows"])
        w.writeheader()
        w.writerows(rows)
    print("\nAll counts in calibration_gaps.csv (note: cities sharing a first word, like the two Udaipurs, share a count)")


if __name__ == "__main__":
    main()
