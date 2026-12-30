"""Config loading with defaults, so a partial config.yaml still works."""
from __future__ import annotations

import copy
from dataclasses import dataclass
from pathlib import Path

import yaml

DEFAULTS = {
    "work_dir": "./obh_work",
    "raw_csv_dir": "./raw",
    "ingest": {
        "min_confidence": 0.70,
        "bbox": [68.0, 6.0, 97.5, 37.5],
        "country_boundary": None,
        "csv_block_mb": 64,
    },
    "grid": {"tile_deg": 0.25, "buffer_deg": 0.002},
    "earth_engine": {
        "project": None,
        "collection": "GOOGLE/Research/open-buildings-temporal/v1",
        "height_band": "building_height",
        "presence_band": "building_presence",
        "year": 2023,
        "presence_threshold": 0.5,
        "export_scale_m": 4,
        "mode": "drive",
        "drive_folder": "obh_height_rasters",
        "max_running_tasks": 250,
        "direct_subtiles": 4,
    },
    "raster_dir": None,
    "heights": {
        "floor_height_m": 3.2,
        "roof_allowance_m": 0.0,
        "max_plausible_height_m": 350,
        "keep_geometry": True,
        "workers": 3,
    },
    "aggregate": {
        "h3_resolutions": [7, 8],
        "min_buildings_per_cell": 5,
        "boundaries": [],
    },
}

# Height classes (metres). 15 m is the NBC 2016 high-rise threshold in India.
HEIGHT_CLASSES = [
    ("lt7m_G_G1", 0.0, 7.0),
    ("7_15m_G2_G4", 7.0, 15.0),
    ("15_30m_highrise", 15.0, 30.0),
    ("30_60m", 30.0, 60.0),
    ("gt60m", 60.0, float("inf")),
]


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


@dataclass
class Config:
    raw: dict
    path: Path | None = None

    def __getitem__(self, k):
        return self.raw[k]

    @property
    def work(self) -> Path:
        return Path(self.raw["work_dir"])

    @property
    def stage1_dir(self) -> Path:
        return self.work / "stage1_tiles"

    @property
    def stage3_dir(self) -> Path:
        return self.work / "stage3_buildings"

    @property
    def out_dir(self) -> Path:
        return self.work / "outputs"

    @property
    def raster_dir(self) -> Path:
        r = self.raw.get("raster_dir")
        return Path(r) if r else self.work / "rasters"

    @property
    def manifest_path(self) -> Path:
        return self.work / "manifest.sqlite"

    def ensure_dirs(self):
        for d in (self.work, self.stage1_dir, self.stage3_dir, self.out_dir, self.raster_dir):
            d.mkdir(parents=True, exist_ok=True)


def load_config(path: str | Path | None = None, overrides: dict | None = None) -> Config:
    raw = {}
    if path:
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
    merged = _merge(DEFAULTS, raw)
    if overrides:
        merged = _merge(merged, overrides)
    return Config(merged, Path(path) if path else None)
