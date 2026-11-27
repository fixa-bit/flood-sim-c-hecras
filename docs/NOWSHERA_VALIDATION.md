# Nowshera 2022 cases checked against gauges and satellites — 26 November 2026

This record checks the three published Nowshera 2022 cases against observed river flow and satellite water maps. Neither data source was used to build or calibrate the cases. Reproduce with `python -m server.nowshera_validation`. Outputs are in `workspace/validation/nowshera-2022/`: `validation.json`, one folder per scene (mask GeoTIFF and review PNG), and `comparison.png`.

| Case | Result ID |
| --- | --- |
| HEC-RAS 2D, full SWE, 200 m mesh | `nowshera-hecras-0b012877-f7bc61d16eb7` |
| HEC-RAS 2D, zoned roughness | `nowshera-hecras-zoned-87781e7f-78d799cd2d0c` |
| LISFLOOD-FP, 100 m screening | `nowshera-public-screen-e2791a7a-0cd25033bc97` |

## 1. River flow at Nowshera

Observed flows come from `observations/observed-daily-2022.csv`: FFC 06:00 PKT readings and WAPDA daily values. The model gives one value per hour; each case's hourly flow is paired with the reading at the same time, or averaged over the PKT day for WAPDA.

| Case | Peak flow in the model | FFC 06:00, all 15 readings: NSE / KGE / bias | The 8 readings held back from calibration (see note): NSE / KGE | WAPDA daily, 15 days: NSE / KGE |
| --- | --- | --- | --- | --- |
| HEC-RAS | 7,640 m³/s, 27 Aug 18:00 UTC | 0.85 / 0.67 / −7% | 0.78 / **0.55** | 0.62 / 0.61 |
| HEC-RAS zoned | 7,588 m³/s, 27 Aug 20:00 UTC | 0.85 / 0.67 / −7% | 0.79 / **0.56** | 0.64 / 0.61 |
| LISFLOOD-FP | 7,448 m³/s, 27 Aug 23:00 UTC | 0.86 / 0.68 / −7% | 0.80 / **0.58** | 0.62 / 0.61 |

Note: eight of the FFC readings were withheld when the HEC-HMS inflow was calibrated. Those are the scores the manifests already record.

**Observed peak.** FFC recorded 307,000 cusecs (8,693 m³/s) at 06:00 PKT on 28 Aug. WAPDA's daily value peaked at 318,500 cusecs (9,019 m³/s) on 29 Aug.

**Findings:**
- **Peak too low and too early.** Every case peaks 12–17% low and about 1.5 days before WAPDA's daily maximum.
- **Fall too fast.** At 06:00 PKT on 29 Aug the models carry about 6,240 m³/s against 8,467 observed. On 30 Aug they carry about 4,120 against 6,003.
- **Low flows too high.** At 06:00 PKT on 24–25 Aug the models run 20–25% above the observed flow.

These errors come from the shared HEC-HMS inflow, not from the hydraulic engines. The KGE target of 0.60 is still missed on the withheld readings.

## 2. Flood extent from satellites

Every free scene that was clear over the model window between 20 Aug and 5 Sep was used. All were read from Microsoft Planetary Computer with its anonymous tokens.

| Scene | Method |
| --- | --- |
| Sentinel-2 L2A: 28 Aug, 31 Aug, 2 Sep | Water where MNDWI > 0 (B03 against B11). Pixels flagged by SCL as cloud, shadow, cirrus or snow are excluded with a 30 m buffer. |
| Landsat 8 C2 L2: 29 Aug | Water where MNDWI > 0 (green against SWIR1). Pixels flagged in QA_PIXEL as cloud or shadow are excluded with a 30 m buffer. |
| Landsat 9: 30 Aug | Listed by the catalogue, but has no pixels over the window, so it was dropped. |
| Sentinel-1 RTC: 24 Aug, 25 Aug, 5 Sep | `server/satellite.py`, unchanged. |

**Exclusions.** The terrain rules match the radar method: slope over 10° and more than 15 m above mapped water are excluded. Built-up land is excluded for radar only. In practice the comparison covers the Kabul valley floor, which is about 52% of the window.

**Model wet cells.** A cell is wet when its depth is more than 0.05 m. Each scene is compared with the model frame nearest it, which is within 20 minutes in every case except 5 Sep.

**Zones.** "Floodplain" means cells no more than 10 m above the channel and within 3 km of it, leaving out the channel itself, as in the Warsak check.

**Checks of the satellite masks:**
- **Optical.** The masks find 97–99.6% of WorldCover-mapped water.
- **Radar.** The radar thresholds find 75–90% of mapped water, and wrongly mark only 2–4% of distant land as water.
- **MNDWI sensitivity.** Moving the MNDWI threshold to −0.1 or +0.1 changes the 28 Aug floodplain CSI by at most 0.05.

Floodplain CSI, with POD and FAR (POD is the share of satellite water the model also has; FAR is the share of model water the satellite saw as dry):

| Scene (UTC) | Flow state | HEC-RAS | HEC-RAS zoned | LISFLOOD-FP |
| --- | --- | --- | --- | --- |
| S1, 24 Aug 13:13 | before the flood, about 2,000 m³/s | 0.09 (POD 0.46, FAR 0.90) | 0.09 | 0.11 |
| S1, 25 Aug 01:16 | before the flood | 0.14 (POD 0.73, FAR 0.85) | 0.13 | 0.19 |
| **S2, 28 Aug 05:46** | **peak** | **0.83** (POD 0.98, FAR 0.15) | 0.76 | **0.86** (POD 0.94, FAR 0.10) |
| **L8, 29 Aug 05:48** | **peak** | **0.89** (POD 0.96, FAR 0.08) | 0.82 | **0.83** (POD 0.86, FAR 0.04) |
| S2, 31 Aug 05:56 | falling | 0.44 (POD 0.51, FAR 0.23) | 0.60 | 0.34 (POD 0.37) |
| S2, 2 Sep 05:46 | falling | 0.22 (POD 0.33, FAR 0.61) | 0.23 | 0.22 |
| S1, 5 Sep 13:13 | the last frame is 12 h earlier | 0.12 | 0.12 | 0.12 |

**Peak union.** Combining the 28 and 29 Aug scenes and comparing them with each case's deepest water over 27–31 Aug gives a floodplain CSI of 0.83 for HEC-RAS, 0.76 for zoned HEC-RAS and 0.86 for LISFLOOD-FP. The observed flooded area is 48 km²; the models flood 50–60 km².

## Verdict

**At the peak (28–29 Aug), the flood the cases create is right.** About 46–48 km² of the Nowshera and Pabbi floodplain was under water, and all three cases cover it with CSI 0.76–0.90. That is above the scenario's own target of 0.5. Zoned HEC-RAS floods too much (FAR 0.16–0.22). LISFLOOD-FP is tightest on 28 Aug and slightly too dry north of the river on 29 Aug.

**Before and after the peak, the cases are wrong:**
- **Before the flood (24–25 Aug).** The models flood the western floodplain loop and side channels, which the radar sees as dry (FAR 0.8–0.9). Two causes: the inflow is 20–25% high, and the estimated channel beds are probably too shallow to hold low flows in the channel.
- **After the peak (31 Aug – 2 Sep).** The models drain the northern floodplain within a day or two. The satellites still see standing water there; the model misses it (orange in `comparison.png`). Two causes: the shared inflow falls too fast, and the models have no ponding, embankments or blocked drainage that keep water on the plain.

**Fix order:**
1. Correct the HEC-HMS recession and peak timing.
2. Deepen the low-flow channel, or use surveyed sections.
3. Represent floodplain storage and drainage.
4. Rescore with this script.

The 28/29 Aug optical scenes are the strongest independent extent check available, so keep them out of any calibration.

**Caveats:**
- The valley sides bound the peak flood, so any case that fills the valley floor scores well. The low-flow and falling-limb scenes discriminate more.
- MNDWI can count waterlogged fields as water.
- The radar excludes built-up cells; the optical scenes keep them.

## Inflow follow-up — 26 November 2026

Scripts: `python -m server.inflow_swat_peak` (v2 grid) and `python -m server.inflow_swat_peak spill` (v2 with plain storage). Outputs: `study/inflow-candidates/swat-peak-v2/`. LISFLOOD-FP reruns are in `validation/nowshera-2022/rerun-*`, with scores in `inflow-reruns-extent-scores.json`. **Nothing published was changed.**

### What the FFC narratives add

Page 1 of the FFC reports carries timed readings that the inflow never used:

| Gauge | Reported | Time (PKT) |
| --- | --- | --- |
| Swat at Munda Headworks | 69,104 cusecs | 26 Aug 12:00 |
| Swat at Munda Headworks | **260,000 cusecs**, the peak | overnight 26–27 Aug; no clock time published (sources below) |
| Swat at Munda Headworks | 89,000 cusecs | 27 Aug 11:30 |
| Swat at Munda Headworks | 72,000 cusecs | 28 Aug 13:00 |
| Kabul at Nowshera | 315,000 cusecs | 27 Aug 12:30 |
| Kabul at Nowshera | 309,000 cusecs | 28 Aug 13:00 |
| Kabul at Nowshera | **336,000 cusecs**, the peak | 28 Aug 19:00 |
| Kabul at Nowshera | 297,000 cusecs | 29 Aug 09:00 |
| Kabul at Nowshera | 104,000 cusecs | 31 Aug 10:00 |
| Indus + Kabul at Khairabad | 602,400 cusecs | 27 Aug 10:30–12:30 |
| Indus + Kabul at Khairabad | 531,000 cusecs | 28 Aug 13:00 |
| Indus + Kabul at Khairabad | 495,600 cusecs | 29 Aug 09:00 |
| Indus + Kabul at Khairabad | 425,000 cusecs | 30 Aug 10:00 |

The daily 06:00 Swat series (Charsadda Road: 46,000 on 26 Aug, 140,000 on 27 Aug) never shows the 260,000-cusec Munda peak.

Sources for the Munda peak time:
- **FFC, 27 Aug:** "Very High Flood from 0900 hours yesterday to 0930 hours today".
- **[Dawn, 27 Aug](https://www.dawn.com/news/1707008):** gives 260,000 cusecs as the last recorded flow at the headworks, with no time.
- **[Geo](https://www.geo.tv/latest/436268-munda-headworks-bridge-in-charsadda-collapsed-due-to-flood-water):** the bridge failed around 23:00, and the flow was down to 135,000 by Saturday morning.

Because no source gives the peak hour, three peak times were run as a bracket: 19:00, 23:00 and 03:00 PKT.

### An independent reference: Khairabad minus Tarbela

Khairabad (Indus + Kabul) minus the Tarbela outflow gives the Kabul flow at the confluence. Tarbela's FFC 06:00 reading and WAPDA's daily value set the range.

| Time (PKT) | Nowshera reported | Kabul implied by Khairabad − Tarbela | Baseline inflow | v2 inflow (23:00 peak, 48 h plain) |
| --- | ---: | ---: | ---: | ---: |
| 27 Aug 11:30 | 8,920 | 6,440–7,660 | 7,665 | 7,960 |
| 28 Aug 13:00 | 8,750 | 6,490–6,820 | 7,034 | 7,040 |
| 29 Aug 09:00 | 8,410 | 6,420–6,540 | 5,144 | 5,240 |
| 30 Aug 10:00 | 6,003 | 5,020–5,950 | 3,687 | 3,760 |

All values in m³/s.

**The Nowshera peak readings look inflated.** On 27–29 Aug, Nowshera reports 1,500–2,300 m³/s more than Khairabad implies. Khairabad also peaked on 27 Aug, not late on 28 Aug. High water on the Indus (Khairabad in "High Flood") most likely raised the Nowshera water level, which overstates its stage-based discharge. On 30 Aug, once the Indus had fallen, the two agree. So the models' "low and early" peak against Nowshera is partly a gauge artifact: against Khairabad, the inflow peak on 27–28 Aug is about right.

**The fall really is too fast.** On 29–30 Aug every inflow version is about 1,200–1,300 m³/s below even the Khairabad lower bound.

### Candidates computed in HEC-HMS

| Inflow | Calibration NSE / KGE | Withheld NSE / KGE | Peak | 29–30 Aug short of Khairabad |
| --- | --- | --- | --- | --- |
| Baseline (K 12/6, +733) | 0.83 / 0.68 | 0.63 / 0.44 | 7,773, 27 Aug 17:00 PKT | −1,273 / −1,337 |
| v2: Munda peak, routing refit on calibration only | 0.76–0.84 / 0.77 | 0.62–0.69 / 0.42–0.47 | 8,900–10,000, 27 Aug ~06:00 PKT | — |
| **v2 + Charsadda plain storage (baseline K, no refit)** | **0.82 / 0.72–0.75** | **0.64–0.65 / 0.44–0.45** | 8,160–8,610, 27 Aug ~07:00 PKT | −1,180 / −1,260 |

These scores use the 21-point set: daily readings plus timed narrative readings. The plain-storage model spills Swat flow above the Charsadda Road design capacity (150,000 cusecs, from the FFC table) into a linear-reservoir reach. Varying its drain time (24, 48, 72 h) and the Munda peak time changes little.

### What the flood maps show (LISFLOOD-FP reruns, floodplain CSI)

| Scene | Published | v2 + storage | Sensitivity: v2 + 1,300 m³/s on 28–31 Aug |
| --- | ---: | ---: | ---: |
| 28 Aug S2 | 0.86 | 0.86 | 0.86 |
| 29 Aug L8 | 0.83 (POD 0.86) | 0.83 | **0.86 (POD 0.96)** |
| 31 Aug S2 | 0.34 (POD 0.37) | 0.34 | **0.52 (POD 0.62)** |
| 2 Sep S2 | 0.22 | 0.22 | 0.22 |
| 24/25 Aug S1 | 0.11 / 0.19 | same | same |

The rerun of the published case reproduces the published scores exactly. The 1,300 m³/s was taken from Khairabad alone; the satellites were not used to choose it. Both independent sources therefore say the extra falling-limb water was real.

Its source is unidentified. Likely candidates:
- floodwater that bypassed the gauges on the Peshawar and Charsadda plains;
- the Kabul and Swat distributaries, with PDMA readings that carry no times;
- local tributaries.

The 2 Sep and before-flood errors are not inflow problems: they need the low-flow channel, and possibly the downstream boundary. The model's east edge is a free outflow (slope 0.000376) with no Indus backwater.

### Decision needed

The evidence-based inflow is v2 + storage, but it barely changes the flood maps. Promoting a lateral term built from Khairabad, with an unidentified source, would fix most of the 31 Aug miss. It would relax this project's rule against laterals that have no identified catchment, so it needs the owner's approval.

## Promotion — 26 November 2026

The project owner approved promoting **v2 + storage + the Khairabad-derived lateral** as the shared inflow ("Yes, promote it").

**Code changes:**
- `server/promoted_inflow.py` builds the inflow and writes `study/promoted-inflow.json`, which holds the file hashes and the lateral review.
- `server/screening.py` and `server/hecras.py` now read `promoted_inflow.current()`. With no promotion record they fall back to the baseline.

**How the lateral is built:**
- **Before the falling limb:** zero up to 28 Aug 13:00 PKT.
- **Anchors:** 1,183 m³/s at 29 Aug 09:00 PKT and 1,258 m³/s at 30 Aug 10:00 PKT. Each is the shortfall below the Khairabad − Tarbela lower bound.
- **After 30 Aug:** decays with the 48 h plain-storage time constant.
- **Volume:** 358 million m³.
- **Not used:** Nowshera observations and the satellite maps played no part in building it.

**Published results:** at the owner's request, the baseline-inflow results are **not** replaced or hidden until the comparison below is reviewed. Both versions stay visible in the lab.

**What "withheld" means now.** The lateral carries Khairabad's information about 29–30 Aug, which falls in the withheld period. So the new withheld scores show an independent gauge agreeing with Nowshera, not a forecast of unseen days.

### LISFLOOD-FP: `nowshera-public-screen-5626bdd5-8e3e2e414397`

| Check | Before (e2791a7a) | After |
| --- | --- | --- |
| Nowshera FFC 06:00, all 15: NSE / KGE / bias | 0.86 / 0.68 / −7% | **0.92 / 0.75 / +2%** |
| Nowshera FFC 06:00, withheld 8: NSE / KGE | 0.80 / 0.58 | **0.89 / 0.71** (target 0.65 / 0.60 met) |
| WAPDA daily, 15: NSE / KGE | 0.62 / 0.61 | 0.76 / 0.71 |
| Floodplain CSI, 28 Aug S2 | 0.86 | 0.86 |
| Floodplain CSI, 29 Aug L8 | 0.83 (POD 0.86) | **0.87** (POD 0.93) |
| Floodplain CSI, 31 Aug S2 | 0.34 (POD 0.37) | **0.44** (POD 0.50) |
| Floodplain CSI, 2 Sep S2 | 0.22 | 0.22 |
| Floodplain CSI, S1 24/25 Aug, 5 Sep | 0.11 / 0.19 / 0.12 | unchanged |

Numerical checks passed at publication.

**Still open:**
- **Before the flood and 2 Sep:** the models flood dry side channels; the low-flow channel geometry needs fixing.
- **31 Aug:** still below the 0.5 CSI target.
- **Downstream edge:** a free outflow, with no Indus backwater.

## Old vs new inflow: side-by-side comparison — 26 November 2026

Reproduce with `python -m server.nowshera_validation compare`, which writes `validation/nowshera-2022/inflow-comparison.json`. Every check uses the same saved satellite masks and gauge records.

| Check | LISFLOOD-FP: old → new | HEC-RAS: old → new | HEC-RAS zoned: old → new |
| --- | --- | --- | --- |
| Nowshera FFC 06:00, all 15: NSE / KGE | 0.86 / 0.67 → **0.92 / 0.75** | 0.85 / 0.67 → **0.91 / 0.76** | 0.85 / 0.67 → **0.90 / 0.75** |
| Nowshera withheld 8: NSE / KGE (targets 0.65 / 0.60) | 0.80 / 0.58 → **0.89 / 0.71** | 0.78 / 0.55 → **0.86 / 0.68** | 0.79 / 0.56 → **0.85 / 0.68** |
| WAPDA daily 15: NSE / KGE | 0.62 / 0.61 → 0.76 / 0.71 | 0.61 / 0.61 → 0.74 / 0.70 | 0.64 / 0.61 → 0.75 / 0.70 |
| Volume bias, FFC | −7% → +2% | −7% → +3% | −7% → +3% |
| Floodplain CSI, 28 Aug S2 (peak) | 0.86 → 0.86 | 0.83 → 0.83 | 0.76 → 0.77 |
| Floodplain CSI, 29 Aug L8 | 0.83 → **0.87** | 0.89 → 0.85 | 0.82 → 0.78 |
| Floodplain CSI, 31 Aug S2 (falling) | 0.34 → **0.44** | 0.44 → **0.64** | 0.60 → 0.57 (POD 0.78 → 0.98, FAR 0.27 → 0.43) |
| Floodplain CSI, 2 Sep S2 | 0.22 → 0.22 | 0.22 → 0.23 | 0.23 → 0.26 |
| Radar, 24 / 25 Aug and 5 Sep | unchanged | unchanged | unchanged |
| **Mean floodplain CSI, 7 scenes** | **0.381 → 0.402** | **0.389 → 0.414** | 0.394 → 0.388 |

**Independence of each check:**
- **Satellites:** fully independent; they were not used anywhere in building the inflow.
- **Khairabad on 29–30 Aug:** not independent, because the new lateral was built from it.
- **Withheld Nowshera readings:** partly independent. Nowshera itself was not used, but Khairabad covers the same days.

**Verdict:**
- **Gauges:** the promoted inflow is better for all three engines, and it now meets the withheld NSE and KGE targets.
- **Satellites:**
  - It improves the uniform-roughness models: LISFLOOD-FP on 6 of 7 scenes, with none worse, and HEC-RAS on the falling limb, where 31 Aug passes the 0.5 target at 0.64.
  - It slightly worsens zoned HEC-RAS (mean 0.394 → 0.388). That case already over-floods at the peak (FAR 0.16–0.22), so the extra falling-limb water raises false alarms faster than it fills misses. This points at its roughness zoning, not at the inflow.
- **Recommendation:** adopt the promoted inflow for all cases, and keep the zoned-roughness case flagged for roughness review.

## Real satellite view during playback — 27 November 2026

During playback, the lab's **Simulation** panel shows a **Real satellite view** card. It shows the real picture taken closest in time to the shown model frame, and says how far apart the two times are ("Same time", or "Taken 3 h before this model time"). With each picture comes an agreement map (blue: both see water; orange: only the satellite; red: only the model) and its scores, plus a film strip of every picture. The **On the map** buttons put the picture on the 3D map, either side by side with the model (slider) or beneath the model's water.

**The pictures:**

| Pictures | Count | Notes |
| --- | --- | --- |
| Sentinel-2 / Landsat 8, natural colour | 6 | 13 Aug (before the flood), 23, 28, 29 and 31 Aug, 2 Sep |
| Sentinel-1 radar | 3 | 24 and 25 Aug, 5 Sep |
| NASA MODIS Terra and Aqua, 7-2-1 false colour | 36 | Every morning and early afternoon, 19 Aug – 5 Sep; overpass times approximate |

Together, every model hour has a real picture within about 10 h. The MODIS pictures are coarse (250–500 m) but daily. Only the Sentinel and Landsat scenes have scored water maps.

**Data:**
- **Build:** `python -m server.satellite_views build` writes `workspace/results/_satellite/nowshera-2022/` (not in git).
- **API:** `GET /api/results/{id}/satellite`.
- **Sources:**
  - Sentinel and Landsat: read from Microsoft Planetary Computer.
  - MODIS: NASA EOSDIS GIBS (free, no account).
