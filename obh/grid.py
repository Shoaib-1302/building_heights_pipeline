"""Regular lat/lon tiling. Tile ids look like 'T0312_0068' (x index, y index)."""
from __future__ import annotations

import math

import numpy as np

ORIGIN_LON = 60.0
ORIGIN_LAT = 0.0


def tile_index(lon, lat, tile_deg: float):
    """Vectorised: return integer (ix, iy) arrays for points."""
    ix = np.floor((np.asarray(lon, dtype="float64") - ORIGIN_LON) / tile_deg).astype("int32")
    iy = np.floor((np.asarray(lat, dtype="float64") - ORIGIN_LAT) / tile_deg).astype("int32")
    return ix, iy


def tile_id_from_index(ix: int, iy: int) -> str:
    return f"T{int(ix):04d}_{int(iy):04d}"


def tile_ids(lon, lat, tile_deg: float) -> np.ndarray:
    ix, iy = tile_index(lon, lat, tile_deg)
    return np.char.add(
        np.char.add("T", np.char.zfill(ix.astype(str), 4)),
        np.char.add("_", np.char.zfill(iy.astype(str), 4)),
    )


def parse_tile_id(tid: str):
    ix, iy = tid[1:].split("_")
    return int(ix), int(iy)


def tile_bounds(tid: str, tile_deg: float, buffer_deg: float = 0.0):
    """(lon_min, lat_min, lon_max, lat_max) of a tile, optionally buffered."""
    ix, iy = parse_tile_id(tid)
    x0 = ORIGIN_LON + ix * tile_deg
    y0 = ORIGIN_LAT + iy * tile_deg
    return (
        round(x0 - buffer_deg, 9),
        round(y0 - buffer_deg, 9),
        round(x0 + tile_deg + buffer_deg, 9),
        round(y0 + tile_deg + buffer_deg, 9),
    )


def pixel_size_deg(scale_m: float, lat: float = 0.0) -> float:
    """Degrees per pixel for a target ground size. Uses latitude-degree length
    (constant), so pixels are square in degrees and slightly narrower than
    scale_m east-west away from the equator: mild oversampling, never under."""
    return scale_m / 111_320.0


def raster_grid(tid: str, tile_deg: float, buffer_deg: float, scale_m: float):
    """Pixel grid for a tile: (crs_transform list, width, height)."""
    x0, y0, x1, y1 = tile_bounds(tid, tile_deg, buffer_deg)
    px = pixel_size_deg(scale_m)
    w = int(math.ceil((x1 - x0) / px))
    h = int(math.ceil((y1 - y0) / px))
    return [px, 0.0, x0, 0.0, -px, y1], w, h
