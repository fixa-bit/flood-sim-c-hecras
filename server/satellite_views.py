"""Real satellite pictures of the Nowshera 2022 flood, for checking model playback by eye.

Run `python -m server.satellite_views build`.

For every free scene over the model window (Sentinel-2 / Landsat true colour,
Sentinel-1 radar) this writes, on the same EPSG:4326 footprint as the published
model overlays:
- image.png: what the satellite saw (true colour; radar as grey backscatter,
  where open water is dark);
- water.png: the satellite water map used for scoring (100 m cells), translucent cyan.
Plus index.json describing the scenes. A pre-flood Sentinel-2 scene (13 Aug) is
included as a reference picture of the normal river; it is outside the model period.

The API (/api/results/{id}/satellite) pairs each scene with the nearest model frame
and scores it; see scene_report(). Imagery is read window-only from Microsoft Planetary
Computer with its free anonymous tokens. Contains modified Copernicus Sentinel data 2022
and Landsat data courtesy of the U.S. Geological Survey.
"""
import argparse
from datetime import datetime
import json
from pathlib import Path

import httpx
import numpy as np
from PIL import Image
import rasterio
from rasterio.transform import from_bounds
from rasterio.warp import Resampling, reproject, transform_bounds
from rasterio.windows import from_bounds as window_from_bounds

from . import nowshera_validation as v
from . import satellite
from .store import ROOT, read_json, write_json

SITE = "nowshera-2022"
VIEWS = ROOT / "results" / "_satellite" / SITE  # served at /outputs/_satellite/...
URL = f"/outputs/_satellite/{SITE}"
PIXELS_WIDE = 900
SCENES = [  # id, collection, date, mask folder (None: no water map), reference only
    ("2022-08-13-sentinel-2", "sentinel-2-l2a", "2022-08-13", None, True),
    ("2022-08-23-sentinel-2", "sentinel-2-l2a", "2022-08-23", None, False),
    ("2022-08-24-sentinel-1", "sentinel-1-rtc", "2022-08-24", "2022-08-24-sentinel-1", False),
    ("2022-08-25-sentinel-1", "sentinel-1-rtc", "2022-08-25", "2022-08-25-sentinel-1", False),
    ("2022-08-28-sentinel-2", "sentinel-2-l2a", "2022-08-28", "2022-08-28-sentinel-2-l2a", False),
    ("2022-08-29-landsat-8", "landsat-c2-l2", "2022-08-29", "2022-08-29-landsat-c2-l2", False),
    ("2022-08-31-sentinel-2", "sentinel-2-l2a", "2022-08-31", "2022-08-31-sentinel-2-l2a", False),
    ("2022-09-02-sentinel-2", "sentinel-2-l2a", "2022-09-02", "2022-09-02-sentinel-2-l2a", False),
    ("2022-09-05-sentinel-1", "sentinel-1-rtc", "2022-09-05", "2022-09-05-sentinel-1", False),
]
# Daily NASA MODIS pictures (GIBS WMS, free, no account): coarse (250-500 m) but one each
# morning (Terra) and early afternoon (Aqua). Bands 7-2-1: water dark blue, vegetation green,
# bare/built land pink-brown; NASA's usual flood view. Overpass times are approximate
# (about 10:30 and 13:30 local solar time at 72 E = 05:42 and 08:42 UTC).
GIBS = ("https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi?SERVICE=WMS&REQUEST=GetMap&VERSION=1.3.0"
        "&LAYERS={layer}&STYLES=&CRS=EPSG:4326&BBOX={s},{w},{n},{e}&WIDTH={width}&HEIGHT={height}&FORMAT=image/jpeg&TIME={date}")
DAILY = [("terra", "MODIS_Terra_CorrectedReflectance_Bands721", "05:42", "MODIS Terra (daily)"),
         ("aqua", "MODIS_Aqua_CorrectedReflectance_Bands721", "08:42", "MODIS Aqua (daily)")]
DAILY_DAYS = ("2022-08-19", "2022-09-05")
SENSOR = {"sentinel-2-l2a": "Sentinel-2", "landsat-c2-l2": "Landsat", "sentinel-1-rtc": "Sentinel-1 radar"}


def footprint():
    """The model overlays' EPSG:4326 bounds (any published Nowshera frame)."""
    m = v.manifest(v.CASES["LISFLOOD-FP (100 m screening)"])
    west, south, east, north = m["frames"][0]["fields"]["depth"]["bounds"]
    height = round(PIXELS_WIDE * (north - south) / (east - west) / np.cos(np.radians((north + south) / 2)))
    return [west, south, east, north], (height, PIXELS_WIDE)


def _read(href, token, bounds, shape, resampling=Resampling.bilinear):
    out = np.full(shape, np.nan, "float32")
    dst = from_bounds(*bounds, shape[1], shape[0])
    with rasterio.Env(GDAL_HTTP_TIMEOUT=90, GDAL_HTTP_MAX_RETRY=3, GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
        with rasterio.open(href + "?" + token) as src:
            b = transform_bounds("EPSG:4326", src.crs, *bounds)
            window = window_from_bounds(*b, transform=src.transform).round_offsets().round_lengths()
            data = src.read(1, window=window, boundless=True, fill_value=0).astype("float32")
            data[data == 0] = np.nan
            reproject(data, out, src_transform=src.window_transform(window), src_crs=src.crs, src_nodata=np.nan,
                      dst_transform=dst, dst_crs="EPSG:4326", dst_nodata=np.nan, resampling=resampling)
    return out


def _mosaic(items, bands, token, bounds, shape):
    layers = [np.full(shape, np.nan, "float32") for _ in bands]
    for item in items:
        parts = [_read(item["assets"][b]["href"], token, bounds, shape) for b in bands]
        fill = np.isnan(layers[0]) & np.isfinite(parts[0])
        for layer, part in zip(layers, parts):
            layer[fill] = part[fill]
    return layers


def picture(collection, date, bounds, shape):
    """RGB uint8 picture and acquisition metadata."""
    if collection == "sentinel-1-rtc":
        items = satellite._items(date)
        token = httpx.get(satellite.TOKEN_URL, timeout=30).json()["token"]
        (vv,) = _mosaic(items, ["vv"], token, bounds, shape)
        db = 10 * np.log10(vv)
        grey = np.clip((db + 25) / 25, 0, 1)
        rgb = np.stack([grey] * 3, axis=-1)
    else:
        items = v._search(collection, date, [bounds[0], bounds[1], bounds[2], bounds[3]])
        token = httpx.get(v.TOKEN.format(collection), timeout=30).json()["token"]
        if collection == "sentinel-2-l2a":
            offset = -1000.0 if float(items[0]["properties"].get("s2:processing_baseline", "0")) >= 4 else 0.0
            r, g, b = [(x + offset) / 10000 for x in _mosaic(items, ["B04", "B03", "B02"], token, bounds, shape)]
        else:
            r, g, b = [x * 2.75e-5 - .2 for x in _mosaic(items, ["red", "green", "blue"], token, bounds, shape)]
        # One fixed stretch for every optical scene, so scenes compare fairly.
        rgb = np.clip(np.stack([r, g, b], axis=-1) / .28, 0, 1) ** (1 / 1.25)
    rgb = np.nan_to_num(rgb, nan=0.0)
    times = sorted(i["properties"]["datetime"] for i in items)
    platform = items[0]["properties"].get("platform", "")
    sensor = SENSOR[collection] if collection != "landsat-c2-l2" else platform.replace("landsat-", "Landsat ")
    return (rgb * 255).astype("uint8"), {"time": times[0].replace("Z", "+00:00"), "sensor": sensor, "items": [i["id"] for i in items]}


def to_4326_png(values, colors, path, bounds, src_transform, src_crs):
    """Class raster on the model grid -> RGBA PNG on the overlay footprint (nearest, like the model overlays)."""
    affine_w = round(values.shape[1] * 1.05)
    affine_h = round(values.shape[0] * 1.05)
    out = np.full((affine_h, affine_w), 255, "uint8")
    reproject(values, out, src_transform=src_transform, src_crs=src_crs, src_nodata=None,
              dst_transform=from_bounds(*bounds, affine_w, affine_h), dst_crs="EPSG:4326", dst_nodata=255,
              resampling=Resampling.nearest)
    rgba = np.zeros(out.shape + (4,), "uint8")
    for value, color in colors.items():
        rgba[out == value] = color
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgba).save(path)


def build():
    bounds, shape = footprint()
    VIEWS.mkdir(parents=True, exist_ok=True)
    g = v.grid()
    index = {"site": SITE, "bounds": bounds, "model_grid": {"bounds": g["bounds"], "cell": g["cell"], "crs": g["crs"]},
             "attribution": "Contains modified Copernicus Sentinel data 2022; Landsat data courtesy of the U.S. Geological Survey. "
                            "Read from Microsoft Planetary Computer.", "scenes": []}
    for scene_id, collection, date, mask_folder, reference in SCENES:
        folder = VIEWS / scene_id
        folder.mkdir(parents=True, exist_ok=True)
        rgb, meta = picture(collection, date, bounds, shape)
        Image.fromarray(rgb).save(folder / "image.jpg", quality=88)
        entry = {"id": scene_id, "kind": "radar" if collection == "sentinel-1-rtc" else "optical", "reference": reference,
                 **meta, "image": {"url": f"{URL}/{scene_id}/image.jpg", "bounds": bounds}}
        if mask_folder:
            mask_path = v.OUT / mask_folder / "observed-extent.tif"
            with rasterio.open(mask_path) as src:
                mask, transform, crs = src.read(1), src.transform, src.crs
            to_4326_png(mask, {1: (0, 229, 255, 150)}, folder / "water.png", bounds, transform, crs)
            entry["water"] = {"url": f"{URL}/{scene_id}/water.png", "bounds": bounds}
            entry["mask"] = str(mask_path.relative_to(ROOT).as_posix())
        index["scenes"].append(entry)
        print(scene_id, meta["time"], meta["sensor"])
    from datetime import date, timedelta
    day, last = date.fromisoformat(DAILY_DAYS[0]), date.fromisoformat(DAILY_DAYS[1])
    while day <= last:
        for name, layer, clock, label in DAILY:
            scene_id = f"{day.isoformat()}-modis-{name}"
            folder = VIEWS / scene_id
            folder.mkdir(parents=True, exist_ok=True)
            w, s_, e, n = bounds
            url = GIBS.format(layer=layer, s=s_, w=w, n=n, e=e, width=600, height=round(600 * shape[0] / shape[1]), date=day.isoformat())
            response = httpx.get(url, timeout=90)
            response.raise_for_status()
            if not response.headers.get("content-type", "").startswith("image/"):
                raise ValueError(f"GIBS returned {response.headers.get('content-type')} for {scene_id}")
            (folder / "image.jpg").write_bytes(response.content)
            pixels = np.asarray(Image.open(folder / "image.jpg").convert("L"), dtype=float)
            if pixels.mean() < 8:  # no swath over the window that day
                continue
            index["scenes"].append({"id": scene_id, "kind": "daily", "reference": False, "approximate_time": True,
                                    "time": f"{day.isoformat()}T{clock}:00+00:00", "sensor": label,
                                    "items": [f"NASA GIBS {layer} {day.isoformat()}"], "source": url,
                                    "image": {"url": f"{URL}/{scene_id}/image.jpg", "bounds": bounds}})
        day += timedelta(days=1)
    index["scenes"].sort(key=lambda x: x["time"])
    index["attribution"] += " Daily MODIS imagery: NASA EOSDIS GIBS (Terra/Aqua Corrected Reflectance, bands 7-2-1)."
    write_json(VIEWS / "index.json", index)
    return index


AGREEMENT_COLORS = {1: (37, 110, 235, 200), 2: (255, 170, 0, 220), 3: (230, 40, 60, 210)}


def scene_report(result_id):
    """Scenes for one published result, each paired with its nearest frame and scored."""
    index = read_json(VIEWS / "index.json")
    result = read_json(ROOT / "results" / result_id / "manifest.json")
    if not index or not result or not result.get("frames"):
        return {"available": False, "scenes": []}
    bounds = result["frames"][0]["fields"]["depth"]["bounds"]
    if any(abs(a - b) > 1e-6 for a, b in zip(bounds, index["bounds"])):
        return {"available": False, "scenes": []}
    g = v.grid()
    transform = rasterio.transform.from_origin(g["bounds"][0], g["bounds"][3], g["cell"], g["cell"])
    times = [datetime.fromisoformat(f["time"]) for f in result["frames"]]
    scenes = []
    for scene in index["scenes"]:
        when = datetime.fromisoformat(scene["time"])
        nearest = min(range(len(times)), key=lambda i: abs(times[i] - when))
        offset_h = (times[nearest] - when).total_seconds() / 3600
        entry = {**{k: scene[k] for k in ("id", "kind", "reference", "time", "sensor", "image")},
                 "approximate_time": bool(scene.get("approximate_time")),
                 "water": scene.get("water"), "frame_index": nearest, "frame_time": result["frames"][nearest]["time"],
                 "frame_offset_h": round(offset_h, 2), "inside_model_period": times[0] <= when <= times[-1], "scores": None}
        if scene.get("mask") and entry["inside_model_period"]:
            with rasterio.open(ROOT / scene["mask"]) as src:
                observed = src.read(1)
            depth, _, _ = v.frame_at(result, when)
            sc = v.scores(depth, observed, g)
            valid, obs, sim = observed != 255, observed == 1, depth > v.WET_DEPTH_M
            classes = np.zeros(observed.shape, "uint8")
            classes[valid & obs & sim] = 1
            classes[valid & obs & ~sim] = 2
            classes[valid & ~obs & sim] = 3
            path = VIEWS / "agreement" / result_id / f"{scene['id']}.png"
            if not path.exists():
                to_4326_png(classes, AGREEMENT_COLORS, path, index["bounds"], transform, g["crs"])
            entry["agreement"] = {"url": f"{URL}/agreement/{result_id}/{scene['id']}.png", "bounds": index["bounds"]}
            entry["scores"] = {"csi": sc["floodplain"]["csi"], "pod": sc["floodplain"]["pod"], "far": sc["floodplain"]["far"],
                               "observed_km2": sc["observed_wet_km2"], "model_km2": sc["model_wet_km2_where_observed"]}
        scenes.append(entry)
    return {"available": True, "attribution": index["attribution"], "scenes": scenes}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["build", "report"])
    parser.add_argument("result", nargs="?")
    args = parser.parse_args()
    out = build() if args.command == "build" else scene_report(args.result)
    print(json.dumps(out, indent=1)[:3000])


if __name__ == "__main__":
    main()
