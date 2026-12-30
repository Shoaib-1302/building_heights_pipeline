import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DATA = Path(__file__).parent / "data"


def square_wkt(lon, lat, side_m):
    d = side_m / 2 / 111_320.0
    dx = d / np.cos(np.radians(lat))
    pts = [(lon - dx, lat - d), (lon + dx, lat - d), (lon + dx, lat + d), (lon - dx, lat + d), (lon - dx, lat - d)]
    return "POLYGON((" + ", ".join(f"{x:.9f} {y:.9f}" for x, y in pts) + "))"


def synthetic_csv(path: Path, centres, side_m=12.0, conf=0.9):
    rows = []
    for lon, lat in centres:
        rows.append({"latitude": lat, "longitude": lon, "area_in_meters": side_m * side_m,
                     "confidence": conf, "geometry": square_wkt(lon, lat, side_m), "full_plus_code": "X"})
    pd.DataFrame(rows).to_csv(path, index=False)


def write_config(tmp: Path, raw_dir: Path, **extra) -> Path:
    cfg = {"work_dir": str(tmp / "work"), "raw_csv_dir": str(raw_dir), "heights": {"workers": 1}}
    for k, v in extra.items():
        cfg[k] = v
    p = tmp / "config.yaml"
    p.write_text(yaml.safe_dump(cfg))
    return p


@pytest.fixture
def real_raw(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()
    (raw / "371_buildings.csv").write_bytes((DATA / "371_buildings.csv").read_bytes())
    return raw
