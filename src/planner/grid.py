from dataclasses import dataclass, field
import numpy as np
from src.risk.risk_fusion import assess
from src.utils.geo import grid_to_latlon


@dataclass
class WeatherGrid:
    fields: dict
    cell_size_m: float
    latitude: float
    longitude: float
    blocked: set = field(default_factory=set)
    source: str = "synthetic-demo"
    residual_model: object = None
    uncertainty_scale: object = None

    def __post_init__(self):
        arrays = list(self.fields.values())
        if not arrays or arrays[0].ndim != 2 or any(a.shape != arrays[0].shape for a in arrays):
            raise ValueError("天气网格必须为同尺寸二维数组")
        if self.cell_size_m <= 0 or any(not np.isfinite(a).all() for a in arrays):
            raise ValueError("网格距离需为正，天气数据必须有限")
        if self.uncertainty_scale is not None and (self.uncertainty_scale.shape != arrays[0].shape or not np.isfinite(self.uncertainty_scale).all() or np.any(self.uncertainty_scale < 0)):
            raise ValueError("不确定性尺度需与网格同形、有限且非负")

    @property
    def shape(self):
        return next(iter(self.fields.values())).shape

    def contains(self, node):
        return 0 <= node[0] < self.shape[0] and 0 <= node[1] < self.shape[1]

    def weather(self, node):
        return {key: float(self.sample(value, node)) for key, value in self.fields.items()}

    def sample(self, array, node):
        """Bilinear sampling for continuous direct-route points (last two axes)."""
        r, c = node
        if isinstance(r, (int, np.integer)) and isinstance(c, (int, np.integer)):
            return array[..., r, c]
        r0, c0 = int(np.floor(r)), int(np.floor(c))
        r1, c1 = min(r0 + 1, self.shape[0] - 1), min(c0 + 1, self.shape[1] - 1)
        fr, fc = r - r0, c - c0
        return ((1-fr) * (1-fc) * array[..., r0, c0] + fr * (1-fc) * array[..., r1, c0]
                + (1-fr) * fc * array[..., r0, c1] + fr * fc * array[..., r1, c1])

    def latlon(self, node):
        return grid_to_latlon(*node, self.latitude, self.longitude, self.cell_size_m)

    def risk_array(self, heading, profile, weights):
        return np.array([[assess(self.weather((r, c)), heading, profile, weights)["score"]
                          for c in range(self.shape[1])] for r in range(self.shape[0])])

    def geojson(self, heading, profile, weights):
        risks = self.risk_array(heading, profile, weights)
        features = []
        for r, c in np.ndindex(self.shape):
            ring = [list(reversed(self.latlon((r + dr, c + dc))))
                    for dr, dc in [(-.5, -.5), (-.5, .5), (.5, .5), (.5, -.5), (-.5, -.5)]]
            features.append({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
                             "properties": {"row": r, "col": c, "risk": float(risks[r, c]),
                                            "blocked": (r, c) in self.blocked, "source": self.source,
                                            "heading_deg": heading}})
        return {"type": "FeatureCollection", "features": features}
