import shutil
from pathlib import Path
ENR = Path(r"C:\obh\work\outputs\BHD-6.7_upload_by_portal_name_enriched")
SRC = Path(r"C:\obh\work\outputs\BHD-6.7_upload_by_portal_name")
NOTE = ("\nColumns added in this version: full_plus_code = Open Location Code of the building centroid (a location label, "
        "not a unique ID; use bid). dtm / ground_elevation_m = bare-earth elevation and dsm / surface_elevation_m = surface "
        "elevation, in metres above the EGM2008 geoid, from GEM-15 v1.1 (experimental), sampled from its 15 m grid; "
        "dsm_std and dsm_percentile_5/50/95 describe the surface within the 15 m cell. This dataset is produced by Google "
        "(CC BY 4.0). first_year_detected = first year from 2016 to 2023 in which the Open Buildings 2.5D Temporal layer "
        "shows a building at this location (2016 means 2016 or earlier; it is not a construction year); "
        "first_year_source says how it was found.\n")
copied = skipped = 0
for d in sorted(p for p in ENR.glob("*/*") if p.is_dir()):
    s = SRC / d.relative_to(ENR)
    if not s.exists():
        skipped += 1
        continue
    for f in s.iterdir():
        if f.is_file() and "building_heights" not in f.name and not (d / f.name).exists():
            shutil.copy2(f, d / f.name)
            copied += 1
    rd = d / "README.txt"
    if rd.exists() and "GEM-15" not in rd.read_text(encoding="utf-8", errors="replace"):
        with open(rd, "a", encoding="utf-8") as fh:
            fh.write(NOTE)
print(copied, "files copied;", skipped, "districts with no staging folder")
