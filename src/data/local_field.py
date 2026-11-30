import json
from pathlib import Path

import numpy as np
import pandas as pd

from src.planner.grid import WeatherGrid


class PhysicsInspiredLocalizer:
    """Bounded, deterministic spatial adjustment; not a CFD or learned downscaler."""

    def __init__(self, features, config):
        self.features = features.sort_values(["row", "col"]).reset_index(drop=True)
        self.config = config
        shape = (int(features.row.max()) + 1, int(features.col.max()) + 1)
        self.shape = shape
        self.arrays = {name: self.features[name].to_numpy().reshape(shape) for name in [
            "elevation_m", "slope_north", "slope_east", "slope_magnitude", "building_density",
            "mean_building_height_m", "building_height_known_fraction", "roughness_length_m"]}

    @classmethod
    def from_files(cls, feature_path, config_path):
        import yaml
        with Path(config_path).open(encoding="utf-8") as handle:
            config = yaml.safe_load(handle)
        return cls(pd.read_parquet(feature_path), config)

    def factors(self, grid, height_m):
        if grid.shape != self.shape:
            raise ValueError("Static feature grid and weather grid shapes differ")
        cfg = self.config["localization"]
        direction = grid.fields["wind_direction"]
        flow = np.deg2rad((direction + 180) % 360)
        along_slope = self.arrays["slope_east"] * np.sin(flow) + self.arrays["slope_north"] * np.cos(flow)
        terrain = 1 + cfg["terrain_alpha"] * np.tanh(along_slope / cfg["terrain_slope_scale"])
        terrain = np.clip(terrain, *cfg["terrain_factor_bounds"])
        z0 = np.maximum(self.arrays["roughness_length_m"], 1e-4)
        reference_z0 = cfg["reference_roughness_m"]
        roughness = np.log(height_m / z0) / np.log(height_m / reference_z0)
        roughness = np.clip(roughness, *cfg["roughness_factor_bounds"])
        density = np.clip(self.arrays["building_density"] / .20, 0, 1)
        height_ratio = np.clip(self.arrays["mean_building_height_m"] / max(height_m, 1), 0, 1)
        shelter = 1 - cfg["urban_shelter_strength"] * density * height_ratio
        combined = np.clip(terrain * roughness * shelter, *cfg["combined_factor_bounds"])
        return {"terrain": terrain, "roughness": roughness, "shelter": shelter,
                "combined": combined, "density_normalized": density,
                "height_ratio": height_ratio}

    def apply(self, grid, height_m, role):
        if role not in {"forecast", "reference"}:
            raise ValueError("role must be forecast or reference")
        f = self.factors(grid, height_m)
        cfg = self.config["localization"]
        fields = {name: values.copy() for name, values in grid.fields.items()}
        fields["wind_speed"] = np.maximum(0, fields["wind_speed"] * f["combined"])
        turbulence = cfg["gust_turbulence_strength"] * grid.fields["wind_speed"] * np.sqrt(f["density_normalized"]) * f["height_ratio"]
        fields["gust"] = np.maximum(fields["wind_speed"], fields["gust"] * f["combined"] + turbulence)
        uncertainty = (1 + cfg["uncertainty_slope_strength"] * np.clip(self.arrays["slope_magnitude"] / .08, 0, 1)
                       + cfg["uncertainty_building_strength"] * f["density_normalized"]
                       + cfg["uncertainty_height_imputation_strength"] * f["density_normalized"]
                       * (1 - self.arrays["building_height_known_fraction"]))
        enhanced = WeatherGrid(fields, grid.cell_size_m, grid.latitude, grid.longitude, blocked=set(grid.blocked),
                               source=f"{grid.source}+physics-inspired-localization-v04",
                               residual_model=grid.residual_model if role == "forecast" else None,
                               uncertainty_scale=uncertainty if role == "forecast" else None)
        enhanced.localization_metadata = {"version": self.config["version"], "role": role,
                                          "shared_static_model": True,
                                          "independent_local_truth": False,
                                          "factor_status": cfg["factor_status"]}
        enhanced.localization_factors = f
        return enhanced
