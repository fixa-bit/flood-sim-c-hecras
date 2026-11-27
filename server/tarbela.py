"""Tarbela site: the Indus below Tarbela Dam. Run `python -m server.tarbela --help`.

Forced only by WAPDA's daily Tarbela outflow (a 24-hour mean). The reservoir
above the dam is not modelled: that would need the upper Indus inflow
hydrograph and the dam's gate and tunnel operations. See server/sites.py for
the shared pipeline and docs/TARBELA_MARALA_SITES.md for the review.
"""
from . import sites

SITE = sites.Site(
    id="tarbela", name="Tarbela", river="Indus", structure="Tarbela Dam",
    outlet=(72.6983, 34.0881),
    bounds=(72.44, 33.87, 72.96, 34.31),
    model_crs="EPSG:32643",
    fabdem_tiles=("N33E072", "N34E072"),
    worldcover_tiles=("N33E072",),
    inlet="E",
    inlet_edge=72.648,
    inlet_edge_reason=(
        "A FABDEM/WorldCover profile along HydroRIVERS shows the reservoir surface at 467 m down to the dam "
        "(about 34.092 N), then the Ghazi-Barotha barrage pond at a flat 340.5 m, and the barrage drop of about "
        "11 m near 72.653 E. The inflow enters just below that drop, so the reservoir, the pond and the barrage "
        "are all outside the estimated geometry."
    ),
    major_upland_km2=100_000,
    start="2022-08-20T01:00:00Z", end="2022-09-05T01:00:00Z",
    record_station="tarbela", record_quantity="outflow", record_local_time="12:00",
    record_definition="24-hour mean outflow",
    label="Runnable · Tarbela below-dam screening (daily outflow)",
    title="Indus below Tarbela Dam",
    format="tarbela-below-dam-acc-v1",
    limitations=(
        "Exploratory channel-conditioned LISFLOOD-FP ACC model of the Indus below Ghazi Barrage, about 8 km below Tarbela Dam; not calibrated or an operational forecast.",
        "Forced only by WAPDA's daily Tarbela outflow (24-hour means), placed at 12:00 PKT and interpolated linearly by the engine. Peaks shorter than a day are absent. The project owner accepted daily values because no sub-daily 2022 record is public.",
        "The Tarbela reservoir and the Ghazi-Barotha pond are not modelled. The Ghazi-Barotha power channel diversion (up to its design discharge of about 1,600 m³/s) is not subtracted, so river flows below the barrage are overstated by whatever the channel carried.",
        "WorldCover water footprints and a monotone FABDEM water-surface profile define estimated channel geometry. Bed levels use rectangular Manning normal depths at the first boundary value; they are not surveyed.",
        "Tributaries entering the reach from the surrounding hills receive no inflow.",
        "100 m terrain averaging, estimated bathymetry, assumed land-cover roughness, zero rainfall/infiltration and a free downstream boundary are explicit screening assumptions.",
        "A 72-hour constant-flow numerical warm-up precedes the displayed period and is excluded from publication.",
        "No downstream gauge lies inside the window, so there are no discharge skill scores; no matched satellite flood extent is available.",
    ),
    notes=(
        "The reservoir above Tarbela Dam and the Ghazi-Barotha barrage pond are not modelled. The model starts just "
        "below Ghazi Barrage and is forced only by WAPDA's daily Tarbela outflow, without subtracting the Ghazi-Barotha "
        "power channel diversion. Daily means miss peaks shorter than a day. No downstream gauge lies inside the "
        "window, so there are no discharge skill scores."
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
