# Tarbela and Marala sites — prepared and run 10 November 2026

Two more hydraulic sites beside Nowshera and Warsak. Each is an exploratory **LISFLOOD-FP screening case**, forced only by a **WAPDA daily discharge record**. Both are runnable from **Run a scenario case**.

| | Tarbela | Marala |
| --- | --- | --- |
| Reach | Indus below Ghazi Barrage, ~8 km below Tarbela Dam | Chenab from ~20 km above Marala Barrage, through it, to the window's west edge |
| Boundary | WAPDA daily **outflow**, 24-hour mean, placed at 12:00 PKT | WAPDA daily **inflow**, the 06:00 PKT reading |
| Event window | 20 Aug – 5 Sep 2022 | 20 Jul – 25 Aug 2022, around Marala's own 2022 peaks |
| Grid | 144 × 386 cells at 100 m, UTM 43N (556 km²) | 320 × 386 cells at 100 m, UTM 43N (1,235 km²) |
| River enters / leaves | east edge / west edge | east edge / west edge |

Code: `server/sites.py` holds the shared pipeline. `server/tarbela.py` and `server/marala.py` hold each site's configuration, reasons and limitations. Inputs live in each site's own catalog, `workspace/sites/<site>/assets.json`. Nowshera's and Warsak's catalogs and bindings are unchanged.

## Why daily values

No sub-daily 2022 discharge record is public for either structure. The only complete records are WAPDA's daily values (see [observed flows](OBSERVED_FLOWS_2022.md)). Warsak refuses boundary records with gaps over 3 hours. For these two sites, the project owner chose on 10 November 2026 to accept daily values. The build step accepts gaps of at most **24 hours**, which means one value per day with no missing day. The engine interpolates linearly between the daily values.

Daily values miss short peaks. At Marala, NDMA reports the 2022 maximum as **225,836 cusecs at 18:00 on 28 July**. The highest 06:00 reading of the season was 156,000 cusecs, on 16 August. Results from these cases are therefore lower bounds on peak flooding wherever a peak fell between readings.

## Model areas

Each model sits inside the app's 20 km station window. The inflow edge is moved inward so the model starts below the structure.

**Tarbela.** A FABDEM/WorldCover profile along HydroRIVERS shows three reaches:
1. the reservoir surface at 467 m, down to the dam at about 34.092 N;
2. the Ghazi-Barotha barrage pond, at a flat 340.5 m;
3. the barrage drop of about 11 m near 72.653 E.

The east edge sits at **72.648 E**, just below that drop. The reservoir, the pond and the barrage are therefore all outside the estimated geometry. The Siran joins the reservoir above the dam, so no major tributary enters the model. The Ghazi-Barotha power channel leaves the pond southwestward. It is mapped water, but it is not connected to the river corridor, and it is left out.

**Marala.** The Chenab reaches the app window at its northeast corner, which makes the entry edge ambiguous. At **74.60 E** the river crosses the east edge cleanly, so the barrage pond and the reach below it lie inside the model. Mapped water joined to the river included the canals heading south from the barrage and a tributary from the east. So the corridor keeps only mapped water within **3 km** of the main HydroRIVERS Chenab line. That leaves out 1,781 mapped-water cells: the canals and minor tributaries beyond their first few kilometres. The unmasked water map is kept in `geometry/mapped-water-fraction-unmasked.tif`.

## Inputs

| Input | Source | Tarbela | Marala |
| --- | --- | --- | --- |
| Terrain | FABDEM v1.2 | Tiles N33E072 + N34E072 (already downloaded for Nowshera) | Tile N32E074 |
| Land cover | ESA WorldCover 2021 v200 | Tile N33E072 | Tile N30E072 |
| Rivers | HydroRIVERS v1.0 (Asia layer already downloaded) | Extract around the site | Extract around the site |
| Catchment | HydroBASINS level-8 candidate union upstream of the station | Review required | Review required |
| Soil | SoilGrids 2.0, 0–5 cm | Unused by the gauge-driven model; required by preflight | Same |
| Boundary | WAPDA river-flow workbook, GHRAPH sheet | 365 daily outflow values, 2022 | 365 daily inflow values, 2022 |

WorldCover is read from the official S3 bucket. On networks that reset the regional bucket name, the code retries the same file through the path-style address.

## Channel and boundaries

| | Tarbela | Marala |
| --- | --- | --- |
| Mapped-water corridor (≥ 25% water) | 1,510 cells, 17.0 km along its centerline | 5,210 cells, 46.7 km along its centerline |
| Corridor widths | 309–1,894 m | 282–3,965 m (widest at the barrage pond) |
| Reference water surface | 324.5 → 303.9 m, slope 0.00125 | 264.5 → 233.0 m, slope 0.00068 |
| Inlet | 400 m of corridor cells on the east edge | 800 m of corridor cells on the east edge |
| Warm-up flow (value at the event start) | 7,070 m³/s | 1,727 m³/s |
| Estimated normal depths | 2.4–7.1 m | 0.7–3.6 m |
| Bed lowering (median / max) | 4.7 m / 10.7 m | 2.0 m / 12.9 m |

Bed levels are the monotone FABDEM water surface minus a rectangular Manning normal depth at the warm-up flow. They are not surveyed. Marala's 12.9 m maximum is at one raised crossing of the river, near 74.369 E, 32.638 N. In FABDEM it is probably a bridge approach or embankment, and the estimated channel cuts through it. That has not been verified.

The downstream boundary is free outflow on the west edge at the mapped-water slope. The other edges are closed. The modelled outflow is the sum of one-cell virtual gauge sections, two cells inside the west edge, measuring flow toward the west.

**Warm-up.** Each run starts with 72 hours at a constant flow. The flow is the boundary value at the event start, interpolated between the daily values on either side, and it is held unchanged until the warm-up ends. The first Tarbela build used the last daily value *before* the start, 18 hours earlier. The flow then changed during the last hours of the warm-up, and publication correctly refused the run: outflow was 10% off a steady state, against a 2% limit. The warm-up is now fixed as described.

## Numerical checks

Smoke tests ran the real geometry with a constant **test** flow: each station's FFD "low flood" limit (Tarbela 2.5 lakh cusecs = 7,079 m³/s; Marala 1 lakh cusecs = 2,832 m³/s). Each covered the 72-hour warm-up plus six hours, in a scratch folder under `workspace/sites/<site>/smoke/`. They were never bound or published.

| Check | Tarbela | Marala | Limit |
| --- | ---: | ---: | ---: |
| Outflow vs inflow, last 6 warm-up hours | 0.0004% | 0.0002% | 2% |
| West-edge section vs inflow | 0.0006% | 0.0011% | 2% |
| Storage range | 0.0006% | 0.0001% | 1% |
| Centerline wet / inlet-to-outlet connection | 100% / yes | 100% / yes | ≥ 95% / yes |
| Volume error | 0.0002% | 0.0007% | 0.1% |

## Results

Both cases were run through the app's job path, the same one **Prepare & run case** uses, and published after passing every check. Run times on this machine, with 2 engine threads: Tarbela 1.6 minutes, Marala 4.9 minutes.

| | Tarbela | Marala |
| --- | ---: | ---: |
| Result ID | `tarbela-below-structure-2022-e2911776579d` | `marala-below-structure-2022-4632bb7ee424` |
| Published hourly frames | 384 (20 Aug 01:00 – 5 Sep 00:00 UTC) | 864 (20 Jul 01:00 – 25 Aug 00:00 UTC) |
| Peak boundary value | 10,616 m³/s (27 Aug daily mean) | 4,415 m³/s (16 Aug 06:00 PKT reading) |
| Peak modelled outflow at the west edge | 10,543 m³/s, 27 Aug 09:00 UTC | 4,277 m³/s, 16 Aug 09:00 UTC |
| Maximum depth | 9.6 m | 5.6 m |
| Maximum wet area (> 5 cm) | 21.1 km² | 76.5 km² |
| Volume error | 0.0002% | 0.0012% |
| Warm-up: outflow / section / storage | 0.0003% / 0.0014% / 0.0005% | 0.0004% / 0.0008% / 0.0001% |
| Wet outside the mapped channel at the event start | 1.0 km² | 14.4 km² |

The peaks reach the west edge about 2 hours (Tarbela, 17 km) and 8 hours (Marala, 47 km including the barrage pond) after the boundary. They are slightly attenuated. These are numerical results of a screening model forced by daily values. They are not validated flood extents.

## Population and facilities

WorldPop 2022 population and OpenStreetMap facilities cover both model windows. The **Population**, **Population 3D** and **Facilities** map views and the exposure panel work for these results as they do for Nowshera. Coverage and first numbers are in [exposure coverage](EXPOSURE_AND_TRIBUTARIES.md#coverage).

## Limitations

Both sites:
- Exploratory, channel-conditioned and uncalibrated; not an operational forecast or flood warning.
- Forced only by daily values; short peaks are absent.
- 100 m terrain averaging, estimated bathymetry, assumed land-cover roughness, zero rainfall and infiltration, and a free downstream boundary are explicit screening assumptions.
- No downstream gauge lies inside either window, so there are no discharge skill scores. No matched satellite flood extent is available.

Tarbela:
- The Ghazi-Barotha power channel diversion is not subtracted, so river flows below the barrage are overstated by whatever the channel carried. Its design discharge is about 1,600 m³/s.
- Tributaries entering from the surrounding hills receive no inflow.

Marala:
- The barrage is represented only by terrain, as if its gates were fully raised.
- Canal withdrawals (Upper Chenab Canal, Marala-Ravi Link) are not subtracted, so flows below the barrage are overstated.
- The tributary joining from the east just above the barrage (about 2,900 km² in HydroRIVERS, likely the Jammu Tawi) is part of the barrage inflow. It enters with the Chenab at the east edge rather than through its own channel.

## Reproduce

```powershell
.\.venv\Scripts\python.exe -m server.tarbela acquire        # or server.marala
.\.venv\Scripts\python.exe -m server.tarbela geometry
.\.venv\Scripts\python.exe -m server.tarbela smoke 7079.2     # Marala: 2831.7
.\.venv\Scripts\python.exe -m server.tarbela inflow         # needs python -m server.observations build
.\.venv\Scripts\python.exe -m server.tarbela build
.\.venv\Scripts\python.exe -m server.tarbela status         # also GET /api/sites/tarbela
```

Then, in the app, choose **Run a scenario case → Runnable · Tarbela below-dam screening (daily outflow) → Prepare & run case → Play**. HEC-RAS cases for these sites are not prepared yet.
