"""Command line: python -m obh <command> --config config.yaml"""
from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import load_config


def main(argv=None):
    p = argparse.ArgumentParser(prog="obh", description="Open Buildings -> observed building heights (India)")
    p.add_argument("--config", "-c", default="config.yaml")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("ingest", help="stage 1: raw CSVs -> tiled parquet")
    s.add_argument("--only", nargs="*", help="S2 tokens to process, e.g. 3a1 3a3")
    s.add_argument("--force", action="store_true", help="re-ingest files already marked done")

    s = sub.add_parser("ee-smoke", help="check Earth Engine access + dataset at a point")
    s.add_argument("--lat", type=float, default=17.4435)   # HITEC City, Hyderabad
    s.add_argument("--lon", type=float, default=78.3772)
    s.add_argument("--radius", type=float, default=600)
    s.add_argument("--no-download", action="store_true")

    s = sub.add_parser("ee-export", help="stage 2: height rasters from Earth Engine")
    s.add_argument("--mode", choices=["drive", "direct"], help="override config earth_engine.mode")
    s.add_argument("--tiles", nargs="*")
    s.add_argument("--limit", type=int)
    s.add_argument("--watch", action="store_true", help="drive mode: keep submitting waves until all done")

    sub.add_parser("rasters-scan", help="mark tiles whose GeoTIFFs are now in raster_dir")

    s = sub.add_parser("extract", help="stage 3: per-building heights")
    s.add_argument("--tiles", nargs="*")
    s.add_argument("--force", action="store_true")
    s.add_argument("--workers", type=int)

    s = sub.add_parser("aggregate", help="stage 4: H3 + boundary roll-ups")
    s.add_argument("--levels", nargs="*", help="e.g. h3_r8 hyderabad_ghmc_wards")
    s.add_argument("--export-buildings", action="store_true", help="also write per-building file per boundary layer")
    s.add_argument("--no-gpkg", action="store_true")

    sub.add_parser("qa", help="stage 5: QA report")

    s = sub.add_parser("calibrate", help="compare against buildings with known floor counts")
    s.add_argument("known_csv")
    s.add_argument("--search-m", type=float, default=15)

    sub.add_parser("status", help="progress summary")

    s = sub.add_parser("tiles-for-bbox", help="list tile ids covering a bbox (for city pilots)")
    s.add_argument("bbox", nargs=4, type=float, metavar=("LON0", "LAT0", "LON1", "LAT1"))

    s = sub.add_parser("mock-rasters", help="TEST ONLY: synthetic height rasters")
    s.add_argument("--split", type=int, default=1)

    a = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if a.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    cfg = load_config(a.config)
    cfg.ensure_dirs()

    if a.cmd == "ingest":
        from . import ingest
        ingest.run(cfg, a.only, a.force)
    elif a.cmd == "ee-smoke":
        from . import ee_heights
        ee_heights.smoke_test(cfg, a.lat, a.lon, a.radius, not a.no_download)
    elif a.cmd == "ee-export":
        from . import ee_heights
        mode = a.mode or cfg["earth_engine"]["mode"]
        if mode == "direct":
            ee_heights.run_direct(cfg, a.tiles, a.limit)
        else:
            ee_heights.run_drive(cfg, a.tiles, a.watch)
    elif a.cmd == "rasters-scan":
        from . import ee_heights
        ee_heights.scan_rasters(cfg)
    elif a.cmd == "extract":
        from . import extract
        extract.run(cfg, a.tiles, a.force, a.workers)
    elif a.cmd == "aggregate":
        from . import aggregate
        aggregate.run(cfg, a.levels, a.export_buildings, not a.no_gpkg)
    elif a.cmd == "qa":
        from . import qa
        qa.report(cfg)
    elif a.cmd == "calibrate":
        from . import qa
        qa.calibrate(cfg, a.known_csv, a.search_m)
    elif a.cmd == "status":
        from .manifest import Manifest
        print(json.dumps(Manifest(cfg.manifest_path).summary(), indent=2))
    elif a.cmd == "tiles-for-bbox":
        from .manifest import Manifest
        from .grid import tile_index, tile_id_from_index
        x0, y0, x1, y1 = a.bbox
        t = cfg["grid"]["tile_deg"]
        (ix0, ix1), (iy0, iy1) = tile_index([x0, x1], [y0, y1], t)
        ids = [tile_id_from_index(i, j) for i in range(ix0, ix1 + 1) for j in range(iy0, iy1 + 1)]
        have = {r["tile_id"] for r in Manifest(cfg.manifest_path).tiles("n_buildings>0")}
        print(" ".join(i for i in ids if i in have) if have else " ".join(ids))
    elif a.cmd == "mock-rasters":
        from .mock import make_mock_rasters
        make_mock_rasters(cfg, a.split)
    return 0


if __name__ == "__main__":
    sys.exit(main())
