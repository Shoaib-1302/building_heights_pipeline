"""Tagged OpenStreetMap buildings straight from the India .pbf (no osmium-tool needed).

  pip install osmium
  python osm_tagged_points.py C:/obh/osm/india-latest.osm.pbf
Writes tagged_buildings.csv (osm_id, lat, lon, levels, height_m, floors, floors_source).
Takes 10-30 minutes and several GB of memory. If memory is short, use a disk cache:
  --idx "sparse_file_array,C:/obh/osm/nodes.idx"
Credit: (c) OpenStreetMap contributors, ODbL.
"""
import argparse
import csv
import re

FT = 0.3048
COLUMNS = ["osm_id", "lat", "lon", "levels", "height_m", "floors", "floors_source"]


def parse_levels(tag):
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*", str(tag)) if tag is not None else None
    v = float(m.group(1).replace(",", ".")) if m else None
    return v if v and v > 0 else None


def parse_height(tag):
    if tag is None:
        return None
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(m|meters?|metres?|ft|feet|')?", str(tag).strip().lower().replace(",", "."))
    if not m:
        return None
    v = float(m.group(1)) * (FT if m.group(2) in ("ft", "feet", "'") else 1)
    return v if v > 0 else None


def to_floors(levels, height_m, metres_per_floor=3.15):
    if levels is not None:
        f, src = int(round(levels)), "levels"
    elif height_m is not None:
        f, src = int(round(height_m / metres_per_floor)), "height"
    else:
        return None, None
    return (f, src) if 1 <= f <= 60 else (None, None)


def way_row(osm_id, tags, coords):
    """One CSV row for a tagged building way, or None. coords = [(lon, lat), ...]."""
    if tags.get("building") in (None, "no") or not coords:
        return None
    levels = parse_levels(tags.get("building:levels"))
    height = parse_height(tags.get("height") or tags.get("building:height"))
    floors, src = to_floors(levels, height)
    if floors is None:
        return None
    lon = sum(c[0] for c in coords) / len(coords)
    lat = sum(c[1] for c in coords) / len(coords)
    return {"osm_id": f"w{osm_id}", "lat": round(lat, 6), "lon": round(lon, 6), "levels": levels,
            "height_m": height, "floors": floors, "floors_source": src}


def collect(pbf, idx="flex_mem", log=print):
    import osmium
    rows = []

    class Handler(osmium.SimpleHandler):
        def way(self, w):
            tags = w.tags
            if tags.get("building") is None:
                return
            if tags.get("building:levels") is None and tags.get("height") is None and tags.get("building:height") is None:
                return
            try:
                coords = [(n.lon, n.lat) for n in w.nodes if n.location.valid()]
            except Exception:           # a way with unknown node locations
                return
            row = way_row(w.id, tags, coords)
            if row:
                rows.append(row)
                if len(rows) % 50000 == 0:
                    log(f"  {len(rows):,} tagged buildings so far")

    Handler().apply_file(pbf, locations=True, idx=idx)
    return rows


def main():
    p = argparse.ArgumentParser()
    p.add_argument("pbf")
    p.add_argument("--out", default="tagged_buildings.csv")
    p.add_argument("--idx", default="flex_mem")
    a = p.parse_args()
    rows = collect(a.pbf, a.idx)
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows):,} tagged buildings -> {a.out}")


if __name__ == "__main__":
    main()
