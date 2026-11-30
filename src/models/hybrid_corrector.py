import joblib
import numpy as np

from src.data.preprocess import validate_weather


def select_models_by_target(metrics):
    """Selection boundary: Test rows never participate; ties favor the raw baseline."""
    validation = metrics.loc[metrics.partition.eq("validation")].copy()
    winners = {}
    for target in ("wind_speed", "gust", "rain"):
        rows = validation.loc[validation.variable.eq(target)].copy()
        if rows.empty or not np.isfinite(rows.mae).all() or (rows.mae < 0).any():
            raise ValueError(f"Invalid validation metrics for {target}")
        if rows.model.duplicated().any() or "raw" not in set(rows.model):
            raise ValueError(f"Unique model rows and raw baseline required for {target}")
        rows["tie_priority"] = rows.model.ne("raw").astype(int)
        winners[target] = rows.sort_values(["mae", "tie_priority", "model"]).iloc[0].model
    return winners


class ValidationGatedHybridCorrector:
    """Use the Validation winner separately for each target variable."""

    def __init__(self, models_by_target, components, metadata=None):
        self.models_by_target = dict(models_by_target)
        self.components = dict(components)
        self.metadata = dict(metadata or {})
        self.kind = "validation_gated_hybrid"
        missing = set(self.models_by_target.values()) - set(self.components)
        if missing:
            raise ValueError(f"Missing component models: {sorted(missing)}")

    def predict(self, frame):
        result = validate_weather(frame)
        predictions = {}
        for model_name in set(self.models_by_target.values()):
            predictions[model_name] = self.components[model_name].predict(frame)
        for target, model_name in self.models_by_target.items():
            result[target] = predictions[model_name][target].to_numpy()
        result["correction"] = self.kind
        result["wind_speed_correction_model"] = self.models_by_target["wind_speed"]
        result["gust_correction_model"] = self.models_by_target["gust"]
        result["rain_correction_model"] = self.models_by_target["rain"]
        return result

    def save(self, path):
        joblib.dump(self, path)

    @staticmethod
    def load(path):
        return joblib.load(path)
