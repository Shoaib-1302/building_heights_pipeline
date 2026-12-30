"""Open Buildings heights pipeline (obh).

Joins Google Open Buildings v3 footprints to Open Buildings 2.5D Temporal heights
and rolls them up to H3 cells and to any ward / locality boundary layer.

Stages:
  1 ingest     raw v3 CSVs   -> filtered, tiled Parquet
  2 ee-export  Earth Engine  -> one height GeoTIFF per tile
  3 extract    footprints x rasters -> per-building height, floors, class
  4 aggregate  buildings     -> H3 + ward/locality statistics
  5 qa         sanity report
"""
__version__ = "1.0.0"
