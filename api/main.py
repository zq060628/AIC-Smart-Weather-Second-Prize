from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from api.adapters.core_adapter import (MISSIONS, MODES, ROUTES, ROOT, explain, flight_window,
                                       plan_mission, replan_mission, risk_field_payload,
                                       weather_field_payload, weather_timeline)
from api.schemas import MissionRequest, ReplanRequest, MissionOptimizationRequest, StableUpdateRequest


app = FastAPI(title="AeroWeather 3D Command Center API", version="0.2.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "aeroweather-3d-api", "core": "existing-python-core"}


@app.get("/api/metadata")
def metadata():
    return {"project": "AeroWeather / 智航云盾", "api_version": "0.2.0",
            "build_id": "workbench-architecture-v2",
            "capabilities": ["joint-optimization", "event-risk-field", "immutable-replan-snapshots",
                             "historical-weather-timeline", "regional-live-forecast", "scenario-risk-budget", "stable-replanning", "conditional-residual-scenarios", "space-time-error-blocks", "causal-station-visibility", "documented-uav-profile"],
            "supported_altitudes_m": [60, 80, 100, 120],
            "mission_label": "simulated mission endpoints",
            "route_methods": ["direct", "shortest", "weather", "robust", "budget"],
            "planner_scope": "fixed-altitude baselines and arrival-time scenario-budget planning",
            "artifacts_available": {
                "real_dataset": (ROOT / "data/processed/paired/real_weather_pairs.parquet").exists(),
                "real_models": (ROOT / "outputs/real/models/manifest.json").exists(),
            }}


@app.get("/api/modes")
def modes():
    return {"modes": [{"id": key, **value} for key, value in MODES.items()]}


@app.get("/api/weather/timeline")
def get_weather_timeline(mode: Literal["REAL_HISTORICAL", "LIVE_FORECAST"] = "REAL_HISTORICAL"):
    return weather_timeline(mode)


@app.post("/api/mission/plan")
def mission_plan(request: MissionRequest):
    try:
        return plan_mission(request)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/mission/optimize")
def mission_optimize(request: MissionOptimizationRequest):
    from api.adapters.core_adapter import optimize_mission
    try:
        return optimize_mission(request)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/mission/replan")
def mission_replan(request: ReplanRequest):
    try:
        return replan_mission(request.mission_id, request.route_method, request.current_fraction)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Unknown mission") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post('/api/mission/stable-update')
def mission_stable_update(request: StableUpdateRequest):
    from api.adapters.budget_service import refresh_budget
    try:
        return refresh_budget(request)
    except KeyError as exc:
        raise HTTPException(status_code=404,detail='任务已过期，请重新生成') from exc
    except ValueError as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@app.get("/api/weather/field")
def weather_field(mission_id: str = Query(...)):
    if mission_id not in MISSIONS:
        raise HTTPException(status_code=404, detail="Unknown mission")
    return {"mission_id": mission_id, "metadata": MISSIONS[mission_id]["result"]["metadata"],
            **weather_field_payload(MISSIONS[mission_id]["grid"])}


@app.get("/api/risk/field")
def risk_field(mission_id: str = Query(...), heading_deg: float = Query(45, ge=0, le=360)):
    if mission_id not in MISSIONS:
        raise HTTPException(status_code=404, detail="Unknown mission")
    mission = MISSIONS[mission_id]
    from api.adapters.core_adapter import configs
    config, _, _ = configs()
    payload={"mission_id": mission_id, "metadata": mission["result"]["metadata"],
            **risk_field_payload(mission["grid"], mission["profile"], config["risk"]["weights"],
                                 config["risk"]["critical"], heading_deg)}
    if mission['request'].budget_enabled:
        from api.adapters.budget_service import weather_engine,scenario_field
        return scenario_field(payload,weather_engine(mission['request'],mission['grid'],mission['profile'],config['risk']['weights']),heading_deg)
    return payload


@app.get("/api/route/{route_id:path}")
def route(route_id: str):
    try:
        mission_id, method = ROUTES[route_id]
        mission = MISSIONS[mission_id]
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown route")
    if method in mission.get("replan_snapshots", {}):
        return mission["replan_snapshots"][method]["payload"]
    if method == "replanned":
        from api.adapters.core_adapter import route_payload
        return route_payload(mission["replanned"], mission["event_grid"], mission["request"].altitude_m, route_id)
    return mission["result"]["routes"][method]


@app.get("/api/explain/{route_id:path}")
def route_explanation(route_id: str):
    try:
        mission_id, method = ROUTES[route_id]
        return explain(mission_id, method)
    except KeyError:
        raise HTTPException(status_code=404, detail="Unknown route")


@app.get("/api/flight-window")
def get_flight_window(mode: Literal["REAL_HISTORICAL", "LIVE_FORECAST", "DEMO_SYNTHETIC"] = "REAL_HISTORICAL",
                      altitude_m: Literal[60, 80, 100, 120] = 80,
                      start_hour: int = Query(0, ge=0, le=42),
                      uav_profile: Literal["demo_quad", "demo_inspection"] = "demo_quad", optimized: bool = True):
    if mode not in MODES:
        raise HTTPException(status_code=422, detail="Unsupported mode")
    return flight_window(mode, altitude_m, start_hour, uav_profile, optimized)
