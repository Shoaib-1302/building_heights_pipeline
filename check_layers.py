"""Spot boundaries that are wrong for their city: too big, or no buildings.

  python check_layers.py
Reads cities.yaml, each layer's boundary file and its summary CSV. Writes layer_check.csv
and prints the layers that need a look (area over 1000 km2, no buildings, or none at all).
"""
import argparse
import csv
from pathlib import Path

import yaml


def flags(area_km2, n_buildings):
    out = []
    if not n_buildings:
        out.append("NO BUILDINGS")
    if area_km2 is None:
        out.append("no boundary file")
    elif area_km2 > 1000:
        out.append("boundary over 1000 km2 (district?)")
    return "; ".join(out)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cities-file", default="cities.yaml")
    p.add_argument("--boundaries", default="C:/obh/boundaries")
    p.add_argument("--outputs", default="C:/obh/work/outputs")
    a = p.parse_args()
    import geopandas as gpd
    import pandas as pd

    registry = yaml.safe_load(open(a.cities_file, encoding="utf-8"))
    registry = registry.get("cities", registry)
    rows = []
    for city, v in registry.items():
        for wl in v.get("ward_layers", []):
            layer, bfile = wl["name"], Path(a.boundaries) / wl["boundary_file"]
            area = None
            if bfile.exists():
                g = gpd.read_file(bfile)
                g = g.to_crs(4326) if g.crs else g.set_crs(4326)
                area = round(g.to_crs(g.estimate_utm_crs()).area.sum() / 1e6, 1)
            summ = Path(a.outputs) / f"{layer}.csv"
            n = int(pd.read_csv(summ)["n_buildings"].sum()) if summ.exists() else 0
            rows.append({"city": city, "layer": layer, "area_km2": area, "buildings": n,
                         "per_km2": round(n / area) if area else None, "flag": flags(area, n)})
    with open("layer_check.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    bad = [r for r in rows if r["flag"]]
    print(f"{len(rows)} layers checked, {len(bad)} flagged")
    for r in sorted(bad, key=lambda r: -(r["area_km2"] or 0)):
        print(f"  {r['city']:<22} {r['area_km2']!s:>9} km2 {r['buildings']:>10,} buildings  {r['flag']}")
    print("\nLargest 15 boundaries:")
    for r in sorted(rows, key=lambda r: -(r["area_km2"] or 0))[:15]:
        print(f"  {r['city']:<22} {r['area_km2']!s:>9} km2 {r['buildings']:>10,} buildings")


if __name__ == "__main__":
    main()
