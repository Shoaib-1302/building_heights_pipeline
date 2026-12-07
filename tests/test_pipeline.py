"""End-to-end tests: real Open Buildings rows (371 sample) + synthetic data,
with mock height rasters standing in for Earth Engine."""

import json

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

from obh import aggregate, extract, ingest, qa
from obh.config import load_config
from obh.manifest import Manifest
from obh.mock import make_mock_rasters, true_floors, true_height_dm

from conftest import synthetic_csv, write_config


def _stage3(cfg):
    return pd.concat(
        pd.read_parquet(f)
        for f in cfg.stage3_dir.glob("*.parquet")
    )


@pytest.mark.parametrize("split", [1, 2])
def test_real_sample_end_to_end(tmp_path, real_raw, split):
    cfg = load_config(write_config(tmp_path, real_raw))
    cfg.ensure_dirs()

    ingest.run(cfg)
    make_mock_rasters(cfg, split=split)
    extract.run(cfg)

    d = _stage3(cfg)

    # Match the default ingestion confidence and bounding-box filters.
    raw = pd.read_csv(real_raw / "371_buildings.csv")

    min_confidence = 0.70
    lon0, lat0, lon1, lat1 = 68.0, 6.0, 97.5, 37.5

    keep = raw[
        (raw["confidence"] >= min_confidence)
        & raw["longitude"].between(lon0, lon1)
        & raw["latitude"].between(lat0, lat1)
    ]

    assert len(d) == keep["geometry"].nunique()
    assert d.bid.is_unique and d.wkt.is_unique

    truth = true_height_dm(d.bid.values, d.area_m2.values) / 10
    poly = (d.height_source == "polygon").values

    assert poly.mean() > 0.95
    assert np.allclose(d.height_m.values[poly], truth[poly])

    tf = true_floors(d.bid.values, d.area_m2.values)
    assert (d.floors_est.values[poly] == tf[poly]).all()

    res = aggregate.run(cfg, gpkg=True)

    for k in ("h3_r7", "h3_r8"):
        assert res[k].n_buildings.sum() == len(d)
        assert res[k].n_with_height.sum() == d.height_m.notna().sum()
        assert (cfg.out_dir / f"{k}.gpkg").exists()

    js = qa.report(cfg)
    assert js["problem_tiles"] == 0


def test_ingest_is_resumable_and_idempotent(tmp_path, real_raw):
    cfg = load_config(write_config(tmp_path, real_raw))
    cfg.ensure_dirs()

    c1 = ingest.run(cfg)
    files1 = sorted(
        p.name for p in cfg.stage1_dir.rglob("*.parquet")
    )

    # Simulate a crash half-way through: status back to running + a stray file.
    man = Manifest(cfg.manifest_path)
    man.csv_start("371", "x")

    stray = cfg.stage1_dir / "tile=T0149_0115" / "371_99999.parquet"
    stray.write_bytes(b"junk")

    c2 = ingest.run(cfg)

    assert c1 == c2
    assert sorted(
        p.name for p in cfg.stage1_dir.rglob("*.parquet")
    ) == files1

    c3 = ingest.run(cfg)
    assert c3 == c1


def test_country_boundary_and_confidence_filter(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()

    pts = [
        (78.40, 17.40),
        (78.45, 17.42),
        (85.30, 27.70),
    ]

    synthetic_csv(raw / "3a1_buildings.csv", pts)
    synthetic_csv(
        raw / "3a3_buildings.csv",
        [(78.41, 17.41)],
        conf=0.66,
    )

    india = tmp_path / "india.geojson"

    gpd.GeoDataFrame(
        geometry=[box(68, 6, 84, 30)],
        crs=4326,
    ).to_file(india)

    cfg = load_config(
        write_config(
            tmp_path,
            raw,
            ingest={"country_boundary": str(india)},
        )
    )

    cfg.ensure_dirs()
    counts = ingest.run(cfg)

    assert sum(counts.values()) == 2


def test_ward_rollup_exact(tmp_path):
    """Three square 'wards'; buildings with designed heights; stats must match."""
    raw = tmp_path / "raw"
    raw.mkdir()

    rng = np.random.default_rng(1)
    centres = []

    wards = {
        "W1": (78.40, 17.40),
        "W2": (78.43, 17.40),
        "W3": (78.46, 17.40),
    }

    for _, (x, y) in wards.items():
        for i in range(40):
            centres.append(
                (
                    x + 0.002 + (i % 8) * 0.0015,
                    y + 0.002 + (i // 8) * 0.0015,
                )
            )

    synthetic_csv(
        raw / "3a1_buildings.csv",
        centres,
        side_m=20,
    )

    wpath = tmp_path / "wards.geojson"

    gpd.GeoDataFrame(
        {
            "ward_no": list(wards),
            "zone": ["A", "A", "B"],
        },
        geometry=[
            box(x, y, x + 0.015, y + 0.012)
            for x, y in wards.values()
        ],
        crs=4326,
    ).to_file(wpath)

    cfg = load_config(
        write_config(
            tmp_path,
            raw,
            aggregate={
                "h3_resolutions": [8],
                "min_buildings_per_cell": 5,
                "boundaries": [
                    {
                        "name": "test_wards",
                        "path": str(wpath),
                        "id_field": "ward_no",
                        "extra_fields": ["zone"],
                    }
                ],
            },
        )
    )

    cfg.ensure_dirs()

    ingest.run(cfg)
    make_mock_rasters(cfg)
    extract.run(cfg)

    res = aggregate.run(cfg, export_buildings=True)

    w = res["test_wards"].set_index("unit_id")

    assert w.n_buildings.tolist() == [40, 40, 40]

    b = pd.read_parquet(
        cfg.out_dir / "buildings_test_wards.parquet"
    )

    assert len(b) == 120
    assert set(b.test_wards_id) == set(wards)

    for wid in wards:
        sub = b[b.test_wards_id == wid]

        assert w.loc[wid, "height_median_m"] == pytest.approx(
            sub.height_m.median()
        )

        assert w.loc[wid, "height_max_m"] == pytest.approx(
            sub.height_m.max()
        )

        assert w.loc[wid, "floors_max"] == sub.floors_est.max()

        assert w.loc[wid, "footprint_m2"] == pytest.approx(
            sub.area_m2.sum(),
            rel=1e-5,
        )

        far = (
            sub.area_m2 * sub.floors_est
        ).sum() / w.loc[wid, "area_m2"]

        assert w.loc[wid, "observed_far"] == pytest.approx(
            far,
            abs=6e-4,
        )

    assert (cfg.out_dir / "test_wards.gpkg").exists()
    assert w.loc["W3", "zone"] == "B"


def test_calibration(tmp_path):
    raw = tmp_path / "raw"
    raw.mkdir()

    centres = [
        (78.40 + i * 0.001, 17.40)
        for i in range(10)
    ]

    synthetic_csv(
        raw / "3a1_buildings.csv",
        centres,
        side_m=20,
    )

    cfg = load_config(write_config(tmp_path, raw))
    cfg.ensure_dirs()

    ingest.run(cfg)
    make_mock_rasters(cfg)
    extract.run(cfg)

    d = _stage3(cfg).sort_values("lon")

    known = tmp_path / "known.csv"

    pd.DataFrame(
        {
            "name": [f"b{i}" for i in range(10)],
            "lat": d.lat.values + 0.00002,
            "lon": d.lon.values,
            "floors": d.floors_est.values.astype(int),
        }
    ).to_csv(known, index=False)

    qa.calibrate(cfg, str(known))

    s = json.loads(
        (cfg.out_dir / "calibration_summary.json").read_text()
    )

    assert s["n_matched_with_height"] == 10
    assert s["floors_mae"] == 0
    assert 3.2 <= s["best_fit_floor_height_m"] <= 3.7
