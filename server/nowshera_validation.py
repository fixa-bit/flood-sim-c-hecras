"""Check the published Nowshera 2022 flood cases against what was observed. Run `python -m server.nowshera_validation`.

Two independent checks, neither of which feeds the models:

1. River flow at Nowshera. Each case's hydrograph is paired with the FFC 06:00 PKT
   readings and the WAPDA daily values in workspace/observations/observed-daily-2022.csv.
   Scores are given for every pair, and separately for the eight readings withheld
   from the HEC-HMS inflow calibration (the manifests' own metrics).
2. Flood extent. Water maps on the model's own 100 m grid from every free satellite
   scene over the model window during the event:
   - Sentinel-1 RTC radar (server/satellite.py, unchanged method);
   - Sentinel-2 L2A and Landsat 8/9 Collection 2 L2 optical, water = MNDWI > 0
     (green vs SWIR 1.6 um, robust to sediment-laden water), clouds, cloud shadow,
     snow and missing data excluded from the per-scene QA layers.
   Terrain exclusions match the radar method (slope > 10 deg, > 15 m above the
   nearest mapped water); built-up cells are excluded for radar only, since optical
   sensors see water between buildings.
   Each mask is compared with the case frame nearest the acquisition, wet = depth > 0.05 m,
   in three zones like the Warsak check: the whole window; the Kabul floodplain zone
   (<= 10 m above the channel, <= 3 km from it); and the floodplain without the
   always-wet channel.

All imagery is read window-only from Microsoft Planetary Computer with its free anonymous
tokens. Outputs: workspace/validation/nowshera-2022/.
"""
from datetime import datetime, timedelta, timezone
import csv
import json
import math
from pathlib import Path

import httpx
import numpy as np
import rasterio
from rasterio.transform import from_origin
from rasterio.warp import Resampling, reproject, transform_bounds
from rasterio.windows import from_bounds
from scipy.ndimage import binary_dilation, distance_transform_edt

from . import satellite
from .metrics import extent_metrics
from .store import ROOT, write_json

OUT = ROOT / "validation" / "nowshera-2022"
CASES = {
    "HEC-RAS 2D (full SWE, 200 m mesh)": "nowshera-hecras-0b012877-f7bc61d16eb7",
    "HEC-RAS 2D zoned roughness": "nowshera-hecras-zoned-87781e7f-78d799cd2d0c",
    "LISFLOOD-FP (100 m screening)": "nowshera-public-screen-e2791a7a-0cd25033bc97",
}
GEOMETRY = ROOT / "jobs" / "c5eaf4c13cd14cb7a005c416f0783313" / "model"  # 100 m grid shared by all three cases
WET_DEPTH_M = .05
ZONE_HEIGHT_M, ZONE_DISTANCE_M = 10.0, 3000.0
MNDWI_THRESHOLD = 0.0
STAC = "https://planetarycomputer.microsoft.com/api/stac/v1"
TOKEN = "https://planetarycomputer.microsoft.com/api/sas/v1/token/{}"
OPTICAL = [  # every scene over the window, 20 Aug - 5 Sep 2022, under 15% tile cloud
    ("sentinel-2-l2a", "2022-08-28"), ("landsat-c2-l2", "2022-08-29"), ("landsat-c2-l2", "2022-08-30"),
    ("sentinel-2-l2a", "2022-08-31"), ("sentinel-2-l2a", "2022-09-02"),
]
RADAR = ["2022-08-24", "2022-08-25", "2022-09-05"]


def grid():
    with rasterio.open(GEOMETRY / "channel-mask.tif") as src:
        t, shape, crs = src.transform, src.shape, src.crs.to_string()
        corridor = src.read(1) > 0
    with rasterio.open(GEOMETRY / "unconditioned-terrain.tif") as src:
        terrain = src.read(1).astype("float64")
    west, top = t.c, t.f
    bounds = (west, top - shape[0] * t.a, west + shape[1] * t.a, top)
    distance, (rows, cols) = distance_transform_edt(~corridor, return_indices=True)
    height = terrain - terrain[rows, cols]
    zone = (distance * t.a <= ZONE_DISTANCE_M) & (height <= ZONE_HEIGHT_M)
    return {"bounds": bounds, "cell": t.a, "crs": crs, "shape": shape, "corridor": corridor, "zone": zone}


# ---------- optical water masks ----------

def _search(collection, date, bbox):
    body = {"collections": [collection], "bbox": bbox, "datetime": f"{date}T00:00:00Z/{date}T23:59:59Z", "limit": 50}
    items = httpx.post(f"{STAC}/search", json=body, timeout=60).json()["features"]
    if collection == "sentinel-2-l2a":  # one item per tile: the newest processing
        by_tile = {}
        for item in sorted(items, key=lambda i: i["id"]):
            by_tile[item["properties"]["s2:mgrs_tile"]] = item
        items = list(by_tile.values())
    if not items:
        raise ValueError(f"No {collection} item on {date}.")
    return items


def _read(href, token, native, resampling):
    transform, shape, crs = native
    west, top = transform.c, transform.f
    east, bottom = west + shape[1] * satellite.NATIVE_M, top - shape[0] * satellite.NATIVE_M
    out = np.full(shape, np.nan, "float32")
    with rasterio.Env(GDAL_HTTP_TIMEOUT=90, GDAL_HTTP_MAX_RETRY=3, GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"):
        with rasterio.open(href + "?" + token) as src:
            b = transform_bounds(crs, src.crs, west, bottom, east, top)
            window = from_bounds(*b, transform=src.transform).round_offsets().round_lengths()
            data = src.read(1, window=window, boundless=True, fill_value=0).astype("float32")
            reproject(data, out, src_transform=src.window_transform(window), src_crs=src.crs, src_nodata=None,
                      dst_transform=transform, dst_crs=crs, dst_nodata=np.nan, resampling=resampling)
    return out


def optical_mask(collection, date, g, out_dir):
    west, bottom, east, top = g["bounds"]
    shape = (round((top - bottom) / satellite.NATIVE_M), round((east - west) / satellite.NATIVE_M))
    native = (from_origin(west, top, satellite.NATIVE_M, satellite.NATIVE_M), shape, g["crs"])
    from pyproj import Transformer
    to_ll = Transformer.from_crs(g["crs"], "EPSG:4326", always_xy=True)
    lon0, lat0 = to_ll.transform(west, bottom)
    lon1, lat1 = to_ll.transform(east, top)
    items = _search(collection, date, [lon0, lat0, lon1, lat1])
    token = httpx.get(TOKEN.format(collection), timeout=30).json()["token"]
    green = np.full(shape, np.nan, "float32"); swir = green.copy(); bad = np.zeros(shape, bool); seen = np.zeros(shape, bool)
    for item in items:
        a = item["assets"]
        if collection == "sentinel-2-l2a":
            offset = -1000.0 if float(item["properties"].get("s2:processing_baseline", "0")) >= 4 else 0.0
            g_ = (_read(a["B03"]["href"], token, native, Resampling.bilinear) + offset) / 10000
            s_ = (_read(a["B11"]["href"], token, native, Resampling.bilinear) + offset) / 10000
            scl = _read(a["SCL"]["href"], token, native, Resampling.nearest)
            have = np.isfinite(scl) & (scl > 0)
            cloudy = np.isin(scl, [1, 3, 8, 9, 10, 11])  # saturated, shadow, cloud med/high, cirrus, snow
        else:
            g_ = _read(a["green"]["href"], token, native, Resampling.bilinear) * 2.75e-5 - .2
            s_ = _read(a["swir16"]["href"], token, native, Resampling.bilinear) * 2.75e-5 - .2
            qa = _read(a["qa_pixel"]["href"], token, native, Resampling.nearest)
            have = np.isfinite(qa) & (qa > 1)
            q = np.nan_to_num(qa).astype("uint16")
            cloudy = ((q >> 1) & 1 | (q >> 2) & 1 | (q >> 3) & 1 | (q >> 4) & 1 | (q >> 5) & 1).astype(bool)
        take = have & ~seen
        green[take], swir[take], bad[take] = g_[take], s_[take], cloudy[take]
        seen |= have
    bad = binary_dilation(bad, iterations=3)  # 30 m buffer round cloud and shadow edges
    with np.errstate(divide="ignore", invalid="ignore"):
        mndwi = (green - swir) / (green + swir)
    anc = satellite._ancillary("nowshera", native)
    reasons = {"no_data": ~(seen & np.isfinite(mndwi)), "cloud_shadow_snow": bad,
               "steep_slope": anc["slope_deg"] > satellite.MAX_SLOPE_DEG,
               "high_above_water": anc["height_above_water_m"] > satellite.MAX_HEIGHT_ABOVE_WATER_M,
               "no_terrain": ~anc["dem_finite"]}
    usable = ~np.logical_or.reduce(list(reasons.values()))
    water = usable & (mndwi > MNDWI_THRESHOLD)
    factor = round(g["cell"] / satellite.NATIVE_M)
    observed, _, wet_fraction = satellite.aggregate(water, usable, factor)
    sensitivity = {}
    for thr in (-.1, .1):
        o, _, _ = satellite.aggregate(usable & (mndwi > thr), usable, factor)
        sensitivity[f"{thr:+.1f}"] = o
    out_dir.mkdir(parents=True, exist_ok=True)
    _write(out_dir / "observed-extent.tif", observed, g)
    _png(np.nan_to_num(green), water, ~usable, out_dir / "review.png")
    mapped = anc["mapped_water"] & usable
    times = sorted(i["properties"]["datetime"] for i in items)
    return {"sensor": "Sentinel-2 L2A" if collection == "sentinel-2-l2a" else item["properties"]["platform"].replace("landsat-", "Landsat "),
            "date": date, "time": times[0].replace("Z", "+00:00"), "items": [i["id"] for i in items],
            "method": f"MNDWI > {MNDWI_THRESHOLD}; QA cloud/shadow/snow excluded with 30 m buffer; slope and height rules as radar",
            "native": {"usable_fraction": float(usable.mean()), "excluded_by": {k: int(v.sum()) for k, v in reasons.items()},
                       "mapped_river_detected": _mean(water[mapped]),
                       "distant_land_called_water": _mean(water[usable & anc["distant_land"]])},
            "valid_cells": int((observed != 255).sum()), "wet_cells": int((observed == 1).sum())}, observed, sensitivity


def _mean(values):
    return float(values.mean()) if values.size else None


def _write(path, values, g):
    west, bottom, east, top = g["bounds"]
    with rasterio.open(path, "w", driver="GTiff", width=values.shape[1], height=values.shape[0], count=1, dtype="uint8",
                       crs=g["crs"], transform=from_origin(west, top, g["cell"], g["cell"]), nodata=255, compress="deflate") as dst:
        dst.write(values, 1)
        dst.update_tags(meaning="1 observed water, 0 observed dry, 255 not observable")


def _png(base, water, excluded, path, scale=2):
    from PIL import Image
    grey = np.clip(base / .25, 0, 1)
    rgb = np.stack([grey] * 3, axis=-1)
    rgb[excluded] = rgb[excluded] * .55 + np.array([.45, .05, .05])
    rgb[water] = np.array([.15, .45, 1.0])
    Image.fromarray((rgb[::scale, ::scale] * 255).astype("uint8")).save(path)


# ---------- model frames and scoring ----------

def manifest(result):
    return json.loads((ROOT / "results" / result / "manifest.json").read_text(encoding="utf-8"))


def frame_at(result_manifest, when):
    frames = result_manifest["frames"]
    best = min(frames, key=lambda f: abs(datetime.fromisoformat(f["time"]) - when))
    offset = (datetime.fromisoformat(best["time"]) - when).total_seconds() / 3600
    name = best["fields"]["depth"]["raster_url"].rsplit("/", 1)[-1]
    with rasterio.open(ROOT / "results" / result_manifest["id"] / name) as src:
        depth = src.read(1).astype("float64")
        depth[depth == src.nodata] = 0
    return np.nan_to_num(depth), best["time"], offset


def max_depth(result_manifest, start, end):
    peak = None
    for f in result_manifest["frames"]:
        t = datetime.fromisoformat(f["time"])
        if start <= t <= end:
            d, _, _ = frame_at(result_manifest, t)
            peak = d if peak is None else np.maximum(peak, d)
    return peak


def scores(depth, observed, g):
    valid, obs, sim = observed != 255, observed == 1, depth > WET_DEPTH_M
    return {"window": extent_metrics(obs, sim, valid), "zone": extent_metrics(obs, sim, valid & g["zone"]),
            "floodplain": extent_metrics(obs, sim, valid & g["zone"] & ~g["corridor"]),
            "observed_wet_km2": float((obs & valid).sum() * g["cell"] ** 2 / 1e6),
            "model_wet_km2_where_observed": float((sim & valid).sum() * g["cell"] ** 2 / 1e6)}


# ---------- river flow ----------

def nse(o, s):
    o, s = np.asarray(o), np.asarray(s)
    return float(1 - ((s - o) ** 2).sum() / ((o - o.mean()) ** 2).sum()) if len(o) > 1 and o.std() > 0 else None


def kge(o, s):
    o, s = np.asarray(o), np.asarray(s)
    if len(o) < 2 or o.std() == 0 or s.std() == 0:
        return None
    r = np.corrcoef(o, s)[0, 1]
    return float(1 - math.sqrt((r - 1) ** 2 + (s.std() / o.std() - 1) ** 2 + (s.mean() / o.mean() - 1) ** 2))


def flows(result_manifest):
    hydro = next(h for h in result_manifest["hydrographs"] if h["station_id"] == "nowshera")
    sim = [(datetime.fromisoformat(x["time"]), x["simulated_m3s"]) for x in hydro["samples"] if x["simulated_m3s"] is not None]
    withheld = {datetime.fromisoformat(x["time"]).replace(minute=0, second=0, microsecond=0)
                for x in hydro["samples"] if x.get("observed_m3s") is not None}
    start, end = sim[0][0], sim[-1][0]
    rows = [r for r in csv.DictReader(open(ROOT / "observations" / "observed-daily-2022.csv", encoding="utf-8"))
            if r["station_id"] == "nowshera" and r["discharge_m3s"]]
    ffc, wapda = [], []
    for r in rows:
        q = float(r["discharge_m3s"])
        if r["time_utc"]:  # FFC 06:00 PKT reading
            t = datetime.fromisoformat(r["time_utc"])
            if start - timedelta(minutes=30) <= t <= end:
                near = min(sim, key=lambda x: abs(x[0] - t))
                if abs(near[0] - t) <= timedelta(minutes=30):
                    ffc.append((t, q, near[1], t in withheld))
        else:  # WAPDA daily value for the PKT day
            day = datetime.fromisoformat(r["date"]).replace(tzinfo=timezone(timedelta(hours=5)))
            inside = [v for (t, v) in sim if day <= t < day + timedelta(days=1)]
            if len(inside) >= 23:
                wapda.append((day, q, float(np.mean(inside))))
    peak_t, peak_q = max(sim, key=lambda x: x[1])
    def summary(pairs, o_i, s_i):
        o, s = [p[o_i] for p in pairs], [p[s_i] for p in pairs]
        return {"pairs": len(pairs), "nse": nse(o, s), "kge": kge(o, s),
                "bias_pct": float(100 * (np.sum(s) - np.sum(o)) / np.sum(o)) if pairs else None}
    return {"simulated_peak": {"time": peak_t.isoformat(), "m3s": peak_q},
            "ffc_0600": summary(ffc, 1, 2), "ffc_0600_withheld_only": summary([p for p in ffc if p[3]], 1, 2),
            "wapda_daily": summary(wapda, 1, 2),
            "ffc_pairs": [{"time": t.isoformat(), "observed_m3s": o, "simulated_m3s": s, "withheld": w} for t, o, s, w in ffc],
            "wapda_pairs": [{"day": d.date().isoformat(), "observed_m3s": o, "simulated_daily_mean_m3s": s} for d, o, s in wapda]}


def main():
    g = grid()
    cases = {label: manifest(result) for label, result in CASES.items()}
    report = {"built_at": datetime.now().astimezone().isoformat(), "wet_depth_m": WET_DEPTH_M,
              "zone": {"max_height_above_channel_m": ZONE_HEIGHT_M, "max_distance_m": ZONE_DISTANCE_M,
                       "zone_cells": int(g["zone"].sum()), "channel_cells": int(g["corridor"].sum())},
              "flows": {label: flows(m) for label, m in cases.items()}, "scenes": []}
    masks = []
    for collection, date in OPTICAL:
        record, observed, sens = optical_mask(collection, date, g, OUT / f"{date}-{collection}")
        masks.append((record, observed, sens))
    for date in RADAR:
        out_dir = OUT / f"{date}-sentinel-1"
        r = satellite.build("nowshera", date, (*g["bounds"], g["cell"], g["crs"]), out_dir)
        with rasterio.open(out_dir / "observed-extent.tif") as src:
            observed = src.read(1)
        record = {"sensor": "Sentinel-1 RTC (radar)", "date": date, "time": r["time"], "items": [a["id"] for a in r["acquired"]],
                  "method": r["method"], "thresholds": r["thresholds"], "valid_cells": r["model_grid"]["valid_cells"],
                  "wet_cells": r["model_grid"]["observed_wet_cells"]}
        masks.append((record, observed, {}))
    for record, observed, sens in masks:
        when = datetime.fromisoformat(record["time"])
        record["cases"] = {}
        for label, m in cases.items():
            depth, frame_time, offset = frame_at(m, when)
            entry = {"frame": frame_time, "frame_offset_h": round(offset, 2), **scores(depth, observed, g)}
            entry["mndwi_sensitivity_floodplain_csi"] = {k: scores(depth, o, g)["floodplain"]["csi"] for k, o in sens.items()}
            record["cases"][label] = entry
        report["scenes"].append(record)
    # Peak extent: union of the cloud-free optical scenes nearest the peak (28-30 Aug) against each case's max depth 27-31 Aug.
    peak_scenes = [(r, o) for r, o, _ in masks if r["date"] in ("2022-08-28", "2022-08-29", "2022-08-30")]
    union = np.full(g["shape"], 255, "uint8")
    for _, o in peak_scenes:
        union[(o == 0) & (union == 255)] = 0
        union[o == 1] = 1
    _write(OUT / "peak-union-observed-extent.tif", union, g)
    start = datetime(2022, 8, 27, tzinfo=timezone.utc); end = datetime(2022, 8, 31, tzinfo=timezone.utc)
    report["peak_union"] = {"scenes": [r["sensor"] + " " + r["date"] for r, _ in peak_scenes],
                            "cases": {label: scores(max_depth(m, start, end), union, g) for label, m in cases.items()}}
    write_json(OUT / "validation.json", report)
    print(json.dumps(report, indent=1, default=str)[:20000])



# ---------- old vs new inflow comparison (no re-download: uses the saved masks) ----------
PAIRS = {  # engine: (baseline-inflow result, promoted-inflow result)
    "LISFLOOD-FP": ("nowshera-public-screen-e2791a7a-0cd25033bc97", "nowshera-public-screen-5626bdd5-8e3e2e414397"),
    "HEC-RAS": ("nowshera-hecras-0b012877-f7bc61d16eb7", "nowshera-hecras-55cb7f66-33dd770397d1"),
    "HEC-RAS zoned": ("nowshera-hecras-zoned-87781e7f-78d799cd2d0c", None),  # filled from the newest zoned result
}
SENSOR_FOLDER = {"Sentinel-2 L2A": "sentinel-2-l2a", "Landsat 8": "landsat-c2-l2"}


def compare():
    from .inflow_swat_peak import KHAIRABAD, CUSEC
    g = grid()
    report = json.loads((OUT / "validation.json").read_text(encoding="utf-8"))
    zoned = sorted((p for p in (ROOT / "results").glob("nowshera-hecras-zoned-*") if p.name != PAIRS["HEC-RAS zoned"][0]),
                   key=lambda p: p.stat().st_mtime)
    pairs = dict(PAIRS)
    pairs["HEC-RAS zoned"] = (PAIRS["HEC-RAS zoned"][0], zoned[-1].name if zoned else None)
    scenes = []
    for s in report["scenes"]:
        if not s["valid_cells"]:
            continue
        with rasterio.open(OUT / f"{s['date']}-{SENSOR_FOLDER.get(s['sensor'], 'sentinel-1')}" / "observed-extent.tif") as src:
            scenes.append((s, src.read(1)))
    out = {}
    for engine, (old_id, new_id) in pairs.items():
        if not new_id or not (ROOT / "results" / new_id / "manifest.json").exists():
            out[engine] = {"missing": new_id}
            continue
        row = {}
        for label, rid in (("baseline inflow", old_id), ("promoted inflow", new_id)):
            m = manifest(rid)
            f = flows(m)
            hydro = next(h for h in m["hydrographs"] if h["station_id"] == "nowshera")
            series = {x["time"]: x["simulated_m3s"] for x in hydro["samples"] if x["simulated_m3s"] is not None}
            keys = sorted(series)
            def at(t):
                return float(np.interp(t.timestamp(), [datetime.fromisoformat(k).timestamp() for k in keys], [series[k] for k in keys]))
            kh = []
            for t, total, t6, td in KHAIRABAD:
                lo, hi = (total - max(t6, td)) * CUSEC, (total - min(t6, td)) * CUSEC
                q = at(t)
                kh.append(0.0 if lo <= q <= hi else (q - hi if q > hi else q - lo))
            ext = {}
            for s, observed in scenes:
                depth, _, offset = frame_at(m, datetime.fromisoformat(s["time"]))
                sc = scores(depth, observed, g)
                ext[f"{s['sensor']} {s['date']}"] = {"floodplain_csi": sc["floodplain"]["csi"], "pod": sc["floodplain"]["pod"],
                                                     "far": sc["floodplain"]["far"], "zone_csi": sc["zone"]["csi"], "frame_offset_h": round(offset, 2)}
            row[label] = {"result": rid, "flows": {k: f[k] for k in ("simulated_peak", "ffc_0600", "ffc_0600_withheld_only", "wapda_daily")},
                          "khairabad_miss_m3s": kh, "extent": ext,
                          "mean_floodplain_csi": float(np.mean([e["floodplain_csi"] for e in ext.values()]))}
        out[engine] = row
    write_json(OUT / "inflow-comparison.json", out)
    for engine, row in out.items():
        if "missing" in row:
            print(engine, "new result not available yet"); continue
        print(f"\n== {engine}")
        a, b = row["baseline inflow"], row["promoted inflow"]
        for k in ("ffc_0600", "ffc_0600_withheld_only", "wapda_daily"):
            print(f"  {k:24} NSE {a['flows'][k]['nse']:.2f} -> {b['flows'][k]['nse']:.2f}   KGE {a['flows'][k]['kge']:.2f} -> {b['flows'][k]['kge']:.2f}   bias {a['flows'][k]['bias_pct']:+.0f}% -> {b['flows'][k]['bias_pct']:+.0f}%")
        print("  Khairabad miss (27,28,29,30 Aug)", [round(x) for x in a["khairabad_miss_m3s"]], "->", [round(x) for x in b["khairabad_miss_m3s"]])
        for k in a["extent"]:
            x, y = a["extent"][k], b["extent"][k]
            print(f"  {k:32} CSI {x['floodplain_csi']:.2f} -> {y['floodplain_csi']:.2f}  POD {x['pod']:.2f} -> {y['pod']:.2f}  FAR {x['far']:.2f} -> {y['far']:.2f}")
        print(f"  mean floodplain CSI {a['mean_floodplain_csi']:.3f} -> {b['mean_floodplain_csi']:.3f}")
    return out


if __name__ == "__main__":
    import sys
    compare() if "compare" in sys.argv[1:] else main()
