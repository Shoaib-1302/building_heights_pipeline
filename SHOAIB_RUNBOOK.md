# Building Heights Pipeline: step-by-step runbook for Shoaib

**Prepared by:** Shreyas · **Date:** 18 Nov 2026 · **Pipeline version:** 1.0.0

This runbook takes you from a fresh laptop to finished all-India building-height layers. Do the steps in order. Every step tells you what to type, what you should see and what to do if something goes wrong. When in doubt, stop and message Shreyas with a screenshot of the window.

---

## 0. What you are producing

For every building in India, the pipeline estimates:

* **Height (m):** measured from satellite (Google Open Buildings 2.5D, year 2023).
* **Estimated floors:** height ÷ 3.2 m. The 3.2 m figure gets checked in the Hyderabad pilot (Step 12).
* **Height class:** under 7 m, 7–15 m, 15–30 m, 30–60 m, over 60 m.

Those values are then summarised per **ward** (any city with a ward boundary file) and per **H3 hexagon** (covers all of India). The summary includes:

* **Median / P90 / P99 floors.** P90 means 90% of buildings in the ward are at or below this many floors. P99 is effectively the "tallest normal building" in the ward.
* **% high-rise:** share of buildings 15 m or taller. 15 m is the high-rise threshold in India's National Building Code 2016.
* **Observed FAR:** total built floor area (footprint × floors) ÷ land area. This is what *has been built*, **not** what is permitted.

> **Important:** these numbers show *observed* heights and floors. They are **not** legal/approved height limits. Approved limits come from state building rules, city master plans / development control regulations (e.g. Telangana GO 168 for Hyderabad) and the AAI NOCAS airport height maps. That is a separate task.

---

## 1. Checklist before you start

| # | Item | How to check | Who to ask |
|---|---|---|---|
| 1 | Windows laptop/desktop, **16 GB RAM** (8 GB works but is slower) | Settings → System → About | — |
| 2 | **About 250 GB free disk** on one drive, ideally an SSD (an external SSD is fine) | File Explorer → This PC | Shreyas, if you don't have one |
| 3 | Google account with **Earth Engine** access | Open https://code.earthengine.google.com, which should load without an error | Shreyas |
| 4 | The **Earth Engine Cloud project id** to use. AGT needs a project approved for commercial use | — | Shreyas |
| 5 | Access to the Drive folder "Extracted files" (21 CSV files, about 160 GB) | Open https://drive.google.com/drive/folders/19SPCGS2iT4GdmAGkl_DmYAPM0L4hPA8C | Shreyas / Prem |
| 6 | **Official India boundary** file (GeoJSON / GPKG / SHP) | — | Shreyas |
| 7 | QGIS installed (to look at the results) | Start menu → QGIS | — |

In this runbook, **D:** is the drive with the free space. If yours is a different letter, use that letter everywhere.

---

## 2. Create the folders

Open **File Explorer** and create these folders:

```
D:\obh\                      <- everything lives here
D:\obh\raw\                  <- the 21 downloaded CSVs go here
D:\obh\boundaries\           <- India outline + ward files
D:\obh\work\                 <- the pipeline writes here (created automatically)
```

---

## 3. Install Miniconda (skip if `conda` already works)

1. Open the **Start menu**, type `Anaconda Prompt`. If it exists, skip to Step 4.
2. Otherwise download **Miniconda for Windows (64-bit)** from https://docs.conda.io/en/latest/miniconda.html and install it with the default options.
3. Open **Anaconda Prompt (Miniconda3)** from the Start menu. All commands in this runbook are typed in this window.

---

## 4. Get the code

1. Copy `building_heights_pipeline_v1.0.zip` (from Shreyas) to `D:\obh\`.
2. Right-click it, choose **Extract All…**, and extract to `D:\obh\`.
3. You should now have `D:\obh\building_heights_pipeline\`, containing `README.md`, `obh\`, `tests\`, `config.example.yaml` and so on.
4. In Anaconda Prompt, move into the folder:

```bat
D:
cd \obh\building_heights_pipeline
```

---

## 5. Create the Python environment (one time, about 5–10 min)

```bat
conda env create -f environment.yml
```

Wait until it says `done`. Then activate it. **You must do this every time you open a new Anaconda Prompt:**

```bat
conda activate obh
```

The prompt should now start with `(obh)`.

**Check that the code works on your machine:**

```bat
python -m pytest -q tests
```

✅ **Expected:** the last line says `13 passed`.
❌ If anything fails, send Shreyas a screenshot and don't continue.

---

## 6. Connect to Earth Engine (one time)

```bat
earthengine authenticate
```

A browser window opens. Sign in with the Google account that has Earth Engine access and allow the permissions. Back in the prompt you should see `Successfully saved authorization token.`

---

## 7. Download the 21 CSV files (about 160 GB)

**Option A (recommended): Google Drive for desktop**

1. Install Google Drive for desktop from https://www.google.com/drive/download/ and sign in.
2. In the browser, open the Drive folder link. Choose **Organise → Add shortcut to Drive** and add it to *My Drive*.
3. In File Explorer, open the Google Drive (G:) drive and find the folder **Extracted files**.
4. **Copy** (do not move) all 21 `*_buildings.csv` files into `D:\obh\raw\`. Leave it running; it can take several hours depending on internet speed.

**Option B: browser download.** Select the files in Drive and choose Download. Drive may give you several `.zip` files; extract them all into `D:\obh\raw\`.

**Check:**

```bat
dir D:\obh\raw\*_buildings.csv
```

✅ **Expected:** 21 files with names like `3a1_buildings.csv` and `371_buildings.csv`, totalling about 160 GB.
⚠️ **Do not rename the files.** The first part of each name (e.g. `3a1`) is used as the file id.

Biggest files, for reference: `39f` (21.8 GB), `399` (20.6 GB) and `391` (18.6 GB).

---

## 8. Put the India boundary in place

Copy the India outline file from Shreyas to `D:\obh\boundaries\` (for example `india_boundary.geojson`).

Copy the Hyderabad ward file into the same folder. The original is at:
`C:\AGT_MAPS\Site_Suitability_Analysis\site_suitability\data\inputs\hyderabad\ward_boundaries_150\2026-10-22\ghmc_wards.kml`
Copy it to `D:\obh\boundaries\ghmc_wards.kml`.

---

## 9. Create your config file

```bat
copy config.example.yaml config.yaml
notepad config.yaml
```

Change **only** the lines below. Use **forward slashes** `/` in paths, even on Windows.

```yaml
work_dir: D:/obh/work
raw_csv_dir: D:/obh/raw

ingest:
  country_boundary: D:/obh/boundaries/india_boundary.geojson

earth_engine:
  project: <the project id Shreyas gives you>
  mode: direct            # keep "direct" for the pilot; change to "drive" in Step 14

raster_dir: D:/obh/work/rasters

heights:
  workers: 3              # use 1 if you have 8 GB RAM

aggregate:
  boundaries:
    - name: hyderabad_ghmc_wards
      path: D:/obh/boundaries/ghmc_wards.kml
      id_field: ward
      name_field: ward
      extra_fields: [CIRCLE, ZONE]
```

Save and close Notepad. YAML is sensitive to indentation, so keep the spaces exactly as in the example (two spaces per level, no tabs).

---

## 10. Earth Engine smoke test (2 min)

```bat
python -m obh -c config.yaml ee-smoke
```

✅ **Expected output, roughly:**

```
bands                       : ['building_fractional_count', 'building_height', 'building_presence']
year_filter_used            : filterDate
height_stats_m_in_radius    : {... 'building_height_p50': ~20, 'building_height_p90': ~44, 'building_height_max': ~88 ...}
download_test               : D:\obh\work\rasters\_smoke_test.tif ... max_height_m=...
```

Then open `D:\obh\work\rasters\_smoke_test.tif` in **QGIS**. Add a satellite basemap (Web → QuickMapServices, or XYZ Tiles → Google Satellite). The tall towers in HITEC City should show the brightest values.

❌ If you see `Set earth_engine.project in config.yaml`, fix the project id in Step 9.
❌ If you see a permission or "not registered" error, send it to Shreyas.

**Take a screenshot of this output and send it to Shreyas.**

---

## 11. Stage 1: read the 21 CSVs (about 2–4 hours, unattended)

```bat
python -m obh -c config.yaml ingest
```

You will see lines like:

```
ingest 3a1_buildings.csv (4.68 GB)
  3a1: 20,000,000 rows read, 15,123,456 kept (250000 rows/s)
  done 3a1: ...
```

* "Kept" is lower than "read" because buildings outside India and low-confidence detections are dropped.
* If the window closes, the laptop sleeps or anything else stops it: **just run the same command again.** Finished files are skipped.
* Check progress any time, from a **second** Anaconda Prompt (remember `conda activate obh` and `cd`):

```bat
python -m obh -c config.yaml status
```

✅ **Done when** `status` shows `"csv": {"done": 21}`.
Once a file shows done, you can delete its CSV from `D:\obh\raw\` if you are short of disk space (it still exists on Drive).

---

## 12. Hyderabad pilot (about 1 day)

### 12.1 Find the Hyderabad tiles

```bat
python -m obh -c config.yaml tiles-for-bbox 78.24 17.29 78.62 17.56
```

✅ **Expected:** `T0072_0069 T0072_0070 T0073_0069 T0073_0070 T0074_0069 T0074_0070`

### 12.2 Download heights for those tiles (about 15–45 min)

```bat
python -m obh -c config.yaml ee-export --mode direct --tiles T0072_0069 T0072_0070 T0073_0069 T0073_0070 T0074_0069 T0074_0070
```

You'll see `[1/6] T0072_0069 ok` and so on. Files appear in `D:\obh\work\rasters\`. If it stops, run the same command again; it continues where it left off.

### 12.3 Give each building its height

```bat
python -m obh -c config.yaml extract --tiles T0072_0069 T0072_0070 T0073_0069 T0073_0070 T0074_0069 T0074_0070
```

✅ **Expected:** one line per tile, e.g. `T0073_0069: 1,234,567 buildings (12,345 duplicates dropped), 95.0% with height`.

### 12.4 Ward and hexagon summaries + QA report

```bat
python -m obh -c config.yaml aggregate --export-buildings
python -m obh -c config.yaml qa
```

Outputs land in `D:\obh\work\outputs\`:

* `hyderabad_ghmc_wards.gpkg / .csv`: one row per ward
* `buildings_hyderabad_ghmc_wards.parquet`: one row per building, with its ward
* `h3_r8.gpkg`, `h3_r7.gpkg`: hexagons
* `qa_report.md`: open it in Notepad or VS Code

### 12.5 Look at the results in QGIS

1. Drag `hyderabad_ghmc_wards.gpkg` into QGIS.
2. Right-click the layer → Properties → Symbology → **Graduated** on `floors_p90`, 5 classes.
3. ✅ The **tallest** wards should be HITEC City, Gachibowli, Kondapur, Madhapur and Nanakramguda. The old city should be mostly **low**.
4. Open `qa_report.md` → section "25 tallest buildings". Click 10 of the Google Maps links. ✅ They should be real towers, not trees, hills or empty land.

### 12.6 Calibrate floors against real buildings (important)

1. Open `known_buildings_template.csv` from the code folder in Excel. Save it as `D:\obh\known_buildings_hyderabad.csv`.
2. Fill in **at least 30 buildings** where you know the floor count. Ground floor counts as 1, so G+4 = 5 floors. Good sources are Prem's fieldwork, Google Street View counting and builder websites. Mix:
   * about 10 individual houses (1–3 floors)
   * about 10 apartment blocks (G+3 to G+6)
   * about 10 towers (10+ floors)
3. Take lat/lon from Google Maps: right-click the building's **roof centre** and click the coordinates to copy them.
4. Run:

```bat
python -m obh -c config.yaml calibrate D:\obh\known_buildings_hyderabad.csv
```

✅ **Expected output:**

```
n_matched_with_height     : 30
floors_mae                : e.g. 0.8     <- average error in floors
floors_bias               : e.g. +0.3    <- positive = we over-count
within_1_floor_pct        : e.g. 80.0    <- target: 70 or more
best_fit_floor_height_m   : e.g. 3.4
```

5. If `best_fit_floor_height_m` differs from 3.2, put it in `config.yaml` under `heights: floor_height_m:`. Then re-run:

```bat
python -m obh -c config.yaml extract --force --tiles T0072_0069 T0072_0070 T0073_0069 T0073_0070 T0074_0069 T0074_0070
python -m obh -c config.yaml aggregate --export-buildings
python -m obh -c config.yaml calibrate D:\obh\known_buildings_hyderabad.csv
```

### 12.7 Send to Shreyas for pilot sign-off

* Screenshot of the QGIS ward map (`floors_p90`)
* `qa_report.md`, `qa_summary.json`
* `calibration_summary.json`, `calibration_matches.csv`
* `hyderabad_ghmc_wards.csv`

**Do not start Step 14 until Shreyas signs off the pilot.**

---

## 13. Daily habit while a long step runs

* Run `python -m obh -c config.yaml status` morning and evening, and paste the result in the team channel.
* Keep an eye on free disk space. Stop and tell Shreyas if it drops below 30 GB.
* Set Windows power settings so the laptop does **not** sleep while plugged in (Settings → System → Power).

---

## 14. All-India run

### 14.1 Switch to Drive export mode

In `config.yaml` set:

```yaml
earth_engine:
  mode: drive
  drive_folder: obh_height_rasters
```

### 14.2 Submit the Earth Engine exports (runs for days, unattended)

```bat
python -m obh -c config.yaml ee-export --watch
```

* This submits up to 250 export tasks at a time, checks every 2 minutes and submits more as they finish.
* You can watch the tasks at https://code.earthengine.google.com/tasks.
* Expect about 4,000 tiles and **3–7 days** in total. If you need to close the laptop, press `Ctrl+C`; later, run the same command again and it picks up where it stopped.
* Tasks that **fail** are retried automatically on the next run.

### 14.3 Bring the rasters to your disk

Exports go to your Google Drive folder **obh_height_rasters**.

1. In Google Drive for desktop, make that folder available offline, or copy it.
2. Copy the `.tif` files into `D:\obh\work\rasters\`. Alternatively, set `raster_dir:` in `config.yaml` to the synced folder path.
3. Then run:

```bat
python -m obh -c config.yaml rasters-scan
python -m obh -c config.yaml status
```

✅ `raster` should show most tiles as `"local"`. You can run `rasters-scan` and the next steps in batches while exports are still running. Each step only processes what is ready and skips what is done.

### 14.4 Heights, summaries, QA

```bat
python -m obh -c config.yaml extract
python -m obh -c config.yaml aggregate --export-buildings
python -m obh -c config.yaml qa
```

`extract` takes about 2–4 h for all of India and `aggregate` under 1 h.

Or run everything from 14.2 onwards with:

```bat
run_pipeline.bat
```

### 14.5 Final checks before handing over

- [ ] `status` shows every tile with `extract: done`. Any `failed` or `no_raster` tiles are listed at the bottom of `qa_report.md`; re-run Steps 14.2–14.4 for those.
- [ ] The 25 tallest buildings in `qa_report.md` are in Mumbai, Gurugram, Noida, Kolkata, Bengaluru, Hyderabad and similar cities, and are real towers.
- [ ] Open `h3_r7.gpkg` in QGIS, colour by `floors_p90`. Metros should stand out and rural areas should be 1–2 floors.
- [ ] Note the final building count, % with height and number of duplicates dropped from `qa_summary.json`.

---

## 15. Adding wards for another city

1. Put the ward file (KML/GeoJSON/SHP/GPKG) in `D:\obh\boundaries\`.
2. Find the name of the unique ward-id column. Open the file in QGIS → right-click → Open Attribute Table.
3. Add a block under `aggregate: boundaries:` in `config.yaml`:

```yaml
    - name: bengaluru_wards
      path: D:/obh/boundaries/bengaluru_wards.geojson
      id_field: ward_no          # must be unique per ward
      name_field: ward_name
      extra_fields: [zone]       # any extra columns to carry over (optional)
```

4. Run only that layer, which takes a few minutes:

```bat
python -m obh -c config.yaml aggregate --levels bengaluru_wards --export-buildings
```

---

## 16. Troubleshooting

| What you see | What to do |
|---|---|
| `'conda' is not recognized` | Use **Anaconda Prompt**, not normal Command Prompt |
| Prompt doesn't start with `(obh)` | `conda activate obh` |
| `No *_buildings.csv files found` | Check `raw_csv_dir` in config.yaml and that the file names weren't changed |
| `No country_boundary set` warning | Fill `ingest.country_boundary` (Step 9). Without it, neighbouring countries are included |
| YAML error when starting | Indentation in config.yaml: use spaces not tabs, and keep the same indent as the example |
| `computePixels failed ... retry` | Normal: Earth Engine is busy, and it retries automatically. If a tile ends as FAILED, just re-run the command |
| Tasks stuck as `submitted` for over a day | Check https://code.earthengine.google.com/tasks. If they are still queued, wait; if they failed, re-run `ee-export --watch` |
| `extract` says `no raster yet, skipped` | That tile's .tif isn't in `raster_dir`. Finish copying, run `rasters-scan`, then `extract` again |
| `MemoryError` or the laptop freezes during extract | Set `heights: workers: 1` in config.yaml and re-run |
| Disk full | Delete CSVs that are already `done` from `D:\obh\raw\`. Do **not** delete anything in `D:\obh\work\` |
| Need to redo one tile | `python -m obh -c config.yaml extract --tiles T0073_0069 --force` |
| Anything else | Screenshot + output of `status` → Shreyas |

---

## 17. Glossary

| Term | Meaning |
|---|---|
| **Tile** | A square of 0.25° × 0.25° (about 27 km). The work is split into about 4,000 of them, named like `T0073_0069` |
| **H3 r8 / r7** | Hexagon grids covering India: r8 is about 0.74 km² (neighbourhood), r7 about 5.2 km² |
| **height_m** | Building height in metres: the median of the satellite pixels on its roof |
| **floors_est** | `round(height ÷ floor_height_m)`, minimum 1 |
| **floors_p90 / p99** | 90% / 99% of buildings in the area are at or below this many floors |
| **% high-rise (pct_highrise_15m)** | Share of buildings with height ≥ 15 m (NBC 2016 high-rise threshold) |
| **ground_coverage** | Building footprint area ÷ land area |
| **observed_far** | Built floor area (footprint × floors) ÷ land area: what is **built**, not what's permitted |
| **pct_with_height** | Share of buildings the satellite height model covers. Should be above 90% in cities |
| **Approved limits** | Not in this data. They come from state building rules, master plans / DCRs and AAI NOCAS airport height maps |
| **Credit line** | Any map or report using this must say: "Building data: Google Open Buildings (CC BY 4.0 / ODbL)" |
