"""Readable CSV copies of the per-building height files (with WKT polygon geometry).

  python export_building_csv.py --list
  python export_building_csv.py
  python export_building_csv.py chennai_adm3_areas_1

Writes C:/obh/work/outputs/csv/<layer>_building_heights.csv with WKT geometry included.
Files over 1,000,000 rows are split into _part1, _part2 ... so Excel can open them.
"""
import argparse
from pathlib import Path
import yaml

MAX_ROWS = 1_000_000


def plan_chunks(batch_len, used, max_rows):
    out, pos = [], 0
    while pos < batch_len:
        new = used >= max_rows
        if new:
            used = 0
        take = min(batch_len - pos, max_rows - used)
        out.append((take, new))
        pos += take
        used += take
    return out, used


def write_csv_parts(frames, stem, max_rows=MAX_ROWS):
    handle, parts, used, total = None, [], max_rows, 0
    try:
        for df in frames:
            pos = 0
            chunks, used = plan_chunks(len(df), used, max_rows)
            for take, new in chunks:
                if new or handle is None:
                    if handle:
                        handle.close()
                    path = Path(f"{stem}_part{len(parts) + 1}.csv")
                    parts.append(path)
                    handle = open(path, "w", newline="", encoding="utf-8")
                    header = True
                else:
                    header = False
                df.iloc[pos:pos + take].to_csv(handle, index=False, header=header)
                pos += take
                total += take
    finally:
        if handle:
            handle.close()
    if len(parts) == 1:
        final = Path(f"{stem}.csv")
        if final.exists():
            final.unlink()
        parts[0].rename(final)
        parts = [final]
    return parts, total


def frames_from_parquet(path, batch_size=200_000):
    import pyarrow.parquet as pq
    import shapely
    pf = pq.ParquetFile(path)
    cols = pf.schema_arrow.names
    geom_cols = [c for c in cols if c.lower() in {"geometry", "geom", "footprint", "footprint_geom"}]
    for batch in pf.iter_batches(batch_size=batch_size, columns=cols):
        df = batch.to_pandas()
        for gc in geom_cols:
            if len(df) and isinstance(df[gc].iloc[0], (bytes, bytearray, memoryview)):
                df[gc] = shapely.to_wkt(shapely.from_wkb(df[gc].to_numpy()), rounding_precision=7)
        if "geometry" in df.columns and "wkt" not in df.columns:
            df = df.rename(columns={"geometry": "wkt"})
        yield df


def main():
    p = argparse.ArgumentParser()
    p.add_argument("layers", nargs="*")
    p.add_argument("--cities-file", default="cities.yaml")
    p.add_argument("--outputs", default="C:/obh/work/outputs")
    p.add_argument("--list", action="store_true")
    a = p.parse_args()

    registry = yaml.safe_load(open(a.cities_file, encoding="utf-8"))
    registry = registry.get("cities", registry)
    layers = a.layers or [wl["name"] for v in registry.values() for wl in v.get("ward_layers", [])]
    out_dir = Path(a.outputs) / "csv"
    out_dir.mkdir(parents=True, exist_ok=True)
    missing = []
    for layer in layers:
        src = Path(a.outputs) / f"buildings_{layer}.parquet"
        if not src.exists():
            missing.append(layer)
            continue
        if a.list:
            import pyarrow.parquet as pq
            pf = pq.ParquetFile(src)
            print(f"{layer}: {pf.metadata.num_rows:,} rows, {src.stat().st_size / 1e6:,.0f} MB; columns: {pf.schema_arrow.names}")
            continue
        parts, total = write_csv_parts(frames_from_parquet(src), out_dir / f"{layer}_building_heights")
        print(f"{layer}: {total:,} buildings -> {len(parts)} file(s)")
    if missing:
        print("\nNo per-building file for:", ", ".join(missing))


if __name__ == "__main__":
    main()
