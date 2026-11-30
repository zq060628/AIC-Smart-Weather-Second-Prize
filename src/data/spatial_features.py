import hashlib
import io
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from PIL import Image


def grid_coordinates(region):
    bbox, grid = region["geographic_bbox"], region["route_grid"]
    rows = []
    for r in range(grid["rows"]):
        lat = bbox["south"] + r * grid["cell_size_m"] / 111320
        for c in range(grid["cols"]):
            lon = bbox["west"] + c * grid["cell_size_m"] / (111320 * math.cos(math.radians(bbox["south"])))
            rows.append((r, c, lat, lon))
    return pd.DataFrame(rows, columns=["row", "col", "latitude", "longitude"])


class TerrariumDEMProvider:
    url = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"

    def __init__(self, cache_dir, zoom=13):
        self.cache_dir, self.zoom = Path(cache_dir), int(zoom)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.tiles = {}

    def _pixel(self, latitude, longitude):
        n = 2 ** self.zoom
        xt = (longitude + 180) / 360 * n
        lat_rad = math.radians(latitude)
        yt = (1 - math.asinh(math.tan(lat_rad)) / math.pi) / 2 * n
        return int(xt), int(yt), int((xt % 1) * 256), int((yt % 1) * 256)

    def _tile(self, x, y):
        key = (x, y)
        if key in self.tiles:
            return self.tiles[key]
        path = self.cache_dir / f"z{self.zoom}_x{x}_y{y}.png"
        if not path.exists():
            response = requests.get(self.url.format(z=self.zoom, x=x, y=y), timeout=60)
            response.raise_for_status()
            path.write_bytes(response.content)
        rgb = np.asarray(Image.open(io.BytesIO(path.read_bytes())).convert("RGB"), dtype=float)
        self.tiles[key] = rgb[:, :, 0] * 256 + rgb[:, :, 1] + rgb[:, :, 2] / 256 - 32768
        return self.tiles[key]

    def sample(self, latitude, longitude):
        x, y, px, py = self._pixel(latitude, longitude)
        return float(self._tile(x, y)[py, px])


class OSMSpatialProvider:
    def __init__(self, endpoints, cache_dir, natural_query_tiles=(1, 2)):
        self.endpoints = [endpoints] if isinstance(endpoints, str) else list(endpoints)
        self.cache_dir = Path(cache_dir)
        self.natural_query_tiles = tuple(natural_query_tiles)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.attempts = []

    def _fetch_query(self, query, path):
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        errors = []
        for endpoint in self.endpoints:
            try:
                response = requests.get(endpoint, params={"data": query}, timeout=180,
                                        headers={"User-Agent": "AeroWeather-research-prototype/0.4"})
                self.attempts.append({"endpoint": endpoint, "status": response.status_code})
                response.raise_for_status()
                payload = response.json()
                path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                return payload
            except (requests.RequestException, ValueError) as exc:
                errors.append(f"{endpoint}: {type(exc).__name__}: {exc}")
                self.attempts.append({"endpoint": endpoint, "error": type(exc).__name__})
        raise RuntimeError("All configured Overpass endpoints failed: " + " | ".join(errors))

    def fetch(self, bbox):
        whole = f"{bbox['south']},{bbox['west']},{bbox['north']},{bbox['east']}"
        queries = [
            f'[out:json][timeout:180];way["building"]({whole});out tags center;',
            f'[out:json][timeout:180];way["landuse"]({whole});out tags geom;',
            f'[out:json][timeout:180];way["leisure"="park"]({whole});out tags geom;',
        ]
        rows, cols = self.natural_query_tiles
        lat_edges = np.linspace(bbox["south"], bbox["north"], rows + 1)
        lon_edges = np.linspace(bbox["west"], bbox["east"], cols + 1)
        for row in range(rows):
            for col in range(cols):
                box = f"{lat_edges[row]},{lon_edges[col]},{lat_edges[row + 1]},{lon_edges[col + 1]}"
                queries.append(f'[out:json][timeout:180];way["natural"]({box});out tags geom;')
        merged = {}
        cache_paths = []
        for query in queries:
            digest = hashlib.sha256(query.encode()).hexdigest()[:20]
            path = self.cache_dir / f"overpass_{digest}.json"
            payload = self._fetch_query(query, path)
            cache_paths.append(str(path))
            for element in payload.get("elements", []):
                key = (element.get("type"), element.get("id"))
                previous = merged.get(key)
                if previous and previous.get("geometry") and not element.get("geometry"):
                    continue
                merged[key] = element
        return {"elements": list(merged.values())}, cache_paths


def _xy(latitude, longitude, lat0, lon0):
    return ((longitude - lon0) * 111320 * math.cos(math.radians(lat0)), (latitude - lat0) * 111320)


def _polygon_xy(element, lat0, lon0):
    geometry = element.get("geometry") or []
    return np.array([_xy(p["lat"], p["lon"], lat0, lon0) for p in geometry], dtype=float)


def _area_centroid(polygon):
    if len(polygon) < 3:
        return 0.0, (np.nan, np.nan)
    x, y = polygon[:, 0], polygon[:, 1]
    cross = x * np.roll(y, -1) - np.roll(x, -1) * y
    area = abs(cross.sum()) / 2
    return float(area), (float(x.mean()), float(y.mean()))


def _contains(polygon, x, y):
    inside, j = False, len(polygon) - 1
    for i in range(len(polygon)):
        xi, yi, xj, yj = *polygon[i], *polygon[j]
        if ((yi > y) != (yj > y)) and x < (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def _height(tags, default_height, floor_height):
    for key, scale, source in [("height", 1, "osm_height"), ("building:levels", floor_height, "osm_levels")]:
        try:
            value = float(str(tags.get(key, "")).lower().replace("m", "").strip()) * scale
            if 1 <= value <= 500:
                return value, source
        except ValueError:
            pass
    return default_height, "assumed_default"


def _landcover(tags):
    natural, landuse = tags.get("natural"), tags.get("landuse")
    if natural in {"water", "wetland", "bay"} or landuse in {"reservoir", "basin"}:
        return "water"
    if natural in {"wood", "scrub"} or landuse == "forest":
        return "forest"
    if landuse in {"farmland", "orchard", "vineyard", "farmyard"}:
        return "farmland"
    if natural in {"grassland", "heath"} or landuse in {"grass", "meadow", "recreation_ground"} or tags.get("leisure") == "park":
        return "grass"
    if landuse in {"industrial", "commercial"}:
        return "industrial"
    if landuse in {"residential", "retail"}:
        return "urban"
    return None


def build_static_features(validation_config, local_config):
    points = grid_coordinates(validation_config["region"])
    static = local_config["static_features"]
    dem = TerrariumDEMProvider(static["dem"]["cache_dir"], static["dem"]["zoom"])
    points["elevation_m"] = [dem.sample(row.latitude, row.longitude) for row in points.itertuples()]
    elevation = points.elevation_m.to_numpy().reshape(validation_config["region"]["route_grid"]["rows"], -1)
    cell = validation_config["region"]["route_grid"]["cell_size_m"]
    north, east = np.gradient(elevation, cell, cell)
    points["slope_north"] = north.ravel()
    points["slope_east"] = east.ravel()
    points["slope_magnitude"] = np.hypot(north, east).ravel()

    osm_provider = OSMSpatialProvider(static["osm"].get("endpoints", static["osm"].get("endpoint")),
                                      static["osm"]["cache_dir"],
                                      static["osm"].get("natural_query_tiles", (1, 2)))
    payload, osm_paths = osm_provider.fetch(validation_config["region"]["geographic_bbox"])
    lat0, lon0 = validation_config["region"]["center"]["latitude"], validation_config["region"]["center"]["longitude"]
    buildings, landcover = [], []
    default_height = static["osm"]["default_building_height_m"]
    floor_height = static["osm"]["assumed_floor_height_m"]
    default_footprint = static["osm"]["default_building_footprint_m2"]
    for element in payload.get("elements", []):
        polygon = _polygon_xy(element, lat0, lon0)
        tags = element.get("tags", {})
        if "building" in tags:
            if len(polygon) >= 3:
                area, centroid = _area_centroid(polygon)
                footprint_source = "osm_geometry"
            elif element.get("center"):
                center = element["center"]
                area = default_footprint
                centroid = _xy(center["lat"], center["lon"], lat0, lon0)
                footprint_source = "assumed_default"
            else:
                area, centroid, footprint_source = 0.0, (np.nan, np.nan), "unavailable"
            height, source = _height(tags, default_height, floor_height)
            if area > 0:
                buildings.append((area, centroid[0], centroid[1], height, source, footprint_source))
        category = _landcover(tags)
        if category and len(polygon) >= 3:
            area, _ = _area_centroid(polygon)
            bounds = (float(polygon[:, 0].min()), float(polygon[:, 1].min()),
                      float(polygon[:, 0].max()), float(polygon[:, 1].max()))
            landcover.append((category, area, polygon, bounds))
    radius = static["osm"]["building_density_radius_m"]
    roughness = local_config["roughness_length_m"]
    rows = []
    priority = {"water": 6, "forest": 5, "industrial": 4, "urban": 3, "farmland": 2, "grass": 1}
    for point in points.itertuples():
        x, y = _xy(point.latitude, point.longitude, lat0, lon0)
        nearby = [b for b in buildings if (b[1] - x) ** 2 + (b[2] - y) ** 2 <= radius ** 2]
        area = sum(b[0] for b in nearby)
        density = min(area / (math.pi * radius ** 2), .8)
        mean_height = sum(b[0] * b[3] for b in nearby) / area if area else 0.0
        known_area = sum(b[0] for b in nearby if b[4] != "assumed_default")
        known_fraction = known_area / area if area else 0.0
        covers = [(cat, poly_area) for cat, poly_area, poly, bounds in landcover
                  if bounds[0] <= x <= bounds[2] and bounds[1] <= y <= bounds[3] and _contains(poly, x, y)]
        category = max(covers, key=lambda item: (priority[item[0]], item[1]))[0] if covers else (
            "urban" if density >= .02 else "open")
        rows.append({"row": point.row, "col": point.col, "building_density": density,
                     "mean_building_height_m": mean_height, "building_height_known_fraction": known_fraction,
                     "building_count_radius": len(nearby), "landcover_class": category,
                     "roughness_length_m": roughness[category]})
    result = points.merge(pd.DataFrame(rows), on=["row", "col"], validate="one_to_one")
    metadata = {"dem_source": "AWS Terrain Tiles / Terrarium", "osm_source": "OpenStreetMap Overpass",
                "osm_raw_files": osm_paths, "osm_download_attempts": osm_provider.attempts,
                "osm_primary_endpoint": osm_provider.endpoints[0], "osm_cache_reused": not osm_provider.attempts,
                "osm_elements": len(payload.get("elements", [])),
                "building_count": len(buildings), "landcover_polygon_count": len(landcover),
                "building_height_known_area_fraction": float(
                    sum(b[0] for b in buildings if b[4] != "assumed_default") / sum(b[0] for b in buildings)) if buildings else 0,
                "building_footprint_geometry_fraction": float(
                    sum(b[0] for b in buildings if b[5] == "osm_geometry") / sum(b[0] for b in buildings)) if buildings else 0,
                "building_footprint_proxy": f"{default_footprint} m2 per centre when geometry unavailable",
                "assumed_default_height_m": default_height, "grid_rows": len(result)}
    return result, metadata
