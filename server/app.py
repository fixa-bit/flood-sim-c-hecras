from contextlib import asynccontextmanager
import gzip
import json
from pathlib import Path
from uuid import uuid4
from threading import Lock
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Query
from fastapi import Path as FastApiPath
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from .domain import prepare_domain
from .engines import CACHED_DETAIL, cached_public_result
from .models import Scenario, StrictModel
from pydantic import Field
from .store import ROOT, assets, read_json, write_json
from .worker import bind, execute, preflight, recover_interrupted_jobs, runtimes

@asynccontextmanager
async def lifespan(_app):
    recover_interrupted_jobs()
    yield


app = FastAPI(title="Pakistan Flood Lab — local model services", version="1.0.0", lifespan=lifespan)
(ROOT / "results").mkdir(parents=True, exist_ok=True)
app.mount("/outputs", StaticFiles(directory=ROOT / "results"), name="outputs")
compute_lock = Lock()


@app.middleware("http")
async def local_mutations(request: Request, call_next):
    # Local tooling should not accept cross-site writes from arbitrary websites.
    origin = request.headers.get("origin")
    if request.method not in {"GET", "HEAD", "OPTIONS"} and origin and origin not in {"http://localhost:5174", "http://127.0.0.1:5174", "http://localhost:8010", "http://127.0.0.1:8010"}:
        return JSONResponse({"detail": "Only local development origins may mutate this workspace."}, status_code=403)
    return await call_next(request)


@app.get("/api/health")
def health():
    return {"status": "ok", "pilot": "nowshera", "runtimes": runtimes()}


@app.get("/api/assets")
def list_assets(site: str | None = Query(None, pattern=r"^[a-z]{1,32}$")):
    try:
        return assets(site)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from exc


@app.get("/api/terrain/metadata")
def map_terrain():
    from .map_context import viewer_terrain_metadata
    return viewer_terrain_metadata()


@app.get("/api/terrain/{level}/{x}/{y}.bin")
def map_terrain_tile(level: int, x: int, y: int):
    from .map_context import terrain_tile
    try:
        content = terrain_tile(level, x, y)
        return Response(content, media_type="application/octet-stream", headers={"Cache-Control": "no-cache"})
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/river-context")
def map_river(lon: float = Query(ge=60, le=80), lat: float = Query(ge=23, le=38)):
    from .map_context import river_context
    try:
        return river_context(lon, lat)
    except ValueError as exc:
        return {"available": False, "reason": str(exc)}


@app.get("/api/study")
def public_study():
    import csv
    from .study import STUDY
    result = {name: read_json(STUDY / filename) for name, filename in {
        "boundaries": "boundary-review.json", "moisture": "moisture-review.json", "rainfall": "rainfall-review.json", "routing": "routing-calibration.json",
        "inflow_improvement": "inflow-improvement.json"}.items()}
    geometry = read_json(ROOT / "geometry" / "latest.json")
    if geometry:
        geometry["available_cases"] = []
        for path in sorted((ROOT / "hecras" / "variants").glob("*.json")):
            case = read_json(path)
            metadata = read_json(Path(case["project"]) / "hecras-case.json", {})
            if case.get("ready") and metadata.get("roughness_zones", {}).get("fingerprint") == geometry["fingerprint"]:
                geometry["available_cases"].append({"id": case["scenario"]["id"], "label": case["label"], "result_id": case["result_id"]})
    result["geometry_roughness"] = geometry
    path = STUDY / "hms-nowshera-hourly-modeled.csv"
    result["hydrograph"] = None
    if path.exists() and result["routing"]:
        from .store import file_hash
        expected_hash = result["routing"].get("output_csv_sha256")
        if expected_hash and expected_hash != file_hash(path):
            raise HTTPException(409, "Study output changed after calibration. Recompute the study before plotting it.")
        with path.open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        result["hydrograph"] = {"station_id": "nowshera", "samples": [{"time": row["time"], "simulated_m3s": float(row["discharge_m3s"]),
            "observed_m3s": float(row["observed_m3s"]) if row["observed_m3s"] else None} for row in rows],
            "metrics": result["routing"]["scores"]["validation"]}
    return result


@app.get("/api/schema")
def schema():
    return Scenario.model_json_schema()


@app.post("/api/scenarios/validate")
def validate(scenario: Scenario):
    return scenario.model_dump(mode="json")


@app.post("/api/preflight")
def check(scenario: Scenario):
    return preflight(scenario)


class ModelBindingRequest(StrictModel):
    scenario: Scenario
    project: str = Field(min_length=1)
    plan: str = Field(min_length=1)
    review: str = Field(min_length=1)


@app.post("/api/model-bindings")
def attach_model(request: ModelBindingRequest):
    try:
        project = Path(request.project)
        if not project.is_absolute():
            raise ValueError("Enter the absolute path to the prepared model folder.")
        binding = bind(request.scenario, project, request.plan, request.review)
        return {key: binding[key] for key in ["scenario_sha256", "engine", "plan"]}
    except (ValueError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/api/domain")
def domain(scenario: Scenario):
    try:
        return prepare_domain(scenario)
    except (ValueError, OSError) as exc:
        raise HTTPException(422, str(exc)) from exc


SUMMARY_OMITS = {"frames", "hydrographs"}


def result_summary(result):
    """Listing entry: everything except per-frame overlays and gauge series."""
    return {**{key: value for key, value in result.items() if key not in SUMMARY_OMITS}, "frame_count": len(result.get("frames", []))}


@app.get("/api/results")
def results():
    manifests = (read_json(path) for path in sorted((ROOT / "results").glob("*/manifest.json")))
    return [result_summary(result) for result in manifests if not result.get("superseded_by")]


@app.get("/api/results/{result_id}")
def result_detail(result_id: str = FastApiPath(pattern=r"^[A-Za-z0-9_-]{1,200}$")):
    result = read_json(ROOT / "results" / result_id / "manifest.json")
    if result is None:
        raise HTTPException(404, "Unknown result")
    return result


RESULT_ID = FastApiPath(pattern=r"^[A-Za-z0-9_-]{1,200}$")


@app.get("/api/results/{result_id}/satellite")
def result_satellite(result_id: str = RESULT_ID):
    """Real satellite pictures of the event, each paired with the nearest model frame and scored."""
    from .satellite_views import scene_report
    if not (ROOT / "results" / result_id / "manifest.json").is_file():
        raise HTTPException(404, "Unknown result")
    try:
        return scene_report(result_id)
    except (ValueError, OSError) as exc:
        return {"available": False, "reason": str(exc), "scenes": []}


@app.get("/api/results/{result_id}/exposure")
def result_exposure(result_id: str = RESULT_ID):
    from .exposure import compute_exposure
    if not (ROOT / "results" / result_id / "manifest.json").is_file():
        raise HTTPException(404, "Unknown result")
    try:
        return {"available": True, **compute_exposure(result_id)}
    except ValueError as exc:
        return {"available": False, "reason": str(exc)}


@app.get("/api/results/{result_id}/exposure/columns")
def result_exposure_columns(request: Request, result_id: str = RESULT_ID):
    from .exposure import exposure_columns
    if not (ROOT / "results" / result_id / "manifest.json").is_file():
        raise HTTPException(404, "Unknown result")
    try:
        body = json.dumps({"available": True, **exposure_columns(result_id)}, separators=(",", ":")).encode()
    except ValueError as exc:
        return {"available": False, "reason": str(exc)}
    # Hundreds of per-frame series compress roughly tenfold.
    if "gzip" in request.headers.get("accept-encoding", ""):
        return Response(gzip.compress(body, 6), media_type="application/json",
                        headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"})
    return Response(body, media_type="application/json")


@app.get("/api/results/{result_id}/tributaries")
def result_tributaries(result_id: str = RESULT_ID):
    from .tributaries import audit
    if not (ROOT / "results" / result_id / "manifest.json").is_file():
        raise HTTPException(404, "Unknown result")
    try:
        return {"available": True, **audit(result_id)}
    except ValueError as exc:
        return {"available": False, "reason": str(exc)}


@app.get("/api/exposure")
def exposure_layers():
    from .exposure import layer_summary
    return layer_summary()


@app.get("/api/exposure/population.png")
def exposure_population_overlay():
    from .exposure import overlay_path
    path = overlay_path()
    if path is None:
        raise HTTPException(404, "Population layer not acquired or changed; run python -m server.exposure acquire")
    return Response(path.read_bytes(), media_type="image/png", headers={"Cache-Control": "no-cache"})


@app.get("/api/exposure/facilities")
def exposure_facilities():
    from .exposure import facilities_geojson
    try:
        return facilities_geojson()
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/prepared-cases")
def list_prepared_cases():
    from .screening import prepared_cases
    hecras_case = read_json(ROOT / "hecras" / "case.json")
    variants = [read_json(path) for path in sorted((ROOT / "hecras" / "variants").glob("*.json"))]
    from .warsak import prepared_cases as warsak_cases
    from .tarbela import prepared_cases as tarbela_cases
    from .marala import prepared_cases as marala_cases
    return (prepared_cases() + ([hecras_case] if hecras_case else []) + [case for case in variants if case.get("ready")]
            + warsak_cases() + tarbela_cases() + marala_cases())


@app.get("/api/observations")
def observation_summary():
    """Stations with observed 2022 flows (FFC 06:00 readings, WAPDA daily values)."""
    from .observations import observed
    return observed() or {"stations": {}, "rules": [], "available": False}


@app.get("/api/observations/{station_id}")
def observation_rows(station_id: str = FastApiPath(pattern=r"^[a-z][a-z-]{1,40}$")):
    from .observations import observed
    result = observed(station_id)
    if result is None:
        raise HTTPException(404, "Observed table not built; run python -m server.observations build")
    return result


@app.get("/api/sites/warsak")
def warsak_status():
    """What the Warsak below-dam model has ready, and what it still needs."""
    from .warsak import status
    return status()


@app.get("/api/sites/{site_id}")
def site_status(site_id: str):
    """What a below-structure site model (Tarbela, Marala) has ready, and what it still needs."""
    if site_id not in {"tarbela", "marala"}:
        raise HTTPException(404, f"No prepared hydraulic site {site_id!r}.")
    import importlib
    return importlib.import_module(f".{site_id}", __package__).status()


def background_compute(scenario, job_id):
    try:
        execute(scenario, job_id)
    finally:
        compute_lock.release()


@app.post("/api/jobs", status_code=202)
def create_job(scenario: Scenario, background_tasks: BackgroundTasks):
    check = preflight(scenario)
    if not check["ready"]:
        raise HTTPException(409, check)
    binding = read_json(ROOT / "bindings" / f"{check['scenario_sha256']}.json", {})
    try:
        cached = cached_public_result(scenario, binding.get("project"))
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if cached:
        job_id = uuid4().hex
        job = {"id": job_id, "state": "published", "scenario_sha256": check["scenario_sha256"], "result_id": cached["id"],
               "detail": CACHED_DETAIL}
        write_json(ROOT / "jobs" / job_id / "status.json", job)
        write_json(ROOT / "jobs" / job_id / "scenario.json", scenario.model_dump(mode="json"))
        return job
    if not compute_lock.acquire(blocking=False):
        raise HTTPException(409, "A model is already computing in this local worker.")
    try:
        job_id = uuid4().hex
        job = {"id": job_id, "state": "queued", "scenario_sha256": check["scenario_sha256"]}
        write_json(ROOT / "jobs" / job_id / "status.json", job)
        write_json(ROOT / "jobs" / job_id / "scenario.json", scenario.model_dump(mode="json"))
        background_tasks.add_task(background_compute, scenario, job_id)
    except BaseException:
        # Until the task is scheduled, nothing else will release the lock.
        compute_lock.release()
        raise
    return job


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    if len(job_id) != 32 or any(c not in "0123456789abcdef" for c in job_id):
        raise HTTPException(404, "Unknown job")
    job = read_json(ROOT / "jobs" / job_id / "status.json")
    if job is None:
        raise HTTPException(404, "Unknown job")
    return job
