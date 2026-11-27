"""Shared-inflow candidate v2: the documented 26-27 August Swat flood peak. Run `python -m server.inflow_swat_peak`.

Why: the baseline and timed-ffc-v1 Swat boundaries interpolate once-a-day 06:00 PKT
readings at Charsadda Road (46,000 cusecs on 26 Aug, 140,000 on 27 Aug). The FFC
reports' own narratives say the Swat at Munda Headworks rose from 69,104 cusecs at
12:00 PKT on 26 Aug to 260,000 cusecs overnight, then receded to 89,000 at 11:30 on
27 Aug and 72,000 at 13:00 on 28 Aug. That flood wave is missing from every earlier
inflow, which is why Nowshera's 336,000-cusec peak (19:00 PKT 28 Aug) was never reached.

What is added, and what is assumed:
- Timed Munda narrative values are placed on the Swat boundary. Munda is upstream of
  Charsadda Road; the Swat splits below Munda (Khiali/Jindi) and the 2022 flood also
  bypassed the gauge overland, but all of it reaches Nowshera, so Munda better measures
  the flow arriving from the Swat at the flood peak. Munda-to-Charsadda attenuation and
  travel time (about 25 km) are not modelled: an explicit upper-bound assumption.
- The 260,000-cusec peak has no published clock time. Sources bracket it: FFC "Very High
  Flood from 0900 hours [26 Aug] to 0930 hours [27 Aug]"; Dawn reports it as the evening's
  last recorded flow; the headworks bridge failed about 23:00; officials said it "peaked
  overnight". Three peak times are therefore run as a bracket: 19:00, 23:00 and 03:00 PKT.
  No single time is claimed.
- Nowshera's narrative values (FFC page 1) are added to the scoring set only, with the
  baseline split: up to 28 Aug is calibration, from 29 Aug is withheld.
- Routing K and the lateral constant are refitted on calibration observations only, over a
  wider grid than the baseline, because the daily calibration could not resolve travel
  times longer than a day. Withheld scores are diagnostics of the same event, not
  independent validation.

Outputs: workspace/downloads/nowshera-2022/study/inflow-candidates/swat-peak-v2/.
"""
from datetime import datetime, timedelta, timezone
import csv
import json

import numpy as np

from .metrics import gauge_metrics
from .store import file_hash, write_json
from .study import STUDY, write_csv
from .study_hms import compute_batch, project_files

CUSEC = 0.028316846592
PKT = timezone(timedelta(hours=5))
V1 = STUDY / "inflow-candidates" / "timed-ffc-v1"
FOLDER = STUDY / "inflow-candidates" / "swat-peak-v2"
LABEL = "SWAT-PEAK-V2-CANDIDATE"
FFC = "https://www.ffc.gov.pk/wp-content/uploads/2022/08/DFSR-{:02d}-08-2022.pdf"


def pkt(day, hour, minute=0):
    return datetime(2022, 8, day, hour, minute, tzinfo=PKT).astimezone(timezone.utc)


SWAT_TIMED = [  # Munda Headworks, FFC narratives (page 1), placed on the Swat boundary
    (pkt(26, 12), 69_104, FFC.format(26), "Munda 69,104 cusecs at 1200 hour today"),
    (pkt(27, 11, 30), 89_000, FFC.format(27), "Munda receded from 260,000 to 89,000 cusecs at 1130 hours"),
    (pkt(28, 13), 72_000, FFC.format(28), "Munda receded from 260,000 to 72,000 cusecs (1300 hours)"),
]
PEAK_CUSECS = 260_000
PEAK_BRACKET = {"peak-1900pkt": pkt(26, 19), "peak-2300pkt": pkt(26, 23), "peak-0300pkt": pkt(27, 3)}
NOWSHERA_TIMED = [  # FFC narratives; scoring only
    (pkt(26, 12), 147_000, FFC.format(26)),
    (pkt(27, 12, 30), 315_000, FFC.format(27)),
    (pkt(28, 13), 309_000, FFC.format(28)),
    (pkt(28, 19), 336_000, FFC.format(29) + " (highest peak, 1900 hours 28 Aug)"),
    (pkt(29, 9), 297_000, FFC.format(29)),
    (pkt(31, 10), 104_000, "https://www.ffc.gov.pk/wp-content/uploads/2022/08/DFSR-31-08-2022.pdf"),
]
CALIBRATION_END = datetime(2022, 8, 29, 0, 0, tzinfo=PKT).astimezone(timezone.utc)  # baseline split: 29 Aug PKT onward withheld
WARSAK_K = [6, 12, 18, 24, 30, 36]
SWAT_K = [6, 12, 18, 24, 30, 36, 42]


def rows(path):
    with open(path, encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def swat_boundary(base, peak_time):
    """v1 hourly Swat ordinates with the timed Munda values and an assumed peak time added, re-interpolated."""
    swat = [r for r in base if r["station_id"] == "charsadda-road"]
    anchors = {datetime.fromisoformat(r["time"]): float(r["discharge_m3s"]) for r in swat if r["value_type"] == "observed"}
    for t, cusecs, *_ in SWAT_TIMED:
        anchors[t] = cusecs * CUSEC
    anchors[peak_time] = PEAK_CUSECS * CUSEC
    times = sorted(anchors)
    out = []
    for r in swat:
        t = datetime.fromisoformat(r["time"])
        q = float(np.interp(t.timestamp(), [x.timestamp() for x in times], [anchors[x] for x in times]))
        out.append({**r, "discharge_m3s": q,
                    "value_type": "observed" if t in anchors and t not in (peak_time,) and r["value_type"] == "observed" else "modeled",
                    "method": "assumed peak time (bracket member); value from FFC/Dawn" if t == peak_time else
                              "interpolated between FFC 06:00 snapshots and timed Munda narrative values"})
    return out


def observations():
    obs = [(datetime.fromisoformat(r["time"]), float(r["observed_m3s"]), r["split"], r["source"])
           for r in rows(STUDY / "nowshera-heldout-observations.csv")]
    for t, cusecs, source in NOWSHERA_TIMED:
        obs.append((t, cusecs * CUSEC, "calibration" if t < CALIBRATION_END else "validation", source))
    return sorted(obs)


def at(series, t):
    keys = sorted(series)
    return float(np.interp(t.timestamp(), [datetime.fromisoformat(k).timestamp() for k in keys], [series[k] for k in keys]))


def score(series, obs, split):
    sub = [o for o in obs if o[2] == split]
    return gauge_metrics([o[1] for o in sub], [at(series, o[0]) for o in sub])


def run_member(name, base, obs):
    folder = FOLDER / name
    folder.mkdir(parents=True, exist_ok=True)
    peak_time = PEAK_BRACKET[name]
    boundary = [r for r in base if r["station_id"] == "warsak"] + swat_boundary(base, peak_time)
    boundary_csv = folder / "upstream-hourly.csv"
    write_csv(boundary_csv, boundary)
    grid = [(f"W{w:02d}S{s:02d}", w, s) for w in WARSAK_K for s in SWAT_K]
    project = folder / "hec-hms"
    project_files(grid, project=project, data_label=LABEL)
    outputs = compute_batch(grid, 0.0, "grid", project=project, boundary_csv=boundary_csv, data_label=LABEL)
    cal = [o for o in obs if o[2] == "calibration"]
    table = []
    for model, w, s in grid:
        routed = outputs[model]
        m = np.array([at(routed, o[0]) for o in cal]); target = np.array([o[1] for o in cal])
        local = float(max(0.0, np.mean(target - m)))  # same constant fit as the baseline, calibration only
        shifted = {k: v + local for k, v in routed.items()}
        table.append({"model": model, "warsak_k_hours": w, "swat_k_hours": s, "local_m3s": local,
                      "calibration": score(shifted, obs, "calibration"), "_series": shifted})
    best = max(table, key=lambda r: (r["calibration"]["kge"] if r["calibration"]["kge"] is not None else -9))
    series = best.pop("_series")
    for r in table:
        r.pop("_series", None)
    best["validation"] = score(series, obs, "validation")
    peak_k = max(series, key=series.get)
    modeled = [{"time": k, "station_id": "nowshera", "discharge_m3s": v, "value_type": "modeled",
                "source": f"HEC-HMS 4.14 {best['model']}; swat-peak-v2 {name}"} for k, v in sorted(series.items())]
    write_csv(folder / "hms-nowshera-hourly-modeled.csv", modeled)
    write_csv(folder / "grid.csv", [{"model": r["model"], "warsak_k_hours": r["warsak_k_hours"], "swat_k_hours": r["swat_k_hours"],
                                     "local_m3s": r["local_m3s"], **{f"cal_{k}": v for k, v in r["calibration"].items()}} for r in table])
    return {"peak_time_assumed_utc": peak_time.isoformat(), "best": best,
            "modeled_peak": {"time": peak_k, "m3s": series[peak_k]},
            "boundary_csv_sha256": file_hash(boundary_csv),
            "output_csv_sha256": file_hash(folder / "hms-nowshera-hourly-modeled.csv")}


def baseline_scores(obs):
    def load(path):
        return {r["time"]: float(r["discharge_m3s"]) for r in rows(path)}
    out = {}
    for label, path in [("baseline", STUDY / "hms-nowshera-hourly-modeled.csv"), ("timed-ffc-v1", V1 / "hms-nowshera-hourly-modeled.csv")]:
        s = load(path)
        peak = max(s, key=s.get)
        out[label] = {"calibration": score(s, obs, "calibration"), "validation": score(s, obs, "validation"),
                      "modeled_peak": {"time": peak, "m3s": s[peak]}}
    return out


def main():
    base = rows(V1 / "upstream-hourly-interpolated.csv")
    obs = observations()
    FOLDER.mkdir(parents=True, exist_ok=True)
    report = {"state": "inflow candidate v2; not promoted to hydraulic models", "doc": __doc__,
              "observations": [{"time": t.isoformat(), "observed_m3s": q, "split": s, "source": src} for t, q, s, src in obs],
              "swat_timed_values": [{"time": t.isoformat(), "cusecs": c, "source": s, "text": x} for t, c, s, x in SWAT_TIMED],
              "peak_cusecs": PEAK_CUSECS,
              "peak_sources": ["FFC DFSR 27 Aug 2022 page 1: Very High Flood 0900 26 Aug to 0930 27 Aug; receded from 260,000",
                               "https://www.dawn.com/news/1707008 (27 Aug 2022): last recorded flow at the headworks 260,000 cusecs",
                               "https://www.geo.tv/latest/436268 : bridge failed about 11pm Friday 26 Aug; 260,000 reduced to 135,000 by Saturday morning"],
              "comparison": baseline_scores(obs), "members": {}}
    for name in PEAK_BRACKET:
        report["members"][name] = run_member(name, base, obs)
        print(name, json.dumps({k: report["members"][name][k] for k in ("best", "modeled_peak")}, default=str)[:900])
    report["comparison_printed"] = {k: v for k, v in report["comparison"].items()}
    write_json(FOLDER / "evaluation.json", report)
    print(json.dumps(report["comparison"], indent=1)[:2000])



# ---------- v3: Swat overbank storage on the Charsadda plain ----------
# Swat flow above the Charsadda Road design capacity printed in the FFC tables
# (150,000 cusecs) is split off before routing and sent through a HEC-HMS Muskingum
# reach with x = 0 (a linear reservoir) standing for storage on the Charsadda plain.
# The split is a fixed partition of the boundary series; all routing is HEC-HMS.
# Warsak/Swat K and the 732.848 m3/s local constant stay at the baseline values
# (no refit); only the plain drain time is varied, as a sensitivity bracket.
SPILL_THRESHOLD_CUSECS = 150_000
PLAIN_K_HOURS = [24, 48, 72]
BASELINE_K = (12, 6)
BASELINE_LOCAL = 732.847865532843
KHAIRABAD = [  # FFC narratives: Indus+Kabul at Khairabad, and Tarbela outflow (FFC 06:00, WAPDA daily)
    (pkt(27, 11, 30), 602_400, 332_000, 374_900), (pkt(28, 13), 531_000, 302_000, 290_100),
    (pkt(29, 9), 495_600, 269_000, 264_700), (pkt(30, 10), 425_000, 215_000, 247_600),
]


def spill_member(peak_name, plain_k, base, obs):
    folder = FOLDER / "spill" / f"{peak_name}-plain{plain_k}h"
    folder.mkdir(parents=True, exist_ok=True)
    swat = swat_boundary(base, PEAK_BRACKET[peak_name])
    cap = SPILL_THRESHOLD_CUSECS * CUSEC
    channel = [{**r, "discharge_m3s": min(float(r["discharge_m3s"]), cap)} for r in swat]
    spill = [max(float(r["discharge_m3s"]) - cap, 0.0) for r in swat]
    boundary_csv = folder / "upstream-hourly.csv"
    write_csv(boundary_csv, [r for r in base if r["station_id"] == "warsak"] + channel)
    name = "SpillPlain"
    project = folder / "hec-hms"
    project_files([(name, *BASELINE_K)], project=project, data_label=LABEL)
    basin_path = project / f"{name}.basin"
    text = basin_path.read_text(encoding="utf-8")
    import re
    text, count = re.subn(r"(Source: UnmeasuredLocal\n(?:     [^\n]*\n)*?     Downstream: )Nowshera", r"\1PlainStorage", text)
    if count != 1:
        raise RuntimeError("Could not route the local/spill source through the plain-storage reach.")
    text += (f"\nReach: PlainStorage\n     Canvas X: 400\n     Canvas Y: 500\n     From Canvas X: 400\n     From Canvas Y: 1000\n"
             f"     Downstream: Nowshera\n     Route: Muskingum\n     Initial Variable: Combined Inflow\n     Muskingum K: {plain_k}\n"
             "     Muskingum x: 0.0\n     Muskingum Steps: 1\n     Channel Loss: None\nEnd:\n")
    basin_path.write_text(text, encoding="utf-8")
    local = [BASELINE_LOCAL + s for s in spill]  # the constant passes the linear reservoir unchanged at steady state
    series = compute_batch([(name, *BASELINE_K)], local, "spill", project=project, boundary_csv=boundary_csv, data_label=LABEL)[name]
    log = (project / f"{name}.log").read_text(encoding="utf-8", errors="replace")
    if "Finished computing simulation run" not in log or "ERROR " in log:
        raise RuntimeError(f"HEC-HMS run failed: {project}")
    peak = max(series, key=series.get)
    write_csv(folder / "hms-nowshera-hourly-modeled.csv",
              [{"time": k, "station_id": "nowshera", "discharge_m3s": v, "value_type": "modeled",
                "source": f"HEC-HMS 4.14 SpillPlain; swat-peak-v2 {peak_name}; plain K {plain_k} h"} for k, v in sorted(series.items())])
    return {"peak_time_assumed_utc": PEAK_BRACKET[peak_name].isoformat(), "plain_k_hours": plain_k,
            "spilled_volume_mm3": sum(spill) * 3600 / 1e6,
            "calibration": score(series, obs, "calibration"), "validation": score(series, obs, "validation"),
            "khairabad_check": khairabad_check(series), "modeled_peak": {"time": peak, "m3s": series[peak]},
            "folder": str(folder), "output_csv_sha256": file_hash(folder / "hms-nowshera-hourly-modeled.csv")}


def khairabad_check(series):
    out = []
    for t, total, tarbela_0600, tarbela_daily in KHAIRABAD:
        lo, hi = (total - max(tarbela_0600, tarbela_daily)) * CUSEC, (total - min(tarbela_0600, tarbela_daily)) * CUSEC
        q = at(series, t)
        out.append({"time": t.isoformat(), "implied_kabul_m3s": [lo, hi], "modeled_m3s": q,
                    "outside_by_m3s": 0.0 if lo <= q <= hi else (q - hi if q > hi else q - lo)})
    return out


def spill_main():
    base = rows(V1 / "upstream-hourly-interpolated.csv")
    obs = observations()
    def load(path):
        return {r["time"]: float(r["discharge_m3s"]) for r in rows(path)}
    report = {"method": "v3 Swat overbank storage; see module comments", "threshold_cusecs": SPILL_THRESHOLD_CUSECS,
              "reference": {}, "members": {}}
    for label, path in [("baseline", STUDY / "hms-nowshera-hourly-modeled.csv"), ("timed-ffc-v1", V1 / "hms-nowshera-hourly-modeled.csv")]:
        s = load(path); peak = max(s, key=s.get)
        report["reference"][label] = {"calibration": score(s, obs, "calibration"), "validation": score(s, obs, "validation"),
                                      "khairabad_check": khairabad_check(s), "modeled_peak": {"time": peak, "m3s": s[peak]}}
    for peak_name in PEAK_BRACKET:
        for k in PLAIN_K_HOURS:
            key = f"{peak_name}-plain{k}h"
            report["members"][key] = spill_member(peak_name, k, base, obs)
    write_json(FOLDER / "spill-evaluation.json", report)
    def line(name, r):
        kh = " ".join(f"{c['outside_by_m3s']:+6.0f}" for c in r["khairabad_check"])
        print(f"{name:28} cal NSE {r['calibration']['nse']:.2f} KGE {r['calibration']['kge']:.2f} | withheld NSE {r['validation']['nse']:.2f} "
              f"KGE {r['validation']['kge']:.2f} | peak {r['modeled_peak']['m3s']:5.0f} {r['modeled_peak']['time'][5:16]}Z | Khairabad miss {kh}")
    for name, r in {**report["reference"], **report["members"]}.items():
        line(name, r)


if __name__ == "__main__":
    import sys
    spill_main() if "spill" in sys.argv[1:] else main()
