"""Marala site: the Chenab through Marala Barrage. Run `python -m server.marala --help`.

Forced only by WAPDA's daily Marala inflow (the 06:00 reading). Canal
withdrawals at the barrage are not modelled, and the barrage is treated as
open terrain, as in a flood with its gates raised. See server/sites.py for
the shared pipeline and docs/TARBELA_MARALA_SITES.md for the review.
"""
from . import sites

SITE = sites.Site(
    id="marala", name="Marala", river="Chenab", structure="Marala Barrage",
    outlet=(74.4644, 32.6722),
    bounds=(74.21, 32.45, 74.72, 32.89),
    model_crs="EPSG:32643",
    fabdem_tiles=("N32E074",),
    worldcover_tiles=("N30E072",),
    inlet="E",
    inlet_edge=74.60,
    inlet_edge_reason=(
        "The Chenab reaches the app window at its north-east corner, which makes the entry edge ambiguous. At "
        "74.60 E the river crosses the east edge cleanly, about 20 km upstream of the barrage, so the barrage "
        "pond and the reach below it lie inside the model."
    ),
    major_upland_km2=20_000,
    corridor_buffer_m=3000,
    start="2022-07-20T01:00:00Z", end="2022-08-25T01:00:00Z",
    record_station="marala", record_quantity="inflow", record_local_time="06:00",
    record_definition="06:00 reading of the barrage inflow",
    label="Runnable · Marala barrage screening (daily inflow)",
    title="Chenab through Marala Barrage",
    format="marala-barrage-acc-v1",
    limitations=(
        "Exploratory channel-conditioned LISFLOOD-FP ACC model of the Chenab from about 20 km above Marala Barrage to the west edge of the app window; not calibrated or an operational forecast.",
        "Forced only by WAPDA's daily Marala inflow (the 06:00 PKT reading), interpolated linearly by the engine. Peaks between readings are absent: NDMA reports a 2022 maximum of 225,836 cusecs at 18:00 on 28 July, while the highest 06:00 reading was 156,000 cusecs on 16 August.",
        "The whole barrage inflow enters with the Chenab at the east edge. A tributary joining from the east just above the barrage (about 2,900 km² in HydroRIVERS, likely the Jammu Tawi) is part of that inflow and receives no separate boundary.",
        "The barrage is represented only by terrain, as if its gates were fully raised. Canal withdrawals (Upper Chenab Canal, Marala-Ravi Link) are not subtracted, so flows below the barrage are overstated by those diversions.",
        "Mapped water farther than 3 km from the main HydroRIVERS channel (canals, minor tributaries) is left out of the estimated channel. WorldCover footprints and a monotone FABDEM surface define the remaining channel; bed levels are Manning normal depths at the first boundary value, not surveyed.",
        "100 m terrain averaging, estimated bathymetry, assumed land-cover roughness, zero rainfall/infiltration and a free downstream boundary are explicit screening assumptions.",
        "A 72-hour constant-flow numerical warm-up precedes the displayed period and is excluded from publication.",
        "No downstream gauge lies inside the window, so there are no discharge skill scores; no matched satellite flood extent is available.",
    ),
    notes=(
        "The window, 20 July to 25 August 2022, covers Marala's 2022 flood readings. The barrage is represented only "
        "by terrain and canal withdrawals are not modelled. Forced only by WAPDA's daily 06:00 Marala inflow; peaks "
        "between readings are absent. No downstream gauge lies inside the window, so there are no discharge skill scores."
    ),
)

# The worker checks a bound project's marker against this format.
FORMAT = SITE.format


def finish_and_publish(s, project):
    from .screening import finish_and_publish as publish_screening
    return publish_screening(s, project, marker=SITE.marker, fmt=SITE.format)


def cached_result(s):
    from .screening import cached_result as screening_cached
    return screening_cached(s)


def prepared_cases():
    return sites.prepared_cases(SITE)


def status():
    return sites.status(SITE)


if __name__ == "__main__":
    sites.main(SITE)
