import joblib
import numpy as np
from sklearn.impute import SimpleImputer
from sklearn.pipeline import make_pipeline
from src.data.preprocess import temporal_features, validate_weather

TARGETS = ["wind_speed", "gust", "rain"]


class WeatherCorrector:
    """Residual learner. Untrained/raw mode always returns unchanged weather."""

    def __init__(self, kind="raw"):
        if kind not in ("raw", "random_forest", "xgboost", "lightgbm", "temporal_lightgbm"):
            raise ValueError("未知校正模型")
        self.kind = kind
        self.models = {}
        self.columns = []
        self.metadata = {}

    def _features(self, frame):
        data, features = temporal_features(frame)
        if self.kind != "temporal_lightgbm":
            features = features[[c for c in features if "_lag_" not in c and "_trend" not in c]]
        return data, features

    def fit(self, frame):
        if self.kind == "raw":
            return self
        data, features = self._features(frame)
        if len(data) < 12:
            raise ValueError("训练至少需要 12 条已配对的记录")
        self.columns = list(features.columns)
        for target in TARGETS:
            reference = f"{target}_reference"
            if reference not in data or not np.isfinite(data[reference]).all():
                raise ValueError(f"缺少有效参考列 {reference}")
            if self.kind == "random_forest":
                from sklearn.ensemble import RandomForestRegressor
                model = RandomForestRegressor(n_estimators=80, max_depth=8, random_state=42, n_jobs=2)
            elif self.kind == "xgboost":
                from xgboost import XGBRegressor
                model = XGBRegressor(n_estimators=80, max_depth=5, random_state=42, n_jobs=2)
            else:
                from lightgbm import LGBMRegressor
                model = LGBMRegressor(n_estimators=80, max_depth=5, num_leaves=15, verbosity=-1, random_state=42, n_jobs=2)
            self.models[target] = make_pipeline(SimpleImputer(strategy="constant", fill_value=0), model)
            self.models[target].fit(features, data[reference] - data[target])
        return self

    def predict(self, frame):
        if self.kind == "raw":
            result = validate_weather(frame)
        else:
            if not self.models:
                raise ValueError("校正模型尚未训练")
            result, features = self._features(frame)
            for target, model in self.models.items():
                result[target] = np.maximum(0, result[target] + model.predict(features[self.columns]))
        result["correction"] = self.kind
        return result

    def save(self, path):
        joblib.dump(self, path)

    @staticmethod
    def load(path):
        # Only load model files produced locally or from a trusted source.
        return joblib.load(path)
