"""Calibration basis for every city: its own points, or a pooled group, or none.

  python calibration_status.py
Reads known_buildings_all_cities.csv (column city) and cities.yaml. Writes calibration_status.csv.
Groups are a judgement call (edit GROUPS below). A pool is only offered if it holds 100+ points.
"""
import argparse
import csv
from collections import Counter

import yaml

GROUPS = {
    "northeast": "guwahati silchar dibrugarh jorhat dimapur mokokchung imphal shillong aizawl agartala itanagar "
                 "tawang ukhrul champhai cherrapunji udaipur_tripura gangtok namchi",
    "hill_towns": "shimla mandi dalhousie pahalgam almora leh munnar kodaikanal matheran dehradun srinagar roorkee",
    "north_central_plains": "gaya buxar hajipur patna varanasi lucknow kanpur etawah kasganj mathura agra pehowa rohtak "
                            "gurugram faridabad delhi datia gwalior gumla deoghar ranchi jamshedpur dhanbad ujjain "
                            "indore bhopal jabalpur bhilai raipur bilaspur dantewada bathinda ludhiana amritsar "
                            "jalandhar kapurthala chandigarh bikaner jodhpur kota jaipur banswara udaipur",
    "south_deccan": "hyderabad warangal nizamabad bhongir chilakaluripet rajahmundry vijayawada guntur visakhapatnam "
                    "bengaluru mysuru hubballi udupi coimbatore salem erode madurai chennai kochi kozhikode thrissur "
                    "kollam thiruvananthapuram gokarna",
    "west_india": "mumbai pune nashik nagpur aurangabad ratnagiri panaji margao ahmedabad gandhinagar vadodara surat "
                  "rajkot bhavnagar dwarka",
    "east_india": "kolkata bhubaneswar cuttack rourkela konark siliguri asansol kalyani bhadreswar port_blair",
}
GROUP_OF = {c: g for g, names in GROUPS.items() for c in names.split()}
OWN_OK, OWN_LOW, POOL_MIN = 30, 10, 100


def basis_table(city_names, counts):
    pools = Counter()
    for c, n in counts.items():
        if c in GROUP_OF:
            pools[GROUP_OF[c]] += n
    rows = []
    for c in city_names:
        n, g = counts.get(c, 0), GROUP_OF.get(c)
        if n >= OWN_OK:
            basis = "city"
        elif n >= OWN_LOW:
            basis = "city-low"
        elif g and pools[g] >= POOL_MIN:
            basis = f"pooled:{g}"
        else:
            basis = "none"
        top = max((v for k, v in counts.items() if GROUP_OF.get(k) == g), default=0) if g else 0
        rows.append({"city": c, "points": n, "group": g or "", "basis": basis,
                     "pool_points": pools[g] if g else 0,
                     "pool_top_city_share": round(top / pools[g], 2) if g and pools[g] else ""})
    return rows


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cities-file", default="cities.yaml")
    p.add_argument("--csv", default="known_buildings_all_cities.csv")
    a = p.parse_args()
    registry = yaml.safe_load(open(a.cities_file, encoding="utf-8"))
    registry = registry.get("cities", registry)
    with open(a.csv, newline="", encoding="utf-8") as f:
        counts = Counter(r["city"] for r in csv.DictReader(f))
    rows = basis_table(list(registry), counts)
    with open("calibration_status.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    c = Counter(r["basis"].split(":")[0] for r in rows)
    print("basis:", dict(c))
    print("ungrouped:", " ".join(r["city"] for r in rows if not r["group"]) or "none")
    print("\npools (points, share held by biggest city):")
    for g in GROUPS:
        r = next((r for r in rows if r["group"] == g), None)
        if r:
            print(f"  {g:<22} {r['pool_points']:>6} points, top city {r['pool_top_city_share']}")
    print("\nno basis:", " ".join(r["city"] for r in rows if r["basis"] == "none") or "none")


if __name__ == "__main__":
    main()
