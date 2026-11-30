import math
from src.risk.crosswind import wind_components


def sigmoid(value):
    return 1 / (1 + math.exp(-max(-60, min(60, value))))


def assess(weather, heading, profile, weights):
    if any(v < 0 for v in weights.values()) or not math.isclose(sum(weights.values()), 1):
        raise ValueError("风险权重必须非负且总和为 1")
    crosswind, headwind = wind_components(weather["wind_speed"], weather["wind_direction"], heading)
    components = {
        "wind": sigmoid((weather["wind_speed"] - profile["wind_safe_mps"]) / 1.6),
        "crosswind": sigmoid((crosswind - profile["crosswind_safe_mps"]) / 1.3),
        "gust": sigmoid((weather["gust"] - profile["gust_safe_mps"]) / 2),
        "rain": sigmoid((weather["rain"] - profile["rain_safe_mm_h"]) / 0.6),
        "visibility": sigmoid((profile["visibility_safe_m"] - weather["visibility"]) / 800),
    }
    contributions = {key: value * weights[key] for key, value in components.items()}
    return {"score": sum(contributions.values()), "components": components,
            "contributions": contributions, "crosswind_mps": crosswind, "headwind_mps": headwind}
