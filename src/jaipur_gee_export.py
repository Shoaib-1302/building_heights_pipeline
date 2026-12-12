
from pathlib import Path
import json
import math
import pandas as pd
import geopandas as gpd
import ee

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

INPUT_FILE = Path(
    "data/buildings_jaipur_jmc_wards_77.parquet"
)

OUTPUT_DIR = Path("outputs")
BATCH_DIR = OUTPUT_DIR / "batches"

ID_COLUMN = "building_id"  # Change after checking actual columns
BATCH_SIZE = 5000

# Replace with your own Earth Engine project and asset folder.
EE_PROJECT = "YOUR_GEE_PROJECT_ID"
EE_ASSET_FOLDER = (
    "projects/YOUR_GEE_PROJECT_ID/assets/jaipur_buildings"
)

# --------------------------------------------------
# INITIALIZE EARTH ENGINE
# --------------------------------------------------

def initialize_gee():

    ee.Initialize(project=EE_PROJECT)

    print("Earth Engine initialized successfully")


# --------------------------------------------------
# READ GEOPARQUET
# --------------------------------------------------

def read_geoparquet(file_path):

    gdf = gpd.read_parquet(file_path)

    if gdf.empty:
        raise ValueError("Input GeoParquet is empty")

    if gdf.crs is None:
        raise ValueError("Input GeoParquet has no CRS")

    if gdf.geometry.name not in gdf.columns:
        raise ValueError("Geometry column missing")

    print("\nINPUT INFORMATION")
    print("--------------------------")
    print("Total buildings:", len(gdf))
    print("CRS:", gdf.crs)
    print("Columns:", list(gdf.columns))

    return gdf


# --------------------------------------------------
# CHECK ID COLUMN
# --------------------------------------------------

def validate_ids(gdf, id_column):

    if id_column not in gdf.columns:
        raise ValueError(
            f"ID column '{id_column}' not found. "
            f"Available columns: {list(gdf.columns)}"
        )

    null_ids = gdf[id_column].isna().sum()

    duplicate_ids = gdf[id_column].duplicated().sum()

    print("\nID VALIDATION")
    print("--------------------------")
    print("Null IDs:", null_ids)
    print("Duplicate IDs:", duplicate_ids)

    if null_ids > 0:
        raise ValueError("Null building IDs detected")

    if duplicate_ids > 0:
        raise ValueError("Duplicate building IDs detected")

    return True


# --------------------------------------------------
# VALIDATE GEOMETRIES
# --------------------------------------------------

def validate_geometries(gdf):

    gdf = gdf.copy()

    empty = gdf.geometry.isna()

    invalid = ~gdf.geometry.is_valid.fillna(False)

    print("\nGEOMETRY VALIDATION")
    print("--------------------------")
    print("Empty geometries:", empty.sum())
    print("Invalid geometries:", invalid.sum())

    # Remove missing and empty geometries.
    gdf = gdf.loc[
        ~empty & ~gdf.geometry.is_empty
    ].copy()

    # Repair invalid geometries.
    invalid = ~gdf.geometry.is_valid

    gdf.loc[invalid, gdf.geometry.name] = (
        gdf.loc[invalid].geometry.make_valid()
    )

    # Keep polygonal building geometries.
    polygon_types = ["Polygon", "MultiPolygon"]

    gdf = gdf[
        gdf.geometry.geom_type.isin(polygon_types)
    ].copy()

    gdf = gdf[
        gdf.geometry.is_valid & ~gdf.geometry.is_empty
    ].copy()

    if gdf.empty:
        raise ValueError("No valid polygon geometries remain")

    return gdf


# --------------------------------------------------
# PREPARE GEODATA
# --------------------------------------------------

def prepare_data(gdf):

    # Convert to Earth Engine-compatible CRS.
    gdf = gdf.to_crs("EPSG:4326")

    # Remove unsupported values and convert numpy types.
    for column in gdf.columns:

        if column == gdf.geometry.name:
            continue

        gdf[column] = gdf[column].map(
            lambda x: (
                x.item() if hasattr(x, "item")
                else x
            )
        )

    return gdf


# --------------------------------------------------
# CONVERT SHAPELY GEOMETRY TO GEOJSON
# --------------------------------------------------

def geometry_to_geojson(geometry):

    from shapely.geometry import mapping

    return mapping(geometry)


# --------------------------------------------------
# CONVERT BATCH TO EARTH ENGINE FEATURE COLLECTION
# --------------------------------------------------

def batch_to_ee(gdf):

    features = []

    geometry_column = gdf.geometry.name

    for _, row in gdf.iterrows():

        geometry = geometry_to_geojson(
            row[geometry_column]
        )

        properties = {}

        for column in gdf.columns:

            if column == geometry_column:
                continue

            value = row[column]

            if pd.isna(value):
                continue

            if hasattr(value, "item"):
                value = value.item()

            if isinstance(value, (str, int, float, bool)):
                properties[column] = value
            else:
                properties[column] = str(value)

        feature = ee.Feature(
            ee.Geometry(geometry),
            properties
        )

        features.append(feature)

    return ee.FeatureCollection(features)


# --------------------------------------------------
# EXPORT BATCHES
# --------------------------------------------------

def export_batches(gdf):

    BATCH_DIR.mkdir(parents=True, exist_ok=True)

    total = len(gdf)

    number_of_batches = math.ceil(
        total / BATCH_SIZE
    )

    manifest = []

    for batch_number in range(number_of_batches):

        start = batch_number * BATCH_SIZE

        end = min(
            start + BATCH_SIZE,
            total
        )

        batch = gdf.iloc[start:end].copy()

        batch_id = f"jaipur_batch_{batch_number + 1:04d}"

        print(
            f"\nProcessing {batch_id}: "
            f"{len(batch)} buildings"
        )

        # Save local GeoJSON for reproducibility.
        geojson_path = BATCH_DIR / f"{batch_id}.geojson"

        batch.to_file(
            geojson_path,
            driver="GeoJSON"
        )

        # Create Earth Engine FeatureCollection.
        collection = batch_to_ee(batch)

        asset_id = f"{EE_ASSET_FOLDER}/{batch_id}"

        # Submit asynchronous Earth Engine export.
        task = ee.batch.Export.table.toAsset(
            collection=collection,
            description=batch_id,
            assetId=asset_id
        )

        task.start()

        manifest.append({
            "batch_id": batch_id,
            "start_index": start,
            "end_index": end,
            "building_count": len(batch),
            "geojson_file": str(geojson_path),
            "earth_engine_asset": asset_id,
            "task_id": task.id,
            "status": task.status()["state"]
        })

        print("Export submitted:", task.id)

    manifest_df = pd.DataFrame(manifest)

    manifest_df.to_csv(
        OUTPUT_DIR / "batch_manifest.csv",
        index=False
    )

    return manifest_df


# --------------------------------------------------
# MAIN PIPELINE
# --------------------------------------------------

def main():

    OUTPUT_DIR.mkdir(exist_ok=True)
    BATCH_DIR.mkdir(parents=True, exist_ok=True)

    print("JAIPUR BUILDING GEO DATA PIPELINE")
    print("=================================")

    gdf = read_geoparquet(INPUT_FILE)

    validate_ids(gdf, ID_COLUMN)

    gdf = validate_geometries(gdf)

    gdf = prepare_data(gdf)

    # Save validation report.
    report = pd.DataFrame([{
        "city": "Jaipur",
        "total_valid_buildings": len(gdf),
        "unique_ids": gdf[ID_COLUMN].nunique(),
        "invalid_geometries_remaining": (
            (~gdf.geometry.is_valid).sum()
        ),
        "crs": str(gdf.crs)
    }])

    report.to_csv(
        OUTPUT_DIR / "validation_report.csv",
        index=False
    )

    print("\nVALIDATION COMPLETED")
    print(report.to_string(index=False))

    initialize_gee()

    manifest = export_batches(gdf)

    print("\nPIPELINE COMPLETED")
    print("Total buildings:", len(gdf))
    print("Total batches:", len(manifest))

    print(
        "Manifest:",
        OUTPUT_DIR / "batch_manifest.csv"
    )


if __name__ == "__main__":
    main()
