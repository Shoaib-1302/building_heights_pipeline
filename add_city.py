#!/usr/bin/env python
"""Add a city: clean its ward file, work out its tiles and footprint CSV, and print (or write) the cities.yaml entry.

    python add_city.py surat --bbox 72.68 21.05 72.96 21.30                       # no ward file yet
    python add_city.py kochi --wards C:/obh/downloads/KCH_wards.geojson --id-field Ward_No --name-field Ward_Name \\
                       --body kmc --credit "Ward boundaries: <source>" --write cities.yaml
Any ward format geopandas can read works (GeoJSON, KML, GPKG, a .zip shapefile). Needs: pip install s2sphere (for the CSV lookup).
"""
import argparse, math, re, sys
from pathlib import Path
import yaml

GRID_ORIGIN_LON, GRID_TILE_DEG = 60.0, 0.25          # same grid as obh.grid (T<x>_<y>)


def tile_ids(bbox, margin=0.01):
    x0, y0, x1, y1 = bbox
    ix0, ix1 = math.floor((x0 - margin - GRID_ORIGIN_LON) / GRID_TILE_DEG), math.floor((x1 + margin - GRID_ORIGIN_LON) / GRID_TILE_DEG)
    iy0, iy1 = math.floor((y0 - margin) / GRID_TILE_DEG), math.floor((y1 + margin) / GRID_TILE_DEG)
    return [f"T{i:04d}_{j:04d}" for i in range(ix0, ix1 + 1) for j in range(iy0, iy1 + 1)]


def s2_tokens(bbox):
    try:
        import numpy as np
        import s2sphere as s2
    except ImportError:
        return None
    x0, y0, x1, y1 = bbox
    return sorted({s2.CellId.from_lat_lng(s2.LatLng.from_degrees(float(y), float(x))).parent(4).to_token()
                   for x in np.linspace(x0, x1, 40) for y in np.linspace(y0, y1, 40)})


def clean_wards(path, id_field=None, name_field=None, id_regex=None, number_wards=False):
    import geopandas as gpd
    import pandas as pd
    g = gpd.read_file(path)
    if g.crs is None:
        print("WARNING: no CRS in the file, assuming WGS84 (EPSG:4326)")
        g = g.set_crs(4326)
    g = g.to_crs(4326)
    n0 = len(g)
    g = g[g.geometry.notna() & ~g.geometry.is_empty].copy()
    g["geometry"] = g.geometry.make_valid()
    cols = [c for c in g.columns if c != "geometry"]
    if not id_field and number_wards:
        print("WARNING: numbering wards 1..n in file order; these are not official ward numbers")
        g["_id"] = range(1, len(g) + 1)
    elif not id_field:
        cand = [c for c in cols if g[c].notna().all() and g[c].astype(str).is_unique]
        digits = lambda c: g[c].astype(str).str.strip().str.fullmatch(r"\d+").all()
        wardlike = [c for c in cand if re.search("ward", c, re.I) and digits(c)]
        if len(wardlike) == 1:
            print(f"Using '{wardlike[0]}' as the ward id (override with --id-field).")
            g["_id"] = g[wardlike[0]]
        else:
            print("Cannot tell which column is the ward number. Unique, complete columns and sample values:")
            for c in cand:
                print(f"   {c:<22} {g[c].astype(str).head(6).tolist()}")
            raise SystemExit("Choose the real ward number column with --id-field <column> (not a row counter like objectid), "
                             "or add --number-wards to number them 1..n in file order.")
        if False:
            pass
    else:
        if id_field not in g.columns:
            raise SystemExit(f"--id-field '{id_field}' not in the file. Columns: {cols}")
        g["_id"] = g[id_field]
    if id_regex:
        g["_id"] = g["_id"].astype(str).str.extract(id_regex)[0]
    bad = g["_id"].isna() | g["_id"].astype(str).str.strip().isin(["", "nan", "None"])
    if bad.any():
        print(f"Dropping {int(bad.sum())} feature(s) with no ward id (unlabelled polygons)")
        g = g[~bad]
    ids = g["_id"].astype(str).str.strip()
    g["ward_no"] = ids.astype(int) if ids.str.fullmatch(r"\d+").all() else ids
    dup = g[g["ward_no"].duplicated(keep=False)]
    if len(dup):
        raise SystemExit(f"Ward ids are not unique, e.g. {dup['ward_no'].unique()[:8].tolist()}. Choose another --id-field or use --id-regex.")
    out = g[["ward_no"]].copy()
    if name_field:
        if name_field not in g.columns:
            raise SystemExit(f"--name-field '{name_field}' not in the file. Columns: {cols}")
        out["ward_name"] = g[name_field].astype(str).str.strip().values
        if g[name_field].isna().all() or out["ward_name"].isin(["None", "nan", ""]).all():
            print(f"WARNING: '{name_field}' is empty in every row; pick another --name-field")
    out = gpd.GeoDataFrame(out, geometry=g.geometry.values, crs=4326).sort_values("ward_no")
    print(f"{n0} features read, {len(out)} wards kept")
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("city")
    ap.add_argument("--wards", help="ward boundary file")
    ap.add_argument("--id-field"); ap.add_argument("--name-field"); ap.add_argument("--id-regex")
    ap.add_argument("--number-wards", action="store_true", help="no ward number column: number the wards 1..n in file order")
    ap.add_argument("--body", default="mc", help="short name of the civic body in the layer name, e.g. bbmp, smc")
    ap.add_argument("--credit", default="Ward boundaries: (add source and licence)")
    ap.add_argument("--bbox", nargs=4, type=float, metavar=("LON_MIN", "LAT_MIN", "LON_MAX", "LAT_MAX"))
    ap.add_argument("--notes", default="")
    ap.add_argument("--boundaries-dir", default="C:/obh/boundaries")
    ap.add_argument("--raw-dir", default="C:/obh/raw")
    ap.add_argument("--write", metavar="cities.yaml", help="append the entry to this registry")
    ap.add_argument("--replace", action="store_true", help="with --write: replace the city's existing entry (e.g. one that only had a bbox)")
    a = ap.parse_args()
    city = re.sub(r"[^a-z0-9]+", "_", a.city.lower()).strip("_")

    layer = None
    if a.wards:
        w = clean_wards(a.wards, a.id_field, a.name_field, a.id_regex, a.number_wards)
        bbox = [float(v) for v in w.total_bounds]
        layer = f"{city}_{a.body}_wards_{len(w)}"
        dest = Path(a.boundaries_dir) / f"{layer}.geojson"
        dest.parent.mkdir(parents=True, exist_ok=True)
        w.to_file(dest, driver="GeoJSON")
        print(f"wrote {dest}")
    elif a.bbox:
        bbox = a.bbox
    else:
        raise SystemExit("Give --wards FILE or --bbox LON_MIN LAT_MIN LON_MAX LAT_MAX")

    tiles = tile_ids(bbox)
    toks = s2_tokens(bbox)
    print(f"\ntiles ({len(tiles)}): {' '.join(tiles)}")
    if toks is None:
        print("footprint CSV: install s2sphere to look it up (pip install s2sphere)")
        toks = []
    else:
        for t in toks:
            f = next((Path(a.raw_dir) / n for n in (f"{t}_buildings.csv", f"{t}_buildings.csv.gz") if (Path(a.raw_dir) / n).exists()), None)
            print(f"footprint CSV: {t}_buildings.csv  {'(found, %.1f GB)' % (f.stat().st_size / 2**30) if f else '(NOT in ' + a.raw_dir + ')'}")

    if not toks and a.write and Path(a.write).exists():
        old = (yaml.safe_load(Path(a.write).read_text(encoding="utf-8")) or {}).get("cities", {}).get(city, {})
        toks = [str(t).lower() for t in old.get("footprint_tokens", [])]
        if toks:
            print(f"(kept the existing footprint_tokens {toks}; install s2sphere to re-check them)")
    lines = [f"  {city}:", f"    footprint_tokens: [{', '.join(chr(34) + t + chr(34) for t in toks)}]",
             f"    tiles: [{', '.join(tiles)}]"]
    if a.notes:
        lines.append(f"    notes: \"{a.notes}\"")
    if layer:
        lines += ["    ward_layers:", f"      - name: {layer}", f"        boundary_file: {layer}.geojson",
                  "        id_field: ward_no"] + (["        name_field: ward_name"] if a.name_field else []) + \
                 [f"        credit: \"{a.credit}\""]
    else:
        lines += ["    bbox: [" + ", ".join(f"{v:.4f}" for v in bbox) + "]", "    ward_layers: []   # add once a ward file is found"]
    block = "\n".join(lines) + "\n"
    print("\n--- cities.yaml entry ---\n" + block)
    if a.write:
        reg = Path(a.write)
        txt = reg.read_text(encoding="utf-8")
        exists = city in (yaml.safe_load(txt) or {}).get("cities", {})
        if exists and not a.replace:
            raise SystemExit(f"'{city}' is already in {a.write}. Add --replace to overwrite its entry.")
        if exists:
            lines = txt.split("\n")
            i0 = next(i for i, l in enumerate(lines) if l.rstrip() == f"  {city}:")
            i1 = next((i for i in range(i0 + 1, len(lines)) if re.match(r"^  \S", lines[i])), len(lines))
            while i1 > i0 + 1 and not lines[i1 - 1].strip():
                i1 -= 1
            lines[i0:i1] = block.rstrip("\n").split("\n")
            reg.write_text("\n".join(lines), encoding="utf-8")
            print(f"replaced the {city} entry in {a.write}")
        else:
            reg.write_text(txt.rstrip("\n") + "\n\n" + block, encoding="utf-8")
            print(f"appended to {a.write}")
    print(f"Run it:  python run_cities.py {city}")


if __name__ == "__main__":
    main()