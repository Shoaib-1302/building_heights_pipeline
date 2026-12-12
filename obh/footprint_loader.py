from __future__ import annotations

import os
from pathlib import Path
from typing import Union

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely import wkt

SUPPORTED_EXTS = {".parquet", ".geoparquet", ".geojson", ".json", ".gpkg", ".shp", ".csv"}
TILE_DEG_5KM = 0.045  # ~5.0 km at 8°N–35°N


def load_city_table(table_path: Union[str, Path]) -> pd.DataFrame:
    """Load city lookup table with required columns: city_name, tier, state, path."""
    p = Path(table_path)
    if not p.exists():
        raise FileNotFoundError(f"City table not found: {p}")
    df = pd.read_csv(p)
    df.columns = [c.strip().lower() for c in df.columns]
    required = {"city_name", "tier", "state", "path"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"City table missing required columns: {sorted(missing)}")
    df["city_key"] = df["city_name"].astype(str).str.strip().str.lower()
    return df


def find_city_files(city_name: str, city_table: Union[pd.DataFrame, str, Path]) -> list[Path]:
    """Find a city's footprint files from the shared folder using the city table."""
    df = load_city_table(city_table) if not isinstance(city_table, pd.DataFrame) else city_table
    key = city_name.strip().lower()
    hits = df[df["city_key"] == key]
    if hits.empty:
        raise KeyError(f"City '{city_name}' not found in city table.")

    files: list[Path] = []
    for raw_path in hits["path"].dropna().unique():
        p = Path(str(raw_path).strip())
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS:
            files.append(p)
        elif p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and f.suffix.lower() in SUPPORTED_EXTS:
                    files.append(f)
        else:
            raise FileNotFoundError(f"Footprint path for '{city_name}' does not exist: {p}")

    if not files:
        raise FileNotFoundError(f"No supported footprint files found for '{city_name}'.")
    return files


def _read_single_file(path: Path) -> gpd.GeoDataFrame:
    ext = path.suffix.lower()
    if ext in {".parquet", ".geoparquet"}:
        try:
            gdf = gpd.read_parquet(path)
        except Exception:
            df = pd.read_parquet(path)
            geom_col = next((c for c in ["geometry", "wkt", "polygon"] if c in df.columns), None)
            if geom_col is None:
                raise ValueError(f"No geometry/WKT column in {path}")
            gdf = gpd.GeoDataFrame(df, geometry=gpd.GeoSeries.from_wkt(df[geom_col]), crs="EPSG:4326")
    elif ext == ".csv":
        df = pd.read_csv(path)
        geom_col = next((c for c in ["geometry", "wkt", "polygon"] if c in df.columns), None)
        if geom_col is None:
            raise ValueError(f"No geometry/WKT column in CSV {path}")
        gdf = gpd.GeoDataFrame(df, geometry=gpd.GeoSeries.from_wkt(df[geom_col]), crs="EPSG:4326")
    else:
        gdf = gpd.read_file(path)

    if gdf.crs is None:
        # Detect projected coordinates (meters) vs geographic degrees
        minx, miny, maxx, maxy = gdf.total_bounds
        if abs(minx) > 180 or abs(maxx) > 180 or abs(miny) > 90 or abs(maxy) > 90:
            raise ValueError(f"File {path} has projected coordinates without a defined CRS.")
        gdf = gdf.set_crs(epsg=4326)
    elif gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs(epsg=4326)

    return gdf


def load_and_normalize_footprints(files: list[Path]) -> gpd.GeoDataFrame:
    """Load one or more footprint files, convert to EPSG:4326, and standardize ID & centroids."""
    parts = [_read_single_file(f) for f in files]
    gdf = pd.concat(parts, ignore_index=True) if len(parts) > 1 else parts[0].copy()
    gdf = gpd.GeoDataFrame(gdf, geometry="geometry", crs="EPSG:4326")

    # Drop null/empty geometries and repair minor self-intersections
    gdf = gdf[gdf.geometry.notna() & (~gdf.geometry.is_empty)].copy()
    invalid = ~gdf.geometry.is_valid
    if invalid.any():
        gdf.loc[invalid, "geometry"] = gdf.loc[invalid, "geometry"].buffer(0)
        gdf = gdf[gdf.geometry.notna() & (~gdf.geometry.is_empty)].copy()

    # Ensure building_id column
    if "building_id" not in gdf.columns:
        if "bid" in gdf.columns:
            gdf["building_id"] = gdf["bid"].astype(str)
        elif "id" in gdf.columns:
            gdf["building_id"] = gdf["id"].astype(str)
        else:
            gdf["building_id"] = [f"bldg_{i:07d}" for i in range(len(gdf))]

    # Ensure lon / lat columns in EPSG:4326
    if "lon" not in gdf.columns or "lat" not in gdf.columns:
        # Compute centroids safely in metric projection then convert back
        cent = gdf.geometry.to_crs(epsg=3857).centroid.to_crs(epsg=4326)
        gdf["lon"] = cent.x
        gdf["lat"] = cent.y

    return gdf.reset_index(drop=True)


def tile_footprints_5km(gdf: gpd.GeoDataFrame, tile_deg: float = TILE_DEG_5KM) -> gpd.GeoDataFrame:
    """Assign each building to an ~5 km x 5 km grid tile (0.045 deg) and record tile_id."""
    out = gdf.copy()
    col_idx = np.floor((out["lon"].to_numpy() + 180.0) / tile_deg).astype(np.int64)
    row_idx = np.floor((out["lat"].to_numpy() + 90.0) / tile_deg).astype(np.int64)
    out["tile_id"] = [f"T5km_r{r:04d}_c{c:04d}" for r, c in zip(row_idx, col_idx)]
    return out


def load_city_tiled(
    city_name: str,
    city_table: Union[pd.DataFrame, str, Path],
    tile_deg: float = TILE_DEG_5KM,
) -> gpd.GeoDataFrame:
    """Lookup city in table, load & normalize to EPSG:4326, and assign ~5 km tile_id."""
    files = find_city_files(city_name, city_table)
    gdf = load_and_normalize_footprints(files)
    return tile_footprints_5km(gdf, tile_deg=tile_deg)