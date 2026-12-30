import h3
import numpy as np

from obh.extract import height_class, per_building_stats
from obh.grid import parse_tile_id, raster_grid, tile_bounds, tile_ids
from obh.h3fast import cell_resolution, cell_to_parent


def test_tile_ids_roundtrip_and_bounds():
    lon = np.array([78.3772, 72.8777, 88.3639])
    lat = np.array([17.4435, 19.0760, 22.5726])
    ids = tile_ids(lon, lat, 0.25)
    for tid, x, y in zip(ids, lon, lat):
        x0, y0, x1, y1 = tile_bounds(tid, 0.25)
        assert x0 <= x < x1 and y0 <= y < y1
        assert tid == "T%04d_%04d" % parse_tile_id(tid)


def test_raster_grid_covers_buffered_tile():
    tr, w, h = raster_grid("T0073_0069", 0.25, 0.002, 4)
    x0, y0, x1, y1 = tile_bounds("T0073_0069", 0.25, 0.002)
    assert tr[2] == x0 and tr[5] == y1
    assert tr[2] + w * tr[0] >= x1 - 1e-12
    assert tr[5] + h * tr[4] <= y0 + 1e-12
    assert 6900 < w < 7100  # ~4 m pixels over 0.254 deg


def test_h3_parent_matches_library():
    rng = np.random.default_rng(0)
    lat = rng.uniform(6, 37, 2000)
    lon = rng.uniform(68, 97, 2000)
    cells = np.array([h3.str_to_int(h3.latlng_to_cell(a, b, 9)) for a, b in zip(lat, lon)], dtype=np.uint64)
    for res in (8, 7, 5):
        fast = cell_to_parent(cells, res)
        ref = np.array([h3.str_to_int(h3.cell_to_parent(h3.int_to_str(int(c)), res)) for c in cells], dtype=np.uint64)
        assert (fast == ref).all()
        assert (cell_resolution(fast) == res).all()


def test_per_building_stats_median_max_frac():
    labels = np.array([[1, 1, 1, 0], [2, 2, 0, 3], [2, 2, 0, 0]])
    vals = np.array([[30, 10, 20, 99], [0, 50, 77, 0], [70, 60, 0, 0]], dtype=np.uint16)
    st = per_building_stats(labels, vals, 4)
    assert st["med_dm"][0] == 20 and st["max_dm"][0] == 30          # odd count
    assert st["med_dm"][1] == 60 and st["max_dm"][1] == 70          # 50,60,70 (zero ignored)
    assert np.isclose(st["frac"][1], 0.75)
    assert np.isnan(st["med_dm"][2]) and st["n_px"][2] == 1        # pixel but no height
    assert np.isnan(st["med_dm"][3]) and st["n_px"][3] == 0        # no pixel at all
    labels2 = np.array([[1, 1]]); vals2 = np.array([[10, 20]], dtype=np.uint16)
    assert per_building_stats(labels2, vals2, 1)["med_dm"][0] == 15  # even count


def test_height_classes_boundaries():
    c = height_class(np.array([0.5, 6.99, 7.0, 14.99, 15.0, 30.0, 60.0, np.nan]))
    assert list(c) == ["lt7m_G_G1", "lt7m_G_G1", "7_15m_G2_G4", "7_15m_G2_G4", "15_30m_highrise",
                       "30_60m", "gt60m", None]
