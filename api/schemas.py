from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field, model_validator


DataMode = Literal["DEMO_SYNTHETIC", "REAL_HISTORICAL", "LIVE_FORECAST"]


class GridPoint(BaseModel):
    row: int
    col: int


class RiskPolicy(BaseModel):
    precipitation_model: Literal['hurdle','additive'] = 'hurdle'
    scenario_model: Literal['conditional','trajectory'] = 'conditional'
    observation_assist: bool = True
    budget_enabled: bool = False
    risk_budget: float = Field(default=.10, ge=0, le=.5)
    scenario_samples: Literal[128, 256, 512] = 256
    time_aware: bool = True
    max_duration_minutes: float = Field(default=60, ge=5, le=120)
    max_energy_wh: float = Field(default=240, ge=5, le=2000)
    max_turn_deg: Literal[45, 90, 135, 180] = 90


class MissionRequest(RiskPolicy):
    optimized: bool = True
    spatial_weather: bool = False
    mode: DataMode = "REAL_HISTORICAL"
    altitude_m: Literal[60, 80, 100, 120] = 80
    hour: int = Field(default=0, ge=0, le=8760)
    refresh_weather: bool = False
    decision_time: AwareDatetime | None = None
    start: GridPoint | None = None
    goal: GridPoint | None = None
    uav_profile: Literal["demo_quad", "demo_inspection", "mavic3e_inspection"] = "demo_quad"
    risk_weight: float = Field(default=6.0, ge=0, le=20)
    uncertainty_weight: float = Field(default=4.0, ge=0, le=20)

    @model_validator(mode="after")
    def validate_mode_hour(self):
        if self.mode != "REAL_HISTORICAL" and self.hour > 47:
            raise ValueError("实时预报和模拟模式的时间偏移必须在 0—47 小时")
        if self.decision_time is not None and self.mode != "REAL_HISTORICAL":
            raise ValueError("固定决策时刻仅用于历史候选方案的复现")
        return self


class ReplanRequest(BaseModel):
    mission_id: str
    route_method: Literal["shortest", "weather", "robust"] = "robust"
    current_fraction: float = Field(default=0.42, ge=0, lt=1)


class MissionOptimizationRequest(RiskPolicy):
    spatial_weather: bool = False
    altitudes_m: list[Literal[60, 80, 100, 120]] = Field(default=[60, 80, 100, 120], min_length=1, max_length=4)
    start_hour: int = Field(default=0, ge=0, le=8760)
    horizon_hours: int = Field(default=6, ge=1, le=6)
    start: GridPoint | None = None
    goal: GridPoint | None = None
    uav_profile: Literal["demo_quad", "demo_inspection", "mavic3e_inspection"] = "demo_quad"
    delay_penalty: float = Field(default=.02, ge=0, le=1)
    uncertainty_weight: float = Field(default=1., ge=0, le=10)
    route_risk_weight: float = Field(default=6., ge=0, le=20)
    route_uncertainty_weight: float = Field(default=4., ge=0, le=20)


class StableUpdateRequest(BaseModel):
    mission_id: str
    current_fraction: float = Field(default=0, ge=0, lt=1)
    weather_hour: int | None = Field(default=None, ge=0, le=8760)
    event: bool = False
    switch_cost_s: float = Field(default=30, ge=0, le=600)
    minimum_gain: float = Field(default=.05, ge=0, le=.5)

