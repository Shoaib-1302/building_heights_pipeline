
# Open Buildings → observed building heights (India)

**Owner:** Shoaib (runs it) · **Built by:** Shreyas · **Version:** 1.1.0, Dec 2026

This pipeline gives every building footprint in India an observed height and an estimated floor count. It then rolls those values up to H3 hexagons and to any ward or locality boundary you supply.

## Read this first: what this is and isn't

| It IS | It is NOT |
|---|---|
| Observed height of what is already built (satellite-derived, 2023) | The **approved / permissible** height or FAR. No Google dataset has that |
| Estimated floors = height ÷ 3.2 m (calibrated on the pilot) | A surveyed floor count |
| Per-ward "de-facto ceiling": P90/P99 floors, % high-rise, observed FAR | A legal limit. Use it as evidence of what gets built and approved in practice |

Regulatory limits (state building rules, master-plan zoning, airport NOCs) need a separate source. The outputs are keyed by ward and H3 cell, so a rules table can be joined on later.

## Data sources

1. **Footprints:** Google Open Buildings **v3** CSVs, one file per S2 cell (`3a1_buildings.csv`, ...). There are 21 files, about 160 GB, in the team Drive folder "Extracted files". Columns: `latitude, longitude, area_in_meters, confidence, geometry (WKT), full_plus_code`. **These files have no height column.**
2. **Heights:** Google **Open Buildings 2.5D Temporal** on Earth Engine, `GOOGLE/Research/open-buildings-temporal/v1`. Bands are `building_height` (m), `building_presence` and `building_fractional_count`. There is one image per year for 2016–2023. It is stored at 0.5 m, with an effective resolution of about 4 m.
3. **Licences:** the Open Buildings data is CC BY 4.0 / ODbL, so outputs must credit "Google Open Buildings". **Earth Engine's free tier is non-commercial only.** AGT is a company, so check that the EE Cloud project is registered for commercial use before the all-India run.

## How it works

```text
21 CSVs ──▶ [1 ingest] ──▶ tiled Parquet (0.25° tiles, India only, conf ≥ 0.70, H3 r9)
│
Earth Engine ──▶ [2 ee-export / direct] ──▶ one 4 m height GeoTIFF per tile (uint16 decimetres)
│
[3 extract] footprints × raster ─▶ per-building height, floors, class
│
[4 aggregate] ──▶ H3 r7/r8 + every ward/locality layer in config
│
[5 qa] + [calibrate] ──▶ QA report, accuracy vs known buildings
```

* Every stage is **resumable** and tracked in `work_dir/manifest.sqlite`. If it crashes or the laptop sleeps, run the same command again. Finished work is skipped, and a half-finished CSV is cleaned up and redone.
* Building ids (`bid`) are stable across re-runs: S2 token × raw row number.
* **Duplicates:** the raw CSVs contain exact duplicate footprints. File 371 had about 7% duplicates, and in some areas every building appeared twice. Stage 3 removes them, and the QA report shows how many.
* **Per-building height:** the median of the 4 m pixels whose centres fall inside the footprint. Max and mean are kept as well. Footprints smaller than one pixel use the pixel under their centroid. `height_source` records which method was used.

## Machine you need

* Windows with Miniconda/Anaconda, 16 GB RAM (8 GB works with `workers: 1`).
* **Disk:** about 250 GB free on a fast local or external SSD:
  * 160 GB for raw CSVs. You can delete each one once `obh status` shows it done, or stream them one at a time.
  * About 50 GB for stage 1.
  * About 30–40 GB for rasters.
  * About 50 GB for stage 3.
* A Google account with Earth Engine access and a Cloud project id.
* For `drive` batch exports: either Google Drive for Desktop or `download_rasters.py` (Drive API fetcher) with ~40 GB Drive space.

## One-time setup

Full step-by-step instructions are in **SHOAIB_RUNBOOK.md**. Short version (Anaconda Prompt / PowerShell):

```bat
cd C:\AGT_MAPS\Site_Suitability_Analysis\building_heights_pipeline
conda env create -f environment.yml
conda activate obh
python -m pytest -q tests
earthengine authenticate
copy config.example.yaml config_run.yaml
notepad config_run.yaml
python -m obh -c config_run.yaml ee-smoke
```

`pytest` must say `13 passed`. In `config_run.yaml`, edit the paths and `earth_engine.project`.

`ee-smoke` should print 3 bands, `year_filter_used: filterDate`, and HITEC City heights of roughly p50 20 m, p90 44 m and max 88 m. It also writes `rasters/_smoke_test.tif`. Open it in QGIS over satellite imagery; the towers should light up.

Download the 21 CSVs from Drive into `raw_csv_dir`. Set `ingest.country_boundary` to the official India outline (GeoJSON/GPKG/SHP). Without it, the bbox also keeps parts of Nepal, Bangladesh, Pakistan, Bhutan, Myanmar, China and Sri Lanka.

## Step 1: pilot city (Hyderabad), about 1 day

```bat
python -m obh -c config_run.yaml ingest
python -m obh -c config_run.yaml tiles-for-bbox 78.24 17.29 78.62 17.56
python -m obh -c config_run.yaml ee-export --mode direct --tiles T0072_0069 T0072_0070 T0073_0069 T0073_0070 T0074_0069 T0074_0070
python -m obh -c config_run.yaml extract --tiles T0072_0069 T0072_0070 T0073_0069 T0073_0070 T0074_0069 T0074_0070
python -m obh -c config_run.yaml aggregate --export-buildings
python -m obh -c config_run.yaml qa
python -m obh -c config_run.yaml calibrate known_buildings_hyderabad.csv
```

**Calibration file:** about 30 buildings with counted floors, such as Prem's fieldwork or a Street View count. Mix independent houses, G+2 to G+5 apartments and towers. Columns: `name,lat,lon,floors` (ground floor counts as 1). `calibrate` prints the floor MAE, the bias, the % within ±1 floor and `best_fit_floor_height_m`. Put that last value into `heights.floor_height_m`, then re-run `extract --force` and `aggregate`.

**Pilot sign-off checklist:**

* [ ] Most of the 25 tallest buildings in `qa_report.md` are real towers (map links are included).
* [ ] At least 70% of calibration buildings are within ±1 floor.
* [ ] Ward map (`outputs/hyderabad_ghmc_wards.gpkg`) shows HITEC City, Gachibowli and Kondapur as the tallest wards and the old city as low-rise.
* [ ] `pct_with_height` is above 90% in built-up wards.

## Step 2: all-India

### Recommended: Hybrid High-Throughput Download (Direct + Drive Queue)

Running multi-worker `computePixels` alongside batch Drive exports downloads ~4,900 India tiles in **~12–16 hours** instead of waiting days on the EE batch queue alone:

```powershell
# Terminal 1: Batch-submit up to 250 Drive tasks and watch local raster counts
python -m obh -c config_run.yaml ee-export --watch

# Terminal 2: 4-worker parallel direct download (~300 tiles/hr straight to disk)
python run_parallel_direct.py tiles.txt --workers 4 --chunk 20 --stagger 20

# Terminal 3: Auto-download completed Drive exports to raster_dir & mark local
python download_rasters.py
```

Once rasters arrive (or incrementally while downloads run), scan and run extraction, aggregation, and QA:

```bat
python -m obh -c config_run.yaml rasters-scan
python -m obh -c config_run.yaml extract
python -m obh -c config_run.yaml aggregate --export-buildings
python -m obh -c config_run.yaml qa
```

### Standard Batch-Only Mode

Alternatively, run `run_pipeline.bat` or execute sequentially:

```bat
python -m obh -c config_run.yaml ee-export --watch
python -m obh -c config_run.yaml rasters-scan
python -m obh -c config_run.yaml extract
python -m obh -c config_run.yaml aggregate --export-buildings
python -m obh -c config_run.yaml qa
```

Check progress at any time with `python -m obh -c config_run.yaml status`.

Expected time:

* Ingest: about 2–4 h.
* EE exports (~4,924 India tiles): **~12–16 h** in hybrid mode (`run_parallel_direct.py` + `ee-export --watch`), or **3–7 days** in batch-only Drive mode depending on EE quota.
* Extract: about 2–4 h (resumable; skips tiles already in `manifest.sqlite`).
* Aggregate: under 1 h.

## Adding wards or localities for any city

Add a block under `aggregate.boundaries` in `config_run.yaml`. Any format GeoPandas reads works (KML, GeoJSON, SHP, GPKG). `id_field` must be unique.

```yaml
    - name: bengaluru_gba_wards
      path: D:/boundaries/bengaluru_wards.geojson
      id_field: ward_no
      name_field: ward_name
      extra_fields: [zone]
```

Then run `python -m obh -c config_run.yaml aggregate --levels bengaluru_gba_wards --export-buildings`. Only that layer is computed, so it takes minutes.

## Outputs (`work_dir/outputs/`)

| File | One row per | Use |
| --- | --- | --- |
| `h3_r8.*`, `h3_r7.*` (.parquet / .csv / .gpkg) | H3 cell (0.74 km² / 5.2 km²) | All-India layer, the same everywhere |
| `<boundary name>.*` | ward / locality | City ward intelligence |
| `buildings_<boundary name>.parquet` | building (with footprint WKT and ward id) | Building-level analysis |
| `stage3_buildings/<tile>.parquet` (in work_dir) | building | The full all-India per-building table |
| `qa_report.md`, `qa_summary.json`, `calibration_*.csv/json` | n/a | Sign-off |

**Per-building columns:**

* `bid`, `lat`, `lon`, `area_m2`, `confidence`, `plus_code`, `tile_id`, `h3_r9/r8/r7`
* `height_m`: the headline value, the median of the footprint pixels
* `height_max_m`, `height_mean_m`, `n_px`, `frac_px_with_height`
* `height_source`: `polygon` / `centroid` / `*_no_height`
* `floors_est`, `height_class`, `gfa_est_m2` (footprint × floors)
* `height_flag`: `implausible` if above 350 m
* `wkt`

**Area columns (H3 and wards):**

* `n_buildings`, `n_with_height`, `pct_with_height`, `footprint_m2`, `area_m2`
* `ground_coverage`: footprint ÷ land area
* `height_median/p75/p90/p95/p99/max_m`, `height_areaweighted_m`
* `floors_median/mode/p90/p99/max`: P90/P99 floors are the "de-facto ceiling"
* `n_<class>` counts and `pct_highrise_15m`. 15 m is the NBC 2016 high-rise threshold.
* `gfa_est_m2`, `gfa_est_m2_scaled`
* `observed_far`: built gross floor area ÷ land area, i.e. what has actually been built, **not** the permissible FAR
* `tallest_bid/lat/lon/height_m`
* `low_sample`: true when there are fewer than 5 buildings, in which case the stats are blanked

**Height classes:**

* `lt7m_G_G1`
* `7_15m_G2_G4`
* `15_30m_highrise`
* `30_60m`
* `gt60m`

## Known limits

* The satellite height model has metre-level error. Single-storey sheds and houses sit near its floor, and dense old-city fabric can merge neighbouring roofs. Rely on ward and H3 statistics more than on any single building.
* Footprints are from v3 (imagery up to about 2023), and heights are for 2023. Buildings finished after that are missing.
* Water tanks, parapets and lift rooms add 1–3 m. Set `roof_allowance_m` if calibration shows a consistent over-count.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `ee-smoke` asks to sign in every time | Run `earthengine authenticate` once, and check that `earth_engine.project` is correct |
| `computePixels` 429 / quota errors | The code retries with back-off. If they persist, reduce `--workers` in `run_parallel_direct.py` or lower `direct_subtiles` |
| Tiles stuck as `exported` in Drive | Run `python download_rasters.py` (or wait for Google Drive for Desktop sync), then run `rasters-scan` |
| Tiles stuck as `submitted` | Check https://code.earthengine.google.com/tasks, then re-run `ee-export --watch` |
| `extract` says `no_raster` | The raster isn't in `raster_dir` yet. Let downloads finish and run `rasters-scan` |
| MemoryError in extract | Set `heights.workers: 1` |
| Need to redo one tile | `extract --tiles T0073_0069 --force` |

## Testing & Production Status

* **Automated:** `pytest tests`, 13 tests covering H3 math, per-building statistics, ingest deduplication/resume, country/confidence filters, synthetic raster recovery, ward roll-ups, calibration, and mocked EE export states.
* **Benchmarked:**
  * 1 M buildings: ingest in 3 s and extraction in 14 s on 2 cores.
  * The real GHMC ward KML (155 wards) aggregates in 4 s.

* **Verified live in Earth Engine & Production (Nov–Dec 2026):**
  * Dataset ID, bands, years (`filterDate`), and 4 m EPSG:4326 export grid verified against HITEC City (p50 20.2 m, max 87.6 m).
  * End-to-end all-India execution verified across 4,924 tiles using hybrid `computePixels` (`run_parallel_direct.py`), batch Drive exports (`ee-export --watch` + `download_rasters.py`), and `extract`.
