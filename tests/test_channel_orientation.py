"""The channel code gives identical results whichever grid edge the river enters."""
import numpy as np
import pytest
from rasterio.transform import from_origin

from server.channel import channel_profile, condition_channel, from_view, to_view, view_to_grid, warmup_review

CELL = 100.0
AFFINE = from_origin(0, 6000, CELL, CELL)


def west_to_east_valley(rows=40, cols=70):
    """A river band entering on the west edge, falling 0.1 m per cell eastward."""
    band = np.zeros((rows, cols), dtype=bool)
    band[17:22, :] = True
    band[22, 30:45] = True  # an uneven bank, so the corridor is not symmetric
    fraction = band.astype("float32")
    surface = np.where(band, 300 - .1 * np.arange(cols)[None, :], np.nan).astype("float32")
    dem = (305 - .1 * np.arange(cols)[None, :] + .05 * np.arange(rows)[:, None]).astype("float32")
    return dem, fraction, surface


@pytest.mark.parametrize("inlet", ["W", "E", "N", "S"])
def test_views_round_trip(inlet):
    values = np.arange(12).reshape(3, 4)
    assert np.array_equal(from_view(to_view(values, inlet), inlet), values)
    view = to_view(values, inlet)
    rows, cols = np.indices(view.shape)
    grid_rows, grid_cols = view_to_grid(rows.ravel(), cols.ravel(), values.shape, inlet)
    assert np.array_equal(values[grid_rows, grid_cols], view.ravel())


@pytest.mark.parametrize("inlet", ["E", "N", "S"])
def test_profile_and_conditioning_match_the_west_to_east_case(inlet):
    dem, fraction, surface = west_to_east_valley()
    base = channel_profile(dem, fraction, surface, AFFINE)
    base_dem, base_corridor, base_path, base_report = condition_channel(dem.copy(), fraction, surface, AFFINE, 800.0)

    # The same valley, turned so the river enters through `inlet`.
    turned = [from_view(a, inlet) for a in (dem, fraction, surface)]
    profile = channel_profile(*turned, AFFINE, inlet=inlet)
    assert np.array_equal(profile["corridor"], from_view(base["corridor"], inlet))
    assert profile["slope"] == pytest.approx(base["slope"])
    assert np.allclose(profile["widths"], base["widths"])
    assert np.allclose(profile["levels"], base["levels"])
    expected_path = np.column_stack(view_to_grid(base["path_rc"][:, 0], base["path_rc"][:, 1], turned[0].shape, inlet))
    assert np.array_equal(profile["path_rc"], expected_path)

    conditioned, corridor, path, report = condition_channel(turned[0].copy(), turned[1], turned[2], AFFINE, 800.0, inlet=inlet)
    assert np.array_equal(conditioned, from_view(base_dem, inlet))
    assert np.array_equal(corridor, from_view(base_corridor, inlet))
    assert report["normal_depth_range_m"] == pytest.approx(base_report["normal_depth_range_m"])


def test_wrong_inlet_side_is_refused():
    dem, fraction, surface = west_to_east_valley()
    with pytest.raises(ValueError, match="north-to-south"):
        channel_profile(dem, fraction, surface, AFFINE, inlet="N")


@pytest.mark.parametrize("inlet", ["W", "E", "N", "S"])
def test_warmup_connection_follows_the_inlet_side(inlet):
    dem, fraction, surface = west_to_east_valley()
    base = channel_profile(dem, fraction, surface, AFFINE)
    corridor = from_view(base["corridor"], inlet)
    centerline = np.column_stack(view_to_grid(base["path_rc"][:, 0], base["path_rc"][:, 1], corridor.shape, inlet))
    hours = np.arange(0, 7 * 3600 + 1, 3600.0)
    # Steady 800 m3/s outflow (column 8) and constant storage (column 5).
    mass = np.zeros((len(hours), 12))
    mass[:, 0], mass[:, 5], mass[:, 8] = hours, 1e6, 800.0
    sections = np.column_stack([hours, np.full(len(hours), 800.0)])
    wet = np.where(corridor, 1.0, 0.0)
    review = warmup_review(mass, sections, wet, corridor, centerline, 6 * 3600, 800.0, inlet=inlet)
    assert review["passed"] and review["wet_connection_inlet_to_outlet"]
