import geopandas as gpd
import pandas as pd
from shapely.geometry import box

from obh.footprint_loader import (
    find_city_files,
    load_city_tiled,
    tile_footprints_5km,
)


def _make_grid_city(origin_lon: float, origin_lat: float, nx: int, ny: int, step_deg: float, crs: str = "EPSG:4326"):
    polys = []
    bids = []
    idx = 0
    for ix in range(nx):
        for iy in range(ny):
            x0 = origin_lon + ix * step_deg
            y0 = origin_lat + iy * step_deg
            polys.append(box(x0, y0, x0 + 0.0001, y0 + 0.0001))
            bids.append(f"b_{idx}")
            idx += 1
    gdf = gpd.GeoDataFrame({"bid": bids}, geometry=polys, crs="EPSG:4326")
    if crs != "EPSG:4326":
        gdf = gdf.to_crs(crs)
    return gdf


def test_small_city_shimla_and_crs_conversion(tmp_path):
    # Small city (Shimla) stored in UTM Zone 43N (EPSG:32643) GeoJSON
    shimla_gdf = _make_grid_city(77.15, 31.09, nx=4, ny=4, step_deg=0.005, crs="EPSG:32643")
    shimla_path = tmp_path / "shimla_footprints.geojson"
    shimla_gdf.to_file(shimla_path, driver="GeoJSON")

    table_path = tmp_path / "cities_table.csv"
    pd.DataFrame([
        {"city_name": "Shimla", "tier": "Tier 2", "state": "Himachal Pradesh", "path": str(shimla_path)},
    ]).to_csv(table_path, index=False)

    files = find_city_files("shimla", table_path)
    assert files == [shimla_path]

    res = load_city_tiled("Shimla", table_path)
    assert res.crs.to_epsg() == 4326
    assert len(res) == 16
    assert "tile_id" in res.columns
    assert res["tile_id"].notna().all()
    assert res["lon"].between(77.0, 77.5).all()
    assert res["lat"].between(31.0, 31.3).all()


def test_large_city_mumbai_tiling_splits_into_multiple_5km_tiles(tmp_path):
    # Large city (Mumbai) spanning ~25 km x 35 km in Parquet
    mumbai_gdf = _make_grid_city(72.80, 18.90, nx=10, ny=12, step_deg=0.025, crs="EPSG:4326")
    mumbai_path = tmp_path / "mumbai_footprints.parquet"
    mumbai_gdf.to_parquet(mumbai_path, index=False)

    table_path = tmp_path / "cities_table.csv"
    pd.DataFrame([
        {"city_name": "Mumbai", "tier": "Tier 1", "state": "Maharashtra", "path": str(mumbai_path)},
    ]).to_csv(table_path, index=False)

    res = load_city_tiled("Mumbai", table_path)
    assert res.crs.to_epsg() == 4326
    assert len(res) == 120
    # 0.25 deg lon x 0.30 deg lat divided by 0.045 deg (~5 km) -> multiple distinct 5 km tiles
    assert res["tile_id"].nunique() >= 25
    assert res["tile_id"].str.startswith("T5km_").all()