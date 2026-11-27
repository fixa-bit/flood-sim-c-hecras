"""The shared Nowshera inflow the hydraulic cases use. Run `python -m server.promoted_inflow build`.

Without a promotion record, cases use the baseline HEC-HMS FittedRouting output
(study/hms-nowshera-hourly-modeled.csv, hash-checked against routing-calibration.json).

Promoted on 26 November 2026, approved by the project owner:
  swat-peak-v2 + Khairabad-derived falling-limb lateral.
  1. HEC-HMS swat-peak-v2 "spill" member: timed FFC Munda values and the 260,000-cusec
     Swat peak (assumed 23:00 PKT 26 Aug, the bracket centre), Swat flow above the
     Charsadda Road design capacity routed through a 48 h plain-storage reach,
     baseline Warsak/Swat K (12/6 h) and baseline 732.848 m3/s local constant.
  2. A lateral for water that reached the Kabul-Indus confluence but no upstream gauge:
     the shortfall of (1) below the lower bound of Kabul flow implied by Khairabad
     (Indus+Kabul) minus Tarbela outflow, FFC narratives, at 29 Aug 09:00 and 30 Aug
     10:00 PKT. Zero up to 28 Aug 13:00 PKT (where (1) already meets Khairabad), linear
     between points, then decaying with the 48 h plain-storage time constant.
     Its source is unidentified (likely flood water bypassing the gauges across the
     Peshawar/Charsadda plains, distributaries and untimed tributaries). Nowshera
     observations are NOT used to build it. Satellite water maps were not used either:
     they remain an independent check.
This relaxes the earlier rule against laterals without identified catchments, as
recorded in docs/NOWSHERA_VALIDATION.md.
"""
import argparse
import csv
from datetime import datetime, timedelta, timezone
import json
import math

import numpy as np

from .store import file_hash, read_json, write_json
from .study import STUDY, write_csv

RECORD = STUDY / "promoted-inflow.json"
FOLDER = STUDY / "inflow-candidates" / "promoted-v2-khairabad"
V2 = STUDY / "inflow-candidates" / "swat-peak-v2"
MEMBER = V2 / "spill" / "peak-2300pkt-plain48h"
PKT = timezone(timedelta(hours=5))
DECAY_HOURS = 48.0


def _rows(path):
    with open(path, encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def baseline():
    report = read_json(STUDY / "routing-calibration.json")
    source = STUDY / "hms-nowshera-hourly-modeled.csv"
    if not report or file_hash(source) != report["output_csv_sha256"]:
        raise ValueError("Recompute/review the HEC-HMS study; its output hash does not match the calibration report.")
    upstream = STUDY / "upstream-hourly-interpolated.csv"
    if file_hash(upstream) != report["boundary_csv_sha256"]:
        raise ValueError("The upstream inputs changed after HEC-HMS calibration.")
    return {"label": "baseline", "hms_csv": source, "upstream_csv": upstream, "sha256": report["output_csv_sha256"],
            "source": "FFC daily reports + computed HEC-HMS FittedRouting; see screening review and routing-calibration.json",
            "description": "HEC-HMS FittedRouting from daily Warsak/Swat snapshots and a fitted constant lateral; withheld KGE 0.462."}


def current():
    """The inflow every new hydraulic case uses, with every hash verified."""
    record = read_json(RECORD)
    if not record:
        return baseline()
    hms, upstream = STUDY / record["hms_csv"], STUDY / record["upstream_csv"]
    if file_hash(hms) != record["hms_sha256"] or file_hash(upstream) != record["upstream_sha256"]:
        raise ValueError("The promoted inflow changed after promotion; rebuild and review it.")
    return {"label": record["label"], "hms_csv": hms, "upstream_csv": upstream, "sha256": record["hms_sha256"],
            "source": record["source"], "description": record["description"]}


def build():
    from .inflow_swat_peak import KHAIRABAD, CUSEC, swat_boundary, PEAK_BRACKET, V1, at
    evaluation = read_json(V2 / "spill-evaluation.json")
    member = evaluation["members"]["peak-2300pkt-plain48h"]
    hms = MEMBER / "hms-nowshera-hourly-modeled.csv"
    if file_hash(hms) != member["output_csv_sha256"]:
        raise ValueError("The v2 spill member changed after its evaluation.")
    v2 = {r["time"]: float(r["discharge_m3s"]) for r in _rows(hms)}
    # Shortfall below the Khairabad lower bound; never negative.
    anchors = [(datetime(2022, 8, 28, 13, tzinfo=PKT), 0.0)]
    for t, total, tarbela_0600, tarbela_daily in KHAIRABAD:
        if t <= anchors[0][0]:
            continue
        lower = (total - max(tarbela_0600, tarbela_daily)) * CUSEC
        anchors.append((t, max(0.0, lower - at(v2, t))))
    last_t, last_q = anchors[-1]
    lateral = {}
    for k in v2:
        t = datetime.fromisoformat(k)
        if t <= anchors[0][0]:
            q = 0.0
        elif t <= last_t:
            q = float(np.interp(t.timestamp(), [a.timestamp() for a, _ in anchors], [q for _, q in anchors]))
        else:
            q = last_q * math.exp(-(t - last_t).total_seconds() / 3600 / DECAY_HOURS)
        lateral[k] = q
    FOLDER.mkdir(parents=True, exist_ok=True)
    total = [{"time": k, "station_id": "nowshera", "discharge_m3s": v2[k] + lateral[k], "value_type": "modeled",
              "v2_hms_m3s": v2[k], "khairabad_lateral_m3s": lateral[k],
              "source": "HEC-HMS 4.14 swat-peak-v2 (23:00 PKT peak, 48 h plain) + Khairabad-derived falling-limb lateral"}
             for k in sorted(v2)]
    write_csv(FOLDER / "hms-nowshera-hourly-modeled.csv", total)
    base = _rows(V1 / "upstream-hourly-interpolated.csv")
    upstream = [r for r in base if r["station_id"] == "warsak"] + swat_boundary(base, PEAK_BRACKET["peak-2300pkt"])
    columns = ["time", "station_id", "discharge_m3s", "source", "value_type"]
    write_csv(FOLDER / "upstream-hourly.csv", [{c: r[c] for c in columns} for r in upstream], columns)
    review = {"delivery_location": "HEC-HMS Nowshera junction (added to the routed aggregate)",
              "includes_upstream_gauged_catchments": "unknown: source unidentified",
              "uses_nowshera_observations": False, "uses_satellite_observations": False,
              "contributing_catchments": ["unidentified; Khairabad-minus-Tarbela water balance"],
              "routing_method": f"anchors at Khairabad narrative times, linear between, {DECAY_HOURS:.0f} h exponential decay after",
              "anchors": [{"time": t.isoformat(), "lateral_m3s": q} for t, q in anchors],
              "volume_mm3": sum(lateral.values()) * 3600 / 1e6,
              "approved": "Project owner, 26 November 2026, in conversation ('Yes, promote it')"}
    write_json(FOLDER / "lateral-review.json", review)
    record = {"label": "promoted-v2-khairabad", "promoted_at": datetime.now().astimezone().isoformat(),
              "hms_csv": (FOLDER / "hms-nowshera-hourly-modeled.csv").relative_to(STUDY).as_posix(),
              "upstream_csv": (FOLDER / "upstream-hourly.csv").relative_to(STUDY).as_posix(),
              "hms_sha256": file_hash(FOLDER / "hms-nowshera-hourly-modeled.csv"),
              "upstream_sha256": file_hash(FOLDER / "upstream-hourly.csv"),
              "v2_member_sha256": member["output_csv_sha256"], "lateral_review": review,
              "source": "FFC daily + timed narrative reports, HEC-HMS swat-peak-v2 (Swat peak, Charsadda plain storage) and a Khairabad-derived falling-limb lateral; see docs/NOWSHERA_VALIDATION.md",
              "description": "HEC-HMS swat-peak-v2 with the documented 260,000-cusec Swat peak (assumed 23:00 PKT), Charsadda plain storage, baseline routing and constant, plus a Khairabad-derived lateral of unidentified source on 28 Aug-1 Sep. Not calibrated to Nowshera."}
    write_json(RECORD, record)
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["build", "show"])
    args = parser.parse_args()
    result = build() if args.command == "build" else current()
    print(json.dumps(result, indent=1, default=str)[:3000])


if __name__ == "__main__":
    main()
