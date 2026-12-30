"""Earth Engine stage tested against a fake `ee` module: checks request grids,
sub-tile coverage, wave submission and state tracking. The real EE expression
was verified separately in the Code Editor (see README, 'Verified live')."""
import io
import types

import numpy as np
import pandas as pd
import rasterio
from rasterio.transform import Affine

from obh import ee_heights, extract, ingest
from obh.config import load_config
from obh.grid import raster_grid
from obh.manifest import Manifest

from conftest import synthetic_csv, write_config


class FakeImage:
    def __getattr__(self, name):          # every chained image op returns itself
        return lambda *a, **k: self


def fake_ee(state):
    ee = types.SimpleNamespace()
    ee.Initialize = lambda project=None: None
    ee.Authenticate = lambda: None

    class Coll(FakeImage):
        def size(self):
            return types.SimpleNamespace(getInfo=lambda: 1)

    ee.ImageCollection = lambda cid: Coll()
    ee.Date = lambda *a: FakeImage()
    ee.Filter = types.SimpleNamespace(eq=lambda *a: None)
    ee.Geometry = types.SimpleNamespace(Rectangle=lambda *a: ("rect", a))

    def compute_pixels(req):
        g = req["grid"]
        w, h = g["dimensions"]["width"], g["dimensions"]["height"]
        a = g["affineTransform"]
        tr = Affine(a["scaleX"], 0, a["translateX"], 0, a["scaleY"], a["translateY"])
        state["requests"].append((w, h, a["translateX"], a["translateY"]))
        # constant 123 dm everywhere -> every building gets 12.3 m
        buf = io.BytesIO()
        with rasterio.open(buf, "w", driver="GTiff", width=w, height=h, count=1, dtype="uint16",
                           crs="EPSG:4326", transform=tr) as dst:
            dst.write(np.full((h, w), 123, dtype="uint16"), 1)
        return buf.getvalue()

    class Task:
        n = 0

        def __init__(self, **kw):
            Task.n += 1
            self.id = f"task{Task.n}"
            self.kw = kw

        def start(self):
            self.kw["_id"] = self.id
            state["submitted"].append(self.kw)
            state["ops"][self.id] = "RUNNING"

    ee.data = types.SimpleNamespace(
        computePixels=compute_pixels,
        listOperations=lambda: [{"name": f"projects/p/operations/{i}", "metadata": {"description": "obh_x", "state": s}}
                                for i, s in state["ops"].items()])
    ee.batch = types.SimpleNamespace(Export=types.SimpleNamespace(image=types.SimpleNamespace(
        toDrive=lambda **kw: Task(**kw))))
    return ee


def _setup(tmp_path, monkeypatch, n_tiles=3, **ee_cfg):
    raw = tmp_path / "raw"; raw.mkdir()
    pts = [(78.30 + 0.25 * i + 0.01 * j, 17.40) for i in range(n_tiles) for j in range(5)]
    synthetic_csv(raw / "3a1_buildings.csv", pts)
    cfg = load_config(write_config(tmp_path, raw, earth_engine={"project": "p", **ee_cfg}))
    cfg.ensure_dirs()
    ingest.run(cfg)
    state = {"requests": [], "submitted": [], "ops": {}}
    monkeypatch.setattr(ee_heights, "init_ee", lambda cfg: fake_ee(state))
    return cfg, state


def test_direct_mode_subtiles_cover_tile_and_extract(tmp_path, monkeypatch):
    cfg, state = _setup(tmp_path, monkeypatch, n_tiles=1, direct_subtiles=3)
    ee_heights.run_direct(cfg)
    tid = Manifest(cfg.manifest_path).tiles("n_buildings>0")[0]["tile_id"]
    tr, W, H = raster_grid(tid, 0.25, 0.002, 4)
    assert len(state["requests"]) == 9
    assert sum(w for w, h, x, y in state["requests"][:3]) == W     # columns add up exactly
    assert sum(h for w, h, x, y in state["requests"][::3]) == H    # rows add up exactly
    assert state["requests"][0][2] == tr[2] and state["requests"][0][3] == tr[5]
    assert Manifest(cfg.manifest_path).tiles()[0]["raster_status"] == "local"
    ee_heights.run_direct(cfg)                                        # resumable: nothing re-requested
    assert len(state["requests"]) == 9
    extract.run(cfg)
    d = pd.read_parquet(next(cfg.stage3_dir.glob("*.parquet")))
    assert (d.height_m == 12.3).all() and (d.floors_est == 4).all()


def test_drive_mode_waves_and_states(tmp_path, monkeypatch):
    cfg, state = _setup(tmp_path, monkeypatch, n_tiles=3, max_running_tasks=2)
    ee_heights.run_drive(cfg)
    assert len(state["submitted"]) == 2                               # wave limit respected
    kw = state["submitted"][0]
    assert kw["crs"] == "EPSG:4326" and kw["maxPixels"] >= 1e9 and kw["fileNamePrefix"].startswith("T")
    ee_heights.run_drive(cfg)
    assert len(state["submitted"]) == 2                               # slots still full
    for k in state["ops"]:
        state["ops"][k] = "SUCCEEDED"
    ee_heights.run_drive(cfg)
    assert len(state["submitted"]) == 3
    state["ops"][state["submitted"][2]["_id"]] = "FAILED"
    ee_heights.refresh_drive_states(fake_ee(state), Manifest(cfg.manifest_path))
    st = {t["tile_id"]: t["raster_status"] for t in Manifest(cfg.manifest_path).tiles()}
    assert sorted(st.values()) == ["exported", "exported", "failed"]
    # simulate Drive sync of the two exported tiles, then scan
    for t, s in st.items():
        if s == "exported":
            (cfg.raster_dir / f"{t}.tif").write_bytes(b"x")
    ee_heights.scan_rasters(cfg)
    st = sorted(t["raster_status"] for t in Manifest(cfg.manifest_path).tiles())
    assert st == ["failed", "local", "local"]
    # the failed tile is retried with a new task; the old FAILED op must not override it
    ee_heights.run_drive(cfg)
    assert len(state["submitted"]) == 4
    ee_heights.refresh_drive_states(fake_ee(state), Manifest(cfg.manifest_path))
    assert sorted(t["raster_status"] for t in Manifest(cfg.manifest_path).tiles()) == ["local", "local", "submitted"]
