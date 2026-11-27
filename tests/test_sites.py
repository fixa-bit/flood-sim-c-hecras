"""Synthetic fixture for the below-structure site pipeline (Tarbela, Marala).

A small valley whose river flows east to west stands in for the Indus below
Tarbela, so the whole preparation path (site catalog, domain, corridor entered
from the east edge, WAPDA daily boundary, project, binding, preflight) runs
without the real inputs. Never shipped as model output.
"""
import csv
import dataclasses
from datetime import date, timedelta

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from server import cli, domain, engines, observations, sites, store, tarbela, worker
from server.store import write_json

LON, LAT = 72.7, 34.0
STEP = 1 / 3600  # ~30 m, like FABDEM


@pytest.fixture
def site(tmp_path, monkeypatch):
    for module in [store, cli, domain, worker]:
        monkeypatch.setattr(module, "ROOT", tmp_path)
    engine = tmp_path / "tools" / "lisflood.exe"
    engine.parent.mkdir(parents=True)
    engine.write_bytes(b"synthetic engine stand-in")
    monkeypatch.setenv("LISFLOOD_FP_EXE", str(engine))
    monkeypatch.setattr(sites, "RADIUS_KM", 3)
    inputs = tmp_path / "inputs"
    inputs.mkdir()

    half = .06
    width = height = round(2 * half / STEP)
    transform = from_origin(LON - half, LAT + half, STEP, STEP)
    lats = LAT + half - (np.arange(height) + .5) * STEP
    lons = LON - half + (np.arange(width) + .5) * STEP
    river = np.abs(lats - LAT) < .0015  # ~330 m wide mapped water band
    # Ground falls 2 m/km WESTWARD; the river sits 3 m below its banks.
    west_km = (lons[-1] - lons) * 92.4
    elevation = 340 - 2 * west_km[None, :] + 6 * np.abs(lats - LAT)[:, None] / half
    elevation = elevation - 3 * river[:, None]
    cover = np.where(river[:, None], 80, 40) * np.ones((1, width))

    def raster(name, values, dtype, nodata):
        path = inputs / name
        with rasterio.open(path, "w", driver="GTiff", width=width, height=height, count=1, dtype=dtype,
                           crs="EPSG:4326", transform=transform, nodata=nodata) as dst:
            dst.write(values.astype(dtype), 1)
        return path

    line = {"type": "LineString", "coordinates": [[LON + half, LAT], [LON - half, LAT]]}
    write_json(inputs / "rivers.geojson", {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"UPLAND_SKM": 200000, "HYRIV_ID": 1, "NEXT_DOWN": 0}, "geometry": line}]})
    write_json(inputs / "basin.geojson", {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [[
            [LON - 1, LAT - 1], [LON + 1, LAT - 1], [LON + 1, LAT + 1], [LON - 1, LAT + 1], [LON - 1, LAT - 1]]]}}]})
    for kind, path in [("dem", raster("dem.tif", elevation, "float32", -9999)),
                       ("landcover", raster("cover.tif", cover, "uint8", 0)),
                       ("soil", raster("soil.tif", np.full((height, width), 30), "int16", -1)),
                       ("hydrography", inputs / "rivers.geojson"), ("catchment", inputs / "basin.geojson")]:
        cli.register(kind, path, "synthetic test fixture", "test only", f"synthetic {kind}", site="tarbela")
    # The Tarbela configuration on the synthetic valley; the model starts 0.9 km east of the station.
    return dataclasses.replace(tarbela.SITE, outlet=(LON, LAT), inlet_edge=LON + .01)


def wapda_table(path, skip=None):
    """A WAPDA-style daily table: one Tarbela outflow per day, optionally missing one day."""
    columns = ["date", "time_local", "time_utc", "station_id", "station_label", "river", "quantity", "discharge_cusecs",
               "discharge_m3s", "reported_as", "cadence", "source", "document", "document_sha256", "page", "source_line"]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        day = date(2022, 8, 1)
        while day <= date(2022, 9, 30):
            if day != skip:
                for station, quantity, flow in [("tarbela", "outflow", 6000 + 10 * day.day), ("tarbela", "inflow", 1.0)]:
                    writer.writerow({"date": day.isoformat(), "station_id": station, "quantity": quantity,
                                     "discharge_m3s": flow, "reported_as": f"{flow} m3/s", "source": sites.WAPDA_SOURCE,
                                     "document": "synthetic.xls", "page": "", "source_line": f"row {day.toordinal()}"})
            day += timedelta(days=1)
    return path


def test_site_prepares_an_east_to_west_reach_without_touching_other_catalogs(site):
    record = sites.prepare_geometry(site)
    summary = record["summary"]
    assert summary["inlet"]["side"] == "E" and summary["inlet"]["width_m"] >= 300
    assert summary["downstream"]["side"] == "W" and summary["corridor"]["slope"] > 0
    status = sites.status(site)
    assert status["geometry"]["ready"] and not status["inputs"]["inflow"]["ready"]
    # Each site keeps its own catalog; Nowshera's and Warsak's were never written.
    assert not (store.ROOT / "assets.json").exists() and not (store.ROOT / "sites" / "warsak").exists()
    with pytest.raises(ValueError, match="Missing inflow asset for tarbela"):
        sites.build_lisflood(site)


def test_site_builds_a_runnable_case_from_the_wapda_daily_record(site, tmp_path, monkeypatch):
    monkeypatch.setattr(observations, "TABLE", wapda_table(tmp_path / "observed.csv"))
    sites.prepare_geometry(site)
    record = sites.register_inflow(site)
    assert record["metadata"]["stations"] == ["tarbela"]
    rows = sites.daily_record(site)
    # Only outflow rows; each daily mean placed at 12:00 PKT (07:00 UTC).
    assert len(rows) == 61 and rows[0]["time"] == "2022-08-01T07:00:00+00:00"
    assert "24-hour mean outflow" in rows[0]["source"]

    case = sites.build_lisflood(site)
    assert case["ready"] and case["label"] == site.label
    project = site.lisflood_dir / case["fingerprint"][:12] / "project"
    assert engines.public_case("LISFLOOD-FP", project).module_name == "tarbela"
    s = sites.scenario(site, inflow_sha256=store.assets("tarbela")["inflow"]["sha256"])
    assert s.domain.model_crs == "EPSG:32643" and worker.preflight(s)["ready"]
    bci = (project / "boundaries.bci").read_text().splitlines()
    assert bci[0].startswith("E ") and bci[0].endswith("QVAR boundary") and bci[1].startswith("W ") and " FREE " in bci[1]
    gauge = (project / "tarbela.gauge").read_text().splitlines()
    assert int(gauge[0]) == len(gauge) - 1 and all(line.split()[2] == "W" for line in gauge[1:])
    bdy = (project / "inflow.bdy").read_text().splitlines()
    assert bdy[1] == "boundary" and int(bdy[2].split()[0]) == len(bdy) - 3
    # The warm-up flow is the daily series interpolated at the 20 Aug 01:00 UTC start
    # (18 h after the 19 Aug 07:00 value, 6 h before the 20 Aug one) ...
    config = store.read_json(project / site.marker)
    assert config["baseflow_m3s"] == pytest.approx(6190 + (6200 - 6190) * 18 / 24)
    # ... held constant for the whole 72 h warm-up; the first daily value after the start follows.
    rows = [[float(v) for v in line.split()] for line in bdy[3:]]
    width = config["upstream"]["width_m"]
    assert rows[0] == [pytest.approx(config["baseflow_m3s"] / width), 0.0]
    assert rows[1] == [pytest.approx(config["baseflow_m3s"] / width), sites.WARMUP_SECONDS]
    assert rows[2] == [pytest.approx(6200 / width), sites.WARMUP_SECONDS + 6 * 3600]
    assert config["upstream"]["side"] == "E" and config["upstream"]["max_gap_hours"] == 24
    assert sites.prepared_cases(site)[0]["fingerprint"] == case["fingerprint"]


def test_site_refuses_a_missing_day(site, tmp_path, monkeypatch):
    monkeypatch.setattr(observations, "TABLE", wapda_table(tmp_path / "observed.csv", skip=date(2022, 8, 25)))
    sites.prepare_geometry(site)
    sites.register_inflow(site)
    with pytest.raises(ValueError, match="48.0 h gap"):
        sites.build_lisflood(site)
