"""Empirical, joint residual bootstrap; fit on validation only, never test data."""
from dataclasses import dataclass, field
import json
from pathlib import Path
import numpy as np
import pandas as pd


@dataclass
class ResidualDistribution:
    columns: list
    residuals: np.ndarray
    metadata: dict = field(default_factory=dict)

    def __post_init__(self):
        self.residuals = np.asarray(self.residuals, dtype=float)
        if self.residuals.ndim != 2 or self.residuals.shape[1] != len(self.columns) or len(self.residuals) < 2:
            raise ValueError("残差分布至少需要两行，且列数必须匹配")
        if not np.isfinite(self.residuals).all() or len(set(self.columns)) != len(self.columns):
            raise ValueError("残差必须有限且字段唯一")
        allowed = {"wind_speed", "gust", "rain", "visibility", "wind_direction"}
        if not set(self.columns) <= allowed:
            raise ValueError("存在不支持的残差变量")

    @classmethod
    def fit(cls, corrected_validation, source="validation", correction="raw"):
        columns = [c for c in ["wind_speed", "gust", "rain", "visibility", "wind_direction"]
                   if f"{c}_reference" in corrected_validation]
        if not columns:
            raise ValueError("验证集缺少独立参考列")
        residuals = np.column_stack([corrected_validation[f"{c}_reference"] - corrected_validation[c] for c in columns])
        if "wind_direction" in columns:
            i = columns.index("wind_direction")
            residuals[:, i] = (residuals[:, i] + 180) % 360 - 180
        times = pd.to_datetime(corrected_validation.time, utc=True)
        return cls(columns, residuals, dict(source=source, correction=correction, fit_partition="validation",
                   calibration_start=str(times.min()), calibration_end=str(times.max()), rows=len(times),
                   forecast_sources=sorted(corrected_validation.source.unique().tolist()) if "source" in corrected_validation else [],
                   reference_sources=sorted(corrected_validation.source_reference.unique().tolist()) if "source_reference" in corrected_validation else []))

    def sample(self, count=64, seed=42):
        if count < 2:
            raise ValueError("Monte Carlo 至少需要 2 个样本")
        # Sample whole rows to preserve observed cross-variable error dependence.
        return self.residuals[np.random.default_rng(seed).integers(0, len(self.residuals), size=count)]

    def assert_available(self, decision_time, correction=None):
        end = self.metadata.get("calibration_end")
        if not end or pd.Timestamp(end) >= pd.Timestamp(decision_time):
            raise ValueError("残差校准必须严格早于决策时间")
        if correction is not None and self.metadata.get("correction") != correction:
            raise ValueError("残差分布与气象校正模型不匹配")

    def save(self, path):
        Path(path).write_text(json.dumps(dict(columns=self.columns, residuals=self.residuals.tolist(), metadata=self.metadata),
                                        ensure_ascii=False, indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path):
        return cls(**json.loads(Path(path).read_text(encoding="utf-8")))


def demo_residuals(seed=42):
    """Explicit synthetic calibration bank, not a fitted real-world error model."""
    rng = np.random.default_rng(seed)
    wind = rng.normal(0, 1.7, 256)
    residuals = np.column_stack([wind, wind * 1.2 + rng.normal(0, 1, 256),
                                 rng.normal(0, .65, 256), rng.normal(0, 1400, 256)])
    return ResidualDistribution(["wind_speed", "gust", "rain", "visibility"], residuals,
                                dict(source="synthetic-calibration", correction="raw", fit_partition="synthetic",
                                     calibration_end="2026-01-01T00:00:00Z"))
