"""TEST ONLY: fake height rasters on the exact export grid, so stages 3-5 can be
tested without Earth Engine. Each building gets a known height derived from its
id; extraction must recover it."""
from __future__ import annotations

import numpy as np
import pyarrow.parquet as pq

from .config import Config
from .grid import raster_grid
from .manifest import Manifest


def true_floors(bid: np.ndarray, area: np.ndarray) -> np.ndarray:
    big = area >= 200
    return np.where(big, 1 + (bid % 15), 1 + (bid % 3)).astype(np.int64)


def true_height_dm(bid, area, floor_h=3.2):
    return np.round((true_floors(bid, area) * floor_h + 0.4) * 10).astype(np.uint16)


def make_mock_rasters(cfg: Config, split: int = 1) -> dict:
    import rasterio
    import rasterio.features
    import shapely
    from rasterio.transform import Affine

    man = Manifest(cfg.manifest_path)
    g, e = cfg["grid"], cfg["earth_engine"]
    cfg.raster_dir.mkdir(parents=True, exist_ok=True)
    truth = {}
    for t in man.tiles("n_buildings>0"):
        tid = t["tile_id"]
        tbl = pq.read_table(cfg.stage1_dir / f"tile={tid}", columns=["bid", "area_m2", "wkt"]).sort_by("bid")
        _, first = np.unique(tbl.column("wkt").to_numpy(zero_copy_only=False), return_index=True)
        tbl = tbl.take(np.sort(first))  # same de-duplication as extract
        bid = tbl.column("bid").to_numpy()
        area = tbl.column("area_m2").to_numpy()
        hdm = true_height_dm(bid, area)
        truth.update(dict(zip(bid.tolist(), (hdm / 10.0).tolist())))
        geoms = shapely.from_wkt(tbl.column("wkt").to_numpy(zero_copy_only=False))
        tr, W, H = raster_grid(tid, g["tile_deg"], g["buffer_deg"], e["export_scale_m"])
        arr = rasterio.features.rasterize(zip(geoms, hdm.tolist()), out_shape=(H, W),
                                          transform=Affine(tr[0], 0, tr[2], 0, tr[4], tr[5]),
                                          fill=0, dtype="uint16")
        px = tr[0]
        rs = np.linspace(0, H, split + 1).round().astype(int)
        cs = np.linspace(0, W, split + 1).round().astype(int)
        for i in range(split):
            for j in range(split):
                sub = arr[rs[i]:rs[i + 1], cs[j]:cs[j + 1]]
                st = Affine(px, 0, tr[2] + cs[j] * px, 0, -px, tr[5] - rs[i] * px)
                name = f"{tid}.tif" if split == 1 else f"{tid}_s{i}{j}.tif"
                with rasterio.open(cfg.raster_dir / name, "w", driver="GTiff", height=sub.shape[0],
                                   width=sub.shape[1], count=1, dtype="uint16", crs="EPSG:4326",
                                   transform=st, nodata=0, compress="deflate") as dst:
                    dst.write(sub, 1)
        man.set_tile(tid, raster_status="local")
    return truth
