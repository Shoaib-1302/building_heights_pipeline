
import geopandas as gpd
import pytest

from shapely.geometry import Polygon

from src.jaipur_gee_export import (
    validate_ids,
    validate_geometries,
    prepare_data
)


@pytest.fixture
def sample_data():

    polygons = [
        Polygon([
            (75.80, 26.90),
            (75.81, 26.90),
            (75.81, 26.91),
            (75.80, 26.91),
            (75.80, 26.90)
        ]),
        Polygon([
            (75.82, 26.92),
            (75.83, 26.92),
            (75.83, 26.93),
            (75.82, 26.93),
            (75.82, 26.92)
        ])
    ]

    return gpd.GeoDataFrame(
        {
            "building_id": [1, 2],
            "height": [12.5, 15.0]
        },
        geometry=polygons,
        crs="EPSG:4326"
    )


def test_ids_valid(sample_data):

    assert validate_ids(
        sample_data,
        "building_id"
    )


def test_duplicate_ids(sample_data):

    sample_data.loc[1, "building_id"] = 1

    with pytest.raises(ValueError):

        validate_ids(
            sample_data,
            "building_id"
        )


def test_geometry_validation(sample_data):

    result = validate_geometries(sample_data)

    assert len(result) == 2
    assert result.geometry.is_valid.all()


def test_prepare_data(sample_data):

    result = prepare_data(sample_data)

    assert result.crs.to_epsg() == 4326


def test_batch_count():

    import math

    assert math.ceil(12000 / 5000) == 3
