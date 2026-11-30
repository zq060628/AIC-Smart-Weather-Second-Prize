"""Vectorized Monte Carlo on a weather snapshot, cached by heading."""
import math
import numpy as np
from src.risk.envelope import physical_exceedance


def risk_contributions(weather, heading, profile, weights):
    if set(weights) != {"wind", "crosswind", "gust", "rain", "visibility"} or any(w < 0 for w in weights.values()) or not math.isclose(sum(weights.values()), 1):
        raise ValueError("风险权重必须包含五项、非负且和为 1")
    def sigmoid(value):
        return 1 / (1 + np.exp(-np.clip(value, -60, 60)))
    cross = np.abs(weather["wind_speed"] * np.sin(np.deg2rad(weather["wind_direction"] - heading)))
    return {
        "wind": weights["wind"] * sigmoid((weather["wind_speed"] - profile["wind_safe_mps"]) / 1.6),
        "crosswind": weights["crosswind"] * sigmoid((cross - profile["crosswind_safe_mps"]) / 1.3),
        "gust": weights["gust"] * sigmoid((weather["gust"] - profile["gust_safe_mps"]) / 2),
        "rain": weights["rain"] * sigmoid((weather["rain"] - profile["rain_safe_mm_h"]) / .6),
        "visibility": weights["visibility"] * sigmoid((profile["visibility_safe_m"] - weather["visibility"]) / 800),
    }


class RiskEvaluator:
    def __init__(self, grid, profile, weights, critical=.85, samples=64, seed=42):
        self.grid, self.profile, self.weights, self.critical = grid, profile, weights, critical
        self.cache = {}
        self.sampled = {k: v[None, :, :] for k, v in grid.fields.items()}
        if grid.residual_model is not None:
            draws = grid.residual_model.sample(samples, seed)
            scale = grid.uncertainty_scale if grid.uncertainty_scale is not None else np.ones(grid.shape)
            for i, variable in enumerate(grid.residual_model.columns):
                perturbed = grid.fields[variable][None] + draws[:, i, None, None] * scale[None]
                self.sampled[variable] = perturbed % 360 if variable == "wind_direction" else np.maximum(0, perturbed)

    def surface(self, heading):
        heading = round(heading % 360, 8)
        if heading not in self.cache:
            point = risk_contributions(self.grid.fields, heading, self.profile, self.weights)
            sampled = risk_contributions(self.sampled, heading, self.profile, self.weights)
            risks = sum(sampled.values())
            self.cache[heading] = dict(point=sum(point.values()), mean=risks.mean(axis=0), std=risks.std(axis=0),
                                       physical_exceedance=physical_exceedance(self.grid.fields, heading, self.profile),
                                       probability=(risks > self.critical).mean(axis=0),
                                       low=np.quantile(risks, .05, axis=0), high=np.quantile(risks, .95, axis=0),
                                       contributions={k: v.mean(axis=0) for k, v in sampled.items()},
                                       point_contributions=point, samples=risks)
        return self.cache[heading]

    def node(self, node, heading):
        surface = self.surface(heading)
        return {k: float(self.grid.sample(surface[k], node)) for k in ("point", "mean", "std", "probability", "low", "high")}

    def route_statistics(self, nodes):
        from src.utils.geo import bearing
        if len(nodes) < 2:
            risks = self.grid.sample(self.surface(0)["samples"], nodes[0])
            std_exposure = self.node(nodes[0], 0)["std"]
            probability_exposure = self.node(nodes[0], 0)["probability"]
        else:
            total, accumulator, std_exposure, probability_exposure = 0., 0., 0., 0.
            for a, b in zip(nodes, nodes[1:]):
                distance = math.dist(a, b)
                surface = self.surface(bearing(a, b))
                accumulator = accumulator + distance * (self.grid.sample(surface["samples"], a) + self.grid.sample(surface["samples"], b)) / 2
                std_exposure += distance * (self.grid.sample(surface["std"], a) + self.grid.sample(surface["std"], b)) / 2
                probability_exposure += distance * (self.grid.sample(surface["probability"], a) + self.grid.sample(surface["probability"], b)) / 2
                total += distance
            risks = accumulator / total
            std_exposure /= total
            probability_exposure /= total
        return dict(expected_risk=float(np.mean(risks)), risk_std=float(np.std(risks)),
                    risk_interval=[float(x) for x in np.quantile(risks, [.05, .95])],
                    high_risk_probability=float(np.mean(risks > self.critical)),
                    uncertainty_exposure=float(std_exposure), probability_exposure=float(probability_exposure))
