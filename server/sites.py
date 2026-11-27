"""Below-structure hydraulic sites driven by a WAPDA daily discharge record.

Each site (Tarbela, Marala) models a river reach starting at a dam or barrage
and is forced only by that structure's published daily discharge. The
pipeline mirrors the Warsak site (server/warsak.py), generalised for a river
that may enter through any grid edge:

  acquire   download/clip terrain, land cover, rivers, catchment and soil into
            the site's own catalog (workspace/sites/<site>/assets.json)
  geometry  domain clip, computational grid, mapped-water corridor, boundaries
  smoke     numerical check with a constant TEST flow; never published
  inflow    build and register the boundary CSV from the WAPDA daily record
  build     condition the channel, write and bind the LISFLOOD-FP project

The project owner chose (10 November 2026) to use the WAPDA daily records for
these sites, although Warsak refuses boundary gaps above 3 hours: no sub-daily
2022 record is public for either structure. Daily values miss short peaks, and
the engine interpolates linearly between them. Every case carries that
limitation explicitly.
"""
import argparse
import csv
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path

import numpy as np
from pyproj import Transformer
from rasterio.transform import from_origin
from rasterio.warp import Resampling
from shapely import from_wkb, union_all
from shapely.geometry import Point, box, mapping, shape

from . import store
from .acquire import BASE as NOWSHERA_BASE, FABDEM, HYDRO_BASINS_PAGE, download, hydro_url, raster_record, save_mosaic, zip_subset
from .channel import OPPOSITE, to_view
from .cli import register
from .store import assets, checked_asset, file_hash, read_json, write_json
from .tributaries import transform

PKT = timezone(timedelta(hours=5))
WAPDA_SOURCE = "WAPDA river-flow workbook (GHRAPH sheet)"
WAPDA_PAGE = "https://wapda.gov.pk/river-flow/"
SOIL_VARIABLES = ["sand", "clay", "soc", "bdod"]
REQUIRED = ["dem", "landcover", "hydrography", "catchment", "soil"]
MESH_M = 100
RADIUS_KM = 20  # the app's station window
EDGE_MARGIN_M = 600
GRID_ALIGNMENT_M = 200
WATER_FRACTION = .25
WARMUP_SECONDS = 72 * 3600
CHANNEL_MANNING_N = .035
# Daily ordinates are 24 h apart; a missing day would be a 48 h gap and is refused.
MAX_GAP_HOURS = 24
HYDRO_LICENSE = "HydroSHEDS license in its Technical Documentation; retain Lehner & Grill (2013) and WWF attribution"


@dataclass(frozen=True)
class Site:
    id: str
    name: str
    river: str
    structure: str
    # Station catalogue position (lon, lat); the domain is RADIUS_KM around it.
    outlet: tuple
    # Download/clip buffer around the app window: west, south, east, north.
    bounds: tuple
    model_crs: str
    fabdem_tiles: tuple
    worldcover_tiles: tuple
    # Edge where the river enters the model; it leaves through the opposite edge.
    inlet: str
    # The inlet edge is moved from the window edge to this longitude (E/W) or
    # latitude (N/S), so the model starts below the structure.
    inlet_edge: float
    inlet_edge_reason: str
    # HydroRIVERS reaches draining at least this much are "major" channels.
    major_upland_km2: float
    start: str
    end: str
    # WAPDA daily record used as the upstream boundary.
    record_station: str
    record_quantity: str
    record_local_time: str  # HH:MM in PKT given to each daily value
    record_definition: str
    label: str
    title: str
    format: str
    limitations: tuple
    notes: str
    sources: tuple = field(default=())
    # When set, mapped water farther than this from the major HydroRIVERS
    # channel is left out of the corridor, so canals and minor tributaries
    # joined to the river are not carved as river channel.
    corridor_buffer_m: float | None = None

    @property
    def site_dir(self):
        return store.ROOT / "sites" / self.id

    @property
    def base(self):
        return store.ROOT / "downloads" / f"{self.id}-2022"

    @property
    def geometry_dir(self):
        return self.site_dir / "geometry"

    @property
    def lisflood_dir(self):
        return self.site_dir / "lisflood"

    @property
    def marker(self):
        return f"{self.id}-screening.json"


# --- Inputs -----------------------------------------------------------------

def _fabdem_tiles(site):
    """Reuse the Nowshera download when it has the tile; otherwise fetch only that member."""
    tiles = []
    for name in site.fabdem_tiles:
        shared = NOWSHERA_BASE / "raw" / "fabdem" / f"{name}_FABDEM_V1-2.tif"
        if shared.is_file():
            tiles.append(shared)
            continue
        tiles += zip_subset(FABDEM, site.base / "raw" / "fabdem",
                            lambda member, name=name: Path(member).name.startswith(name) and member.lower().endswith(".tif"))
    return tiles


def dem(site):
    output = site.base / "prepared" / f"fabdem-{site.id}-30m.tif"
    if not output.exists():
        save_mosaic(_fabdem_tiles(site), output, list(site.bounds), nodata=-9999)
    return output, {"source": "https://data.bris.ac.uk/datasets/s5hqmjcdj8yo2ibzi9b4ew3sn/",
                    "license": "CC BY-NC-SA 4.0; commercial license separately",
                    "product": f"FABDEM v1.2 ~30 m, {site.name} clip"}


def landcover(site):
    output = site.base / "prepared" / f"worldcover-2021-{site.id}-nearest-30m.tif"
    names = [f"v200/2021/map/ESA_WorldCover_10m_2021_v200_{tile}_Map.tif" for tile in site.worldcover_tiles]
    if not output.exists():
        from rasterio.errors import RasterioIOError
        try:
            save_mosaic([f"https://esa-worldcover.s3.eu-central-1.amazonaws.com/{name}" for name in names],
                        output, list(site.bounds), resolution=1 / 3600, dtype="uint8", nodata=0)
        except RasterioIOError:
            # Same bucket, path-style address: some networks reset the regional virtual-host name.
            save_mosaic([f"https://s3.eu-central-1.amazonaws.com/esa-worldcover/{name}" for name in names],
                        output, list(site.bounds), resolution=1 / 3600, dtype="uint8", nodata=0)
    return output, {"source": "https://esa-worldcover.org/en/data-access", "license": "CC BY 4.0",
                    "product": f"ESA WorldCover 2021 v200; categorical nearest-neighbor ~30 m {site.name} clip"}


def hydrography(site):
    """Extract the site's reaches from the HydroRIVERS Asia layer downloaded for Nowshera."""
    import pyogrio
    output = site.base / "prepared" / f"hydrorivers-{site.id}.geojson"
    layers = sorted((NOWSHERA_BASE / "raw" / "hydrorivers").glob("**/*.shp"))
    if not layers:
        raise ValueError("The HydroRIVERS Asia layer is missing; run python -m server.acquire hydrography first.")
    if not output.exists():
        west, south, east, north = site.bounds
        meta, _, geometry, data = pyogrio.raw.read(layers[0], bbox=(west - .1, south - .1, east + .1, north + .1))
        features = []
        for index, item in enumerate(geometry):
            properties = {name: values[index].item() if hasattr(values[index], "item") else values[index]
                          for name, values in zip(meta["fields"], data)}
            features.append({"type": "Feature", "properties": properties, "geometry": mapping(from_wkb(item))})
        if not features:
            raise ValueError(f"HydroRIVERS has no reaches around {site.name}.")
        write_json(output, {"type": "FeatureCollection", "features": features})
    return output, {"source": "https://www.hydrosheds.org/products/hydrorivers", "license": HYDRO_LICENSE,
                    "product": f"HydroRIVERS v1.0, {site.river} around {site.name}"}


def catchment(site):
    import pyogrio
    output = site.base / "prepared" / f"hydrobasins-{site.id}-candidate.geojson"
    layer = NOWSHERA_BASE / "raw" / "hydrobasins" / "hybas_as_lev08_v1c.shp"
    if not layer.is_file():
        raise ValueError("HydroBASINS level 8 is missing; run python -m server.acquire catchment first.")
    source = hydro_url(HYDRO_BASINS_PAGE, "hybas_as_lev01-12_v1c")
    if not output.exists():
        meta, _, geometry, fields = pyogrio.raw.read(layer, columns=["HYBAS_ID", "NEXT_DOWN", "SUB_AREA", "UP_AREA"])
        table = dict(zip(meta["fields"], fields))
        geoms = from_wkb(geometry)
        matches = [i for i, geom in enumerate(geoms) if geom.covers(Point(*site.outlet))]
        if not matches:
            raise ValueError(f"No HydroBASINS polygon contains the {site.name} coordinate.")
        outlet_index = min(matches, key=lambda i: table["SUB_AREA"][i])
        upstream = {}
        for index, next_id in enumerate(table["NEXT_DOWN"]):
            upstream.setdefault(int(next_id), []).append(index)
        selected, queue = {outlet_index}, [outlet_index]
        while queue:
            for index in upstream.get(int(table["HYBAS_ID"][queue.pop()]), []):
                if index not in selected:
                    selected.add(index)
                    queue.append(index)
        properties = {"source": source, "hybas_id": int(table["HYBAS_ID"][outlet_index]), "level": 8,
                      "subbasin_count": len(selected),
                      "summed_subbasin_area_km2": float(sum(table["SUB_AREA"][i] for i in selected)),
                      "review_required": True, "outlet_exact": False,
                      "note": f"Candidate union to the level-8 subbasin containing the {site.name} station position; not an exact delineation."}
        write_json(output, {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": properties, "geometry": mapping(union_all(geoms[list(selected)]))}]})
    return output, {"source": source, "license": HYDRO_LICENSE,
                    "product": f"HydroBASINS v1c level-8 candidate upstream union of {site.name} — REVIEW REQUIRED"}


def _soil_url(site, prop):
    west, south, east, north = site.bounds
    return (f"https://maps.isric.org/mapserv?map=/map/{prop}.map&SERVICE=WCS&VERSION=2.0.1&REQUEST=GetCoverage"
            f"&COVERAGEID={prop}_0-5cm_mean&FORMAT=image/tiff&SUBSET=Long({west},{east})&SUBSET=Lat({south},{north})"
            "&SUBSETTINGCRS=http://www.opengis.net/def/crs/EPSG/0/4326&OUTPUTCRS=http://www.opengis.net/def/crs/EPSG/0/4326")


def soil(site):
    import rasterio
    output = site.base / "prepared" / f"soilgrids-0-5cm-{site.id}.tif"
    if not output.exists():
        arrays, reference, profile = [], None, None
        for prop in SOIL_VARIABLES:
            path = download(_soil_url(site, prop), site.base / "raw" / "soil" / f"{prop}-0-5cm.tif", max_bytes=20_000_000)
            with rasterio.open(path) as src:
                grid = (src.crs, src.transform, src.width, src.height)
                if reference is not None and grid != reference:
                    raise ValueError("SoilGrids property grids differ; alignment needs review.")
                reference, profile = grid, src.profile.copy()
                arrays.append(src.read(1))
        output.parent.mkdir(parents=True, exist_ok=True)
        profile.update(driver="GTiff", count=len(arrays), compress="deflate")
        with rasterio.open(output, "w", **profile) as dst:
            dst.write(np.stack(arrays))
            for index, prop in enumerate(SOIL_VARIABLES, 1):
                dst.set_band_description(index, f"{prop}_0-5cm_mean / native SoilGrids units")
    return output, {"source": "https://isric.org/explore/soilgrids/", "license": "CC BY 4.0; retain ISRIC attribution",
                    "product": f"SoilGrids 2.0, raw sand/clay/SOC/bulk-density, 0–5 cm, {site.name} clip"}


TASKS = {"dem": dem, "landcover": landcover, "hydrography": hydrography, "catchment": catchment, "soil": soil}


def acquire(site, kinds=None):
    """Download or clip each input and register it in this site's catalog only."""
    records = {}
    for kind in kinds or TASKS:
        path, meta = TASKS[kind](site)
        record = register(kind, path, meta["source"], meta["license"], meta["product"], site=site.id)
        if path.suffix == ".tif":
            record["check"] = {k: v for k, v in raster_record(path).items() if k in {"crs", "bounds", "valid_fraction"}}
        records[kind] = record
    return records


# --- Scenario and grid --------------------------------------------------------

def _utc(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def scenario(site, inflow_sha256=None, engine="LISFLOOD-FP"):
    """The site's below-structure case. Its domain is the app's 20 km station window."""
    from .models import Scenario
    values = json.loads((Path(__file__).resolve().parents[1] / "examples" / "nowshera-2022.json").read_text(encoding="utf-8"))
    lon, lat = site.outlet
    values.update(id=f"{site.id}-below-structure-2022", name=f"{site.name} · {site.title} (2022)")
    values["outlet"] = {"station_id": site.id, "lat": lat, "lon": lon, "crs": "EPSG:4326"}
    values["domain"].update(radius_km=RADIUS_KM, mesh_m=MESH_M, model_crs=site.model_crs,
                            dem_sha256=checked_asset("dem", site.id)[0]["sha256"])
    values["time"].update(start=site.start, end=site.end, output_interval_minutes=60)
    values["forcing"].update(mode="inflow_hydrograph", rainfall_product="CHIRPS", soil_moisture="normal",
        upstream_station_ids=[site.id], inflow_asset=inflow_sha256,
        bias_correction=f"Gauge-driven: the WAPDA daily {site.record_quantity} at {site.name} is the only upstream boundary. "
                        "Rainfall, infiltration and soil moisture are unused.")
    values["hydraulics"].update(engine=engine, equations="local inertial" if engine == "LISFLOOD-FP" else "full SWE",
                                manning_source="ESA WorldCover")
    values["validation"].update(gauge_ids=[])
    values["provenance"].update(created_at="2026-11-10T00:00:00Z",
        purpose=f"Exploratory {site.title} case; uncalibrated and unvalidated.",
        notes=site.notes,
        sources=["https://ffd.pmd.gov.pk/flood-limits", WAPDA_PAGE, "https://data.bris.ac.uk/data/dataset/s5hqmjcdj8yo2ibzi9b4ew3sn",
                 "https://esa-worldcover.org/en/data-access", "https://www.hydrosheds.org/", *site.sources])
    return Scenario.model_validate(values)


def _grid(site, s):
    crs = s.domain.model_crs
    forward = Transformer.from_crs("EPSG:4326", crs, always_xy=True).transform
    center_x, center_y = forward(s.outlet.lon, s.outlet.lat)
    half = s.domain.radius_km * 1000 - EDGE_MARGIN_M
    edges = {"W": math.ceil((center_x - half) / GRID_ALIGNMENT_M) * GRID_ALIGNMENT_M,
             "E": math.floor((center_x + half) / GRID_ALIGNMENT_M) * GRID_ALIGNMENT_M,
             "S": math.ceil((center_y - half) / GRID_ALIGNMENT_M) * GRID_ALIGNMENT_M,
             "N": math.floor((center_y + half) / GRID_ALIGNMENT_M) * GRID_ALIGNMENT_M}
    # Move the inlet edge inward to just below the structure, aligned to the grid.
    if site.inlet in {"W", "E"}:
        moved, _ = forward(site.inlet_edge, s.outlet.lat)
    else:
        _, moved = forward(s.outlet.lon, site.inlet_edge)
    rounding = math.ceil if site.inlet in {"W", "S"} else math.floor
    edges[site.inlet] = rounding(moved / GRID_ALIGNMENT_M) * GRID_ALIGNMENT_M
    west, east, bottom, top = edges["W"], edges["E"], edges["S"], edges["N"]
    if not (west < east and bottom < top):
        raise ValueError(f"The {site.name} inlet edge leaves no model area inside the window.")
    dims = (round((top - bottom) / MESH_M), round((east - west) / MESH_M))
    return crs, forward, (west, bottom, east, top), from_origin(west, top, MESH_M, MESH_M), dims


def _on_edge(point, side, bounds):
    west, bottom, east, top = bounds
    return abs({"W": point.x - west, "E": point.x - east, "S": point.y - bottom, "N": point.y - top}[side]) < .01


def _major_channels(site, forward):
    return [transform(forward, shape(feature["geometry"]))
            for feature in read_json(checked_asset("hydrography", site.id)[1])["features"]
            if feature["properties"].get("UPLAND_SKM", 0) >= site.major_upland_km2]


def _near_major_channel(site, forward, bounds, dims):
    """Cells whose centres lie within the site's corridor buffer of a major channel."""
    import shapely
    west, bottom, east, top = bounds
    rows, cols = np.indices(dims)
    centres = shapely.points(west + (cols.ravel() + .5) * MESH_M, top - (rows.ravel() + .5) * MESH_M)
    channels = union_all(_major_channels(site, forward))
    return (shapely.distance(centres, channels) <= site.corridor_buffer_m).reshape(dims)


def _crossings(site, forward, bounds):
    """The one major-channel entry on the inlet edge and exit on the opposite edge."""
    area = box(*bounds)
    points = []
    for channel in _major_channels(site, forward):
        hit = channel.intersection(area.boundary)
        points += list(hit.geoms) if hit.geom_type == "MultiPoint" else [hit] if hit.geom_type == "Point" else []
    outlet = OPPOSITE[site.inlet]
    entries = [p for p in points if _on_edge(p, site.inlet, bounds)]
    exits = [p for p in points if _on_edge(p, outlet, bounds)]
    other = [p for p in points if p not in entries and p not in exits]
    if len(entries) != 1 or len(exits) != 1 or other:
        raise ValueError(f"Expected one major-channel entry on the {site.inlet} edge and one exit on the {outlet} edge; "
                         f"found {len(entries)} entries, {len(exits)} exits, {len(other)} elsewhere.")
    return entries[0], exits[0]


def _edge_span(side, bounds):
    """Full extent of an edge, as (low, high) along it."""
    west, bottom, east, top = bounds
    return (bottom, top) if side in {"W", "E"} else (west, east)


def _inlet_cells(site, corridor, entry, bounds):
    """Contiguous corridor cells on the inlet edge nearest the HydroRIVERS entry."""
    west, bottom, east, top = bounds
    view = to_view(corridor, site.inlet)
    # View rows run along the inlet edge: grid rows for W/E, grid columns for N/S.
    target = round(((top - entry.y) if site.inlet in {"W", "E"} else (entry.x - west)) / MESH_M - .5)
    candidates = [r for r in range(view.shape[0]) if abs(r - target) * MESH_M < 1500 and view[r, 0]]
    if not candidates:
        raise ValueError(f"No mapped-water corridor cell near the HydroRIVERS entry on the {site.inlet} edge.")
    row = min(candidates, key=lambda r: abs(r - target))
    low = high = row
    while low > 0 and view[low - 1, 0]:
        low -= 1
    while high + 1 < view.shape[0] and view[high + 1, 0]:
        high += 1
    if site.inlet in {"W", "E"}:
        span = (top - (high + 1) * MESH_M, top - low * MESH_M)
    else:
        span = (west + low * MESH_M, west + (high + 1) * MESH_M)
    return {"side": site.inlet, "low": span[0], "high": span[1], "width_m": (high - low + 1) * MESH_M,
            "cells": [low, high], "along": "y" if site.inlet in {"W", "E"} else "x"}


def gauge_sections(path, side, bounds, dims, cell):
    """One-cell virtual gauge sections across the whole grid, two cells inside the outlet edge.

    Each section reports signed flux toward `side`; their sum is the modelled
    outflow (see screening.gauge_sections for why sections are one cell long).
    """
    west, bottom, east, top = bounds
    rows, cols = dims
    if side in {"E", "W"}:
        col = cols - 3 if side == "E" else 2
        x = west + (col + .5) * cell
        lines = [f"{x:.3f} {top - (row + .5) * cell:.3f} {side} {cell:.3f}" for row in range(rows)]
        position = {"easting": x}
    else:
        row = rows - 3 if side == "S" else 2
        y = top - (row + .5) * cell
        lines = [f"{west + (col + .5) * cell:.3f} {y:.3f} {side} {cell:.3f}" for col in range(cols)]
        position = {"northing": y}
    path.write_text("\n".join([str(len(lines))] + lines) + "\n", encoding="ascii")
    return {**position, "segments": len(lines)}


def prepare_geometry(site):
    """Domain clip, computational grid, mapped-water corridor and boundaries. No inflow used."""
    from .channel import channel_profile, water_sources
    from .domain import prepare_domain
    from .screening import MANNING, _tiff, _warp
    from .store import scenario_hash
    s = scenario(site)
    domain = prepare_domain(s)
    crs, forward, bounds, affine, dims = _grid(site, s)
    native = store.ROOT / "domains" / scenario_hash(s)
    dem_values = np.round(_warp(native / "dem.tif", dims, affine, crs, Resampling.average), 3)
    cover = _warp(native / "landcover.tif", dims, affine, crs, Resampling.mode).astype("int16")
    unknown = set(np.unique(cover)) - MANNING.keys()
    if unknown:
        raise ValueError(f"Unmapped land-cover classes: {sorted(unknown)}")
    roughness = np.array([MANNING[int(v)] for v in cover.ravel()], dtype="float32").reshape(dims)
    fraction, surface = water_sources(native / "dem.tif", native / "landcover.tif", dims, affine, crs)
    geometry_dir = site.geometry_dir
    geometry_dir.mkdir(parents=True, exist_ok=True)
    excluded = 0
    if site.corridor_buffer_m:
        # Keep the unmasked water map for audit; the corridor uses the masked one.
        _tiff(geometry_dir / "mapped-water-fraction-unmasked.tif", fraction, affine, crs, "fraction")
        near = _near_major_channel(site, forward, bounds, dims)
        excluded = int(((fraction >= WATER_FRACTION) & ~near).sum())
        fraction = np.where(near, fraction, 0).astype("float32")
    profile = channel_profile(dem_values, fraction, surface, affine, site.inlet)
    corridor = profile["corridor"]
    entry, exit_ = _crossings(site, forward, bounds)
    inlet = {**_inlet_cells(site, corridor, entry, bounds),
             "hydrorivers_entry": list(entry.coords)[0], "hydrorivers_exit": list(exit_.coords)[0]}
    outlet = OPPOSITE[site.inlet]
    _tiff(geometry_dir / "unconditioned-terrain.tif", dem_values, affine, crs, "m EGM2008")
    _tiff(geometry_dir / "channel-water-fraction.tif", fraction, affine, crs, "fraction")
    _tiff(geometry_dir / "channel-mask.tif", corridor.astype("float32"), affine, crs, "boolean")
    _tiff(geometry_dir / "floodplain-roughness.tif", roughness, affine, crs, "Manning n before channel assignment")
    np.save(geometry_dir / "water-surface-reference.npy", surface)
    widths, levels = profile["widths"], profile["levels"]
    summary = {
        "grid": {"crs": crs, "cell_m": MESH_M, "shape": list(dims), "bounds": list(bounds),
                 "inlet_edge": {"side": site.inlet, "coordinate": site.inlet_edge, "reason": site.inlet_edge_reason},
                 "area_km2": dims[0] * dims[1] * MESH_M ** 2 / 1e6},
        "corridor": {"cells": int(corridor.sum()), "length_m": float(profile["chainage"][-1]),
                     "buffer_m": site.corridor_buffer_m, "mapped_water_cells_outside_buffer": excluded,
                     "width_range_m": [float(widths.min()), float(widths.max())],
                     "reference_surface_m": [float(levels[0]), float(levels[-1])], "slope": profile["slope"]},
        "inlet": inlet,
        "downstream": {"side": outlet, "type": "FREE", "slope": profile["slope"],
                       "method": "monotone mapped-water surface drop divided by centerline distance; assumption, not surveyed normal slope"},
    }
    record = {
        "summary": summary,
        "scenario_sha256_without_inflow": scenario_hash(s),
        "domain": {"snapped_outlet": domain["snapped_outlet"], "catchment_status": domain["catchment_status"]},
        "inputs": {kind: checked_asset(kind, site.id)[0]["sha256"] for kind in REQUIRED},
        "files": {path.name: file_hash(path) for path in sorted(geometry_dir.glob("*")) if path.suffix in {".tif", ".npy"}},
        "profile": [{"chainage_m": float(c), "width_m": float(w), "reference_surface_m": float(z)}
                    for c, w, z in zip(profile["centers"], widths, levels)],
        "centerline_grid_rows_columns": profile["path_rc"].tolist(),
        "roughness": {str(k): v for k, v in MANNING.items()},
        "awaiting": f"The WAPDA daily {site.record_quantity} at {site.name}. Bed lowering uses Manning normal depth at its first "
                    "value, so the channel is conditioned only when the case is built.",
    }
    write_json(geometry_dir / "geometry.json", record)
    (geometry_dir / "REVIEW.md").write_text(
        f"# {site.name} ({site.title}) geometry: preparation review\n\n"
        "Exploratory and uncalibrated. Nothing here computes water.\n\n"
        f"- Grid: {dims[1]} x {dims[0]} cells at {MESH_M} m in {crs}, inside the app's 20 km {site.name} window. "
        f"The {site.inlet} edge is moved to {site.inlet_edge}: {site.inlet_edge_reason}\n"
        + (f"- Mapped water farther than {site.corridor_buffer_m:.0f} m from the major HydroRIVERS channel ({excluded} cells: "
           "canals and minor tributaries) is left out of the corridor; the unmasked map is kept.\n" if site.corridor_buffer_m else "")
        + f"- Mapped water: WorldCover >= {WATER_FRACTION:.0%} water fraction; one connected {site.inlet}-to-{outlet} corridor of "
        f"{int(corridor.sum())} cells, about {profile['chainage'][-1] / 1000:.1f} km along its centerline.\n"
        f"- Upstream boundary: the corridor cells on the {site.inlet} edge nearest the HydroRIVERS entry, {inlet['width_m']:.0f} m wide.\n"
        f"- Downstream boundary: free outflow on the {outlet} edge at the mapped-water surface slope, {profile['slope']:.7f}.\n"
        "- Not yet done: bed lowering (needs the first boundary value), boundary file, engine project and binding.\n",
        encoding="utf-8")
    return record


# --- Inflow from the WAPDA daily record -------------------------------------

def daily_record(site):
    """The WAPDA daily values for the site, with the documented time of day, as boundary rows."""
    from .observations import TABLE
    if not TABLE.is_file():
        raise ValueError("The observed-flow table is missing; run python -m server.observations build first.")
    hour, minute = (int(part) for part in site.record_local_time.split(":"))
    rows = []
    with TABLE.open(encoding="utf-8", newline="") as stream:
        for row in csv.DictReader(stream):
            if row["station_id"] != site.record_station or row["quantity"] != site.record_quantity or row["source"] != WAPDA_SOURCE:
                continue
            day = datetime.fromisoformat(row["date"]).replace(hour=hour, minute=minute, tzinfo=PKT)
            rows.append({"time": day.astimezone(timezone.utc).isoformat(), "station_id": site.id,
                         "discharge_m3s": row["discharge_m3s"],
                         "source": f"{WAPDA_SOURCE}, {row['source_line'] or row['page']}: {row['document']} "
                                   f"({row['reported_as']}; {site.record_definition}, placed at {site.record_local_time} PKT)",
                         "value_type": "observed"})
    if not rows:
        raise ValueError(f"No WAPDA daily {site.record_quantity} rows for {site.record_station}.")
    return sorted(rows, key=lambda r: r["time"])


def register_inflow(site):
    rows = daily_record(site)
    path = site.site_dir / "inflow" / f"{site.id}-wapda-daily-{site.record_quantity}-2022.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["time", "station_id", "discharge_m3s", "source", "value_type"])
        writer.writeheader()
        writer.writerows(rows)
    return register("inflow", path, f"{WAPDA_SOURCE}; {WAPDA_PAGE}",
                    "WAPDA public river-flow data; cite WAPDA", f"WAPDA daily {site.record_quantity}, {site.name} 2022 "
                    f"({site.record_definition})", site=site.id)


def boundary_series(site):
    """The registered boundary, checked for window coverage and daily continuity. Never filled in."""
    asset, path = checked_asset("inflow", site.id)
    start, end = _utc(site.start), _utc(site.end)
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = [row for row in csv.DictReader(stream) if row["station_id"] == site.id]
    if not rows:
        raise ValueError(f"The registered inflow has no rows for station_id {site.id!r}.")
    series = sorted((_utc(row["time"]), float(row["discharge_m3s"])) for row in rows)
    times = [item[0] for item in series]
    if times[0] > start or times[-1] < end:
        raise ValueError(f"The {site.name} boundary must cover {start.isoformat()} to {end.isoformat()}; "
                         f"it covers {times[0].isoformat()} to {times[-1].isoformat()}.")
    first = max(i for i, t in enumerate(times) if t <= start)
    last = min(i for i, t in enumerate(times) if t >= end)
    window = series[first:last + 1]
    gaps = [(b[0] - a[0]).total_seconds() / 3600 for a, b in zip(window, window[1:])]
    if gaps and max(gaps) > MAX_GAP_HOURS:
        worst = max(range(len(gaps)), key=gaps.__getitem__)
        raise ValueError(f"The {site.name} boundary has a {gaps[worst]:.1f} h gap after {window[worst][0].isoformat()}; "
                         f"at most {MAX_GAP_HOURS} h (one daily value per day) is accepted.")
    return [item[0] for item in window], np.array([item[1] for item in window]), asset


# --- Engine project -----------------------------------------------------------

def _checked_geometry(site):
    geometry = read_json(site.geometry_dir / "geometry.json")
    if not geometry:
        raise ValueError(f"Prepare the {site.name} geometry first: python -m server.{site.id} geometry")
    current = {kind: checked_asset(kind, site.id)[0]["sha256"] for kind in REQUIRED}
    if geometry["inputs"] != current or any(file_hash(site.geometry_dir / name) != digest for name, digest in geometry["files"].items()):
        raise ValueError(f"{site.name} inputs or geometry files changed; prepare the geometry again.")
    return geometry, current


def _write_project(site, project, s, times, flows, geometry, sim_seconds=None):
    """Condition the channel at the first boundary value and write the engine inputs."""
    from .channel import condition_channel
    from .screening import _ascii, _tiff
    import rasterio
    crs, _, bounds, affine, dims = _grid(site, s)
    with rasterio.open(site.geometry_dir / "unconditioned-terrain.tif") as src:
        raw_dem = src.read(1)
    with rasterio.open(site.geometry_dir / "channel-water-fraction.tif") as src:
        fraction = src.read(1)
    with rasterio.open(site.geometry_dir / "floodplain-roughness.tif") as src:
        roughness = src.read(1)
    surface = np.load(site.geometry_dir / "water-surface-reference.npy")
    start = s.time.start
    # The warm-up holds the boundary value at the event start constant, so the
    # river is steady when the event begins. Daily values rarely fall exactly on
    # the start, so the value there is interpolated between the two around it,
    # as the engine itself would. Earlier ordinates are not written: they would
    # change the flow during the last hours of the warm-up.
    offsets = np.array([(time - start).total_seconds() for time in times])
    baseflow = float(np.interp(0.0, offsets, flows))
    event = [(offset, float(discharge)) for offset, discharge in zip(offsets, flows) if offset > 0]
    dem_values, water, centerline, channel = condition_channel(raw_dem.copy(), fraction, surface, affine, baseflow, site.inlet)
    with rasterio.open(site.geometry_dir / "channel-mask.tif") as src:
        if not np.array_equal(src.read(1) > 0, water):
            raise ValueError("The conditioned corridor differs from the prepared geometry.")
    roughness = roughness.copy()
    roughness[water] = CHANNEL_MANNING_N
    inlet = geometry["summary"]["inlet"]
    slope = geometry["summary"]["downstream"]["slope"]
    outlet = OPPOSITE[site.inlet]
    edge_low, edge_high = _edge_span(outlet, bounds)
    project.mkdir(parents=True, exist_ok=True)
    _tiff(project / "unconditioned-terrain.tif", raw_dem, affine, crs, "m EGM2008")
    _tiff(project / "channel-mask.tif", water.astype("float32"), affine, crs, "boolean")
    _tiff(project / "channel-lowering.tif", raw_dem - dem_values, affine, crs, "m estimated bed correction")
    _tiff(project / "computational-terrain.tif", dem_values, affine, crs, "m EGM2008")
    write_json(project / "channel-geometry.json", {**channel, "centerline_grid_rows_columns": centerline.tolist()})
    _ascii(project / "terrain.asc", dem_values, affine)
    _ascii(project / "roughness.asc", roughness, affine)
    (project / "terrain.prj").write_text(rasterio.crs.CRS.from_string(crs).to_wkt(), encoding="utf-8")
    (project / "boundaries.bci").write_text(
        f"{site.inlet} {inlet['low']:.3f} {inlet['high']:.3f} QVAR boundary\n"
        f"{outlet} {edge_low:.3f} {edge_high:.3f} FREE {slope:.9f}\n", encoding="ascii")
    width = inlet["width_m"]
    with (project / "inflow.bdy").open("w", encoding="ascii", newline="\n") as stream:
        # Floodplain QVAR is discharge per unit width (m2/s), not total m3/s.
        stream.write(f"{site.name} WAPDA daily {site.record_quantity} divided by {width:.3f} m inlet width; "
                     f"constant-flow warm-up at the event-start value first\nboundary\n{len(event) + 2} seconds\n")
        stream.write(f"{baseflow / width:.12f} 0.000\n")
        stream.write(f"{baseflow / width:.12f} {WARMUP_SECONDS:.3f}\n")
        for offset, discharge in event:
            stream.write(f"{discharge / width:.12f} {WARMUP_SECONDS + offset:.3f}\n")
    gauge = gauge_sections(project / f"{site.id}.gauge", outlet, bounds, dims, MESH_M)
    duration = sim_seconds or WARMUP_SECONDS + (s.time.end - start).total_seconds()
    (project / "screen.par").write_text(
        f"DEMfile terrain.asc\nmanningfile roughness.asc\nresroot {site.id}\ndirroot output\nsim_time {duration:.3f}\ninitial_tstep 20\n"
        f"massint 3600\nsaveint 3600\nacceleration\nbcifile boundaries.bci\nbdyfile inflow.bdy\ngaugefile {site.id}.gauge\n",
        encoding="ascii")
    return {"crs": crs, "bounds": bounds, "dims": dims, "channel": channel, "centerline": centerline, "water": water,
            "baseflow": baseflow, "width": width, "gauge": gauge}


def build_lisflood(site):
    """Condition the channel, write and bind the LISFLOOD project from the registered daily boundary."""
    from .domain import prepare_domain
    from .store import scenario_hash
    from .worker import bind, preflight, runtimes
    times, flows, inflow = boundary_series(site)
    s = scenario(site, inflow_sha256=inflow["sha256"])
    geometry, current = _checked_geometry(site)
    engine = Path(runtimes()["lisflood_fp_exe"])
    if not engine.is_file():
        raise ValueError("LISFLOOD-FP is not installed/configured.")
    domain = prepare_domain(s)
    fingerprint = hashlib.sha256(json.dumps({"format": site.format, "inputs": current, "inflow": inflow["sha256"],
        "geometry": geometry["files"], "engine": file_hash(engine)}, sort_keys=True).encode()).hexdigest()
    project = site.lisflood_dir / fingerprint[:12] / "project"
    written = _write_project(site, project, s, times, flows, geometry)
    outlet = OPPOSITE[site.inlet]
    config = {"format": site.format, "site": site.id, "resroot": site.id, "scenario_sha256": scenario_hash(s),
        "source_terrain_sha256": domain["clips"]["dem"]["sha256"], "computational_terrain_sha256": file_hash(project / "computational-terrain.tif"),
        "inflow_asset_sha256": inflow["sha256"], "warmup_seconds": WARMUP_SECONDS, "baseflow_m3s": written["baseflow"],
        "channel_geometry": written["channel"], "channel_geometry_sha256": file_hash(project / "channel-geometry.json"),
        "channel_mask_sha256": file_hash(project / "channel-mask.tif"), "engine_sha256": file_hash(engine),
        "grid": {"crs": written["crs"], "shape": list(written["dims"]), "cell_m": MESH_M, "bounds": list(written["bounds"])},
        "upstream": {**geometry["summary"]["inlet"], "station_id": site.id, "units_in_bdy": "m2/s", "max_gap_hours": MAX_GAP_HOURS,
                     "record": f"WAPDA daily {site.record_quantity} ({site.record_definition}), placed at {site.record_local_time} PKT"},
        "downstream": geometry["summary"]["downstream"],
        "gauge": {"station_id": f"{site.id}-{outlet.lower()}-edge", **written["gauge"],
                  "method": f"sum of signed one-cell section outputs toward the {outlet} edge across the whole grid; modelled outflow, not a gauge"},
        "gauge_comparison": "Modelled outflow near the outlet edge only; no downstream observations exist inside the window, so no skill scores.",
        "validation_status": f"Exploratory below-structure screening forced by daily values; uncalibrated, no downstream gauge or flood-extent validation",
        "roughness": geometry["roughness"], "channel_manning_n": CHANNEL_MANNING_N, "limitations": list(site.limitations), "massint_seconds": 3600}
    write_json(project / site.marker, config)
    (project / "REVIEW.md").write_text(f"# {site.name} ({site.title}) LISFLOOD-FP case: preparation review\n\n" + "\n\n".join(site.limitations)
        + f"\n\nBoundary: {len(times)} WAPDA daily values ({site.record_definition}, placed at {site.record_local_time} PKT), "
        f"divided by the {written['width']:.0f} m inlet width. The engine interpolates linearly between them, so peaks shorter than "
        "a day are absent. This is a preparation review, not independent expert validation.\n", encoding="utf-8")
    write_json(project.parent / "scenario.json", s.model_dump(mode="json"))
    bind(s, project, "screen.par", str(project / "REVIEW.md"))
    check = preflight(s)
    case = {"fingerprint": fingerprint, "label": site.label, "scenario": s.model_dump(mode="json"),
            "project": str(project), "limitations": list(site.limitations), "ready": check["ready"]}
    if not case["ready"]:
        raise ValueError(f"Prepared {site.name} case failed preflight: {[c for c in check['checks'] if not c['passed']]}")
    write_json(site.lisflood_dir / "case.json", case)
    return case


def smoke(site, discharge_m3s, hours_after_warmup=6):
    """Numerical check of the real geometry with a constant TEST flow. Never bound or published."""
    import os
    import subprocess
    from uuid import uuid4
    from .channel import warmup_review
    from .worker import runtimes
    geometry, _ = _checked_geometry(site)
    s = scenario(site)
    folder = site.site_dir / "smoke" / uuid4().hex[:8]
    times = [s.time.start, s.time.start + timedelta(hours=hours_after_warmup)]
    flows = np.array([float(discharge_m3s)] * 2)
    total = WARMUP_SECONDS + hours_after_warmup * 3600
    written = _write_project(site, folder, s, times, flows, geometry, sim_seconds=total)
    (folder / "SMOKE-TEST-ONLY.txt").write_text(
        f"Numerical smoke test with a constant test flow of {discharge_m3s} m3/s. Not a 2022 value, not bound, never published.\n",
        encoding="utf-8")
    with (folder / "engine.log").open("w") as log:
        run = subprocess.run([runtimes()["lisflood_fp_exe"], "screen.par"], cwd=folder, env={**os.environ, "OMP_NUM_THREADS": "2"},
                             stdout=log, stderr=subprocess.STDOUT, timeout=3600 * 3)
    if run.returncode:
        raise RuntimeError(f"LISFLOOD-FP exited with {run.returncode}; see {folder / 'engine.log'}")
    mass = np.loadtxt(folder / "output" / f"{site.id}.mass", skiprows=1, ndmin=2)
    sections = np.loadtxt(folder / "output" / f"{site.id}.discharge", skiprows=3, ndmin=2)
    first_index = int(np.flatnonzero(mass[:, 0] >= WARMUP_SECONDS)[0])
    depth = np.loadtxt(sorted((folder / "output").glob(f"{site.id}-*.wd"))[first_index], skiprows=6, ndmin=2)
    try:
        review = warmup_review(mass, sections, depth, written["water"], written["centerline"], WARMUP_SECONDS,
                               float(discharge_m3s), site.inlet)
    except ValueError as exc:
        review = {"passed": False, "detail": str(exc)}
    result = {"folder": str(folder), "test_flow_m3s": float(discharge_m3s), "completed_seconds": float(mass[-1, 0]),
              "requested_seconds": total, "relative_mass_error": float(abs(mass[:, 10]).sum() / max(float(np.trapezoid(mass[:, 6], mass[:, 0])), 1)),
              "maximum_depth_m": float(depth.max()), "wet_area_km2_at_5cm": float((depth > .05).sum() * MESH_M ** 2 / 1e6),
              "warmup_review": review, "note": "Numerical smoke test only; not a result."}
    write_json(folder / "smoke-review.json", result)
    return result


def prepared_cases(site):
    case = read_json(site.lisflood_dir / "case.json")
    return [case] if case and case.get("ready") else []


def status(site):
    """What is ready for the site's model, and what is still missing."""
    inputs = {}
    for kind in REQUIRED + ["inflow"]:
        try:
            asset, _ = checked_asset(kind, site.id)
            inputs[kind] = {"ready": True, "product": asset["product"], "sha256": asset["sha256"]}
        except ValueError as exc:
            inputs[kind] = {"ready": False, "detail": str(exc)}
    geometry = read_json(site.geometry_dir / "geometry.json")
    return {
        "site": site.id,
        "inputs": inputs,
        "geometry": {"ready": bool(geometry) and geometry.get("inputs") == {k: v.get("sha256") for k, v in inputs.items() if k in REQUIRED},
                     **({"summary": geometry["summary"]} if geometry else {})},
        "boundary": {"record": f"WAPDA daily {site.record_quantity} at {site.name} ({site.record_definition})",
                     "window": [site.start, site.end], "max_gap_hours": MAX_GAP_HOURS,
                     "register": f"python -m server.{site.id} inflow"},
        "ready_to_build_lisflood": all(item["ready"] for item in inputs.values()) and bool(geometry),
        "lisflood_case": bool(prepared_cases(site)),
        "hec_ras": "Not prepared yet: the mesh and boundary lines are built after the LISFLOOD case runs.",
        "catalog_keys": sorted(assets(site.id)),
    }


def main(site):
    parser = argparse.ArgumentParser(prog=f"python -m server.{site.id}", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    get = sub.add_parser("acquire", help=f"Download/clip {site.name} inputs into the {site.name} catalog")
    get.add_argument("kinds", nargs="*", help=", ".join(TASKS) + " (default: all)")
    sub.add_parser("geometry", help="Prepare the domain, grid and mapped-water corridor (no inflow used)")
    sub.add_parser("inflow", help="Build and register the boundary from the WAPDA daily record")
    sub.add_parser("build", help="Build and bind the LISFLOOD case from the registered boundary")
    test = sub.add_parser("smoke", help="Numerical check of the geometry with a constant TEST flow (never published)")
    test.add_argument("discharge_m3s", type=float)
    sub.add_parser("status", help="Report what is ready and what is still missing")
    args = parser.parse_args()
    if args.command == "acquire":
        unknown = [kind for kind in args.kinds if kind not in TASKS]
        if unknown:
            parser.error(f"Unknown inputs {unknown}; choose from {sorted(TASKS)}")
        result = acquire(site, args.kinds or None)
    elif args.command == "geometry":
        result = prepare_geometry(site)
        result = {key: result[key] for key in ["summary", "domain", "awaiting"]}
    elif args.command == "inflow":
        result = register_inflow(site)
    elif args.command == "smoke":
        result = smoke(site, args.discharge_m3s)
    elif args.command == "build":
        result = {key: value for key, value in build_lisflood(site).items() if key != "scenario"}
    else:
        result = status(site)
    print(json.dumps(result, indent=2, ensure_ascii=False))
