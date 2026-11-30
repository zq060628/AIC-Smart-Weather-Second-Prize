from io import StringIO
from pathlib import Path
import hashlib
import json
from datetime import datetime, timezone

import pandas as pd
import requests


class IEMMetarVisibilityProvider:
    endpoint = "https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py"
    source = "iem-zshc-metar"

    def fetch(self, station, start_date, end_date, cache_dir, timeout=120):
        start, end = pd.Timestamp(start_date), pd.Timestamp(end_date)
        params = {
            "station": station, "data": "all",
            "year1": start.year, "month1": start.month, "day1": start.day,
            "year2": end.year, "month2": end.month, "day2": end.day,
            "tz": "Etc/UTC", "format": "onlycomma", "latlon": "yes", "elev": "yes",
            "missing": "null", "trace": "0.0001", "direct": "no", "report_type": "1,2",
        }
        canonical = json.dumps(params, sort_keys=True)
        digest = hashlib.sha256(canonical.encode()).hexdigest()[:20]
        cache_dir = Path(cache_dir) / "iem_metar"
        cache_dir.mkdir(parents=True, exist_ok=True)
        path = cache_dir / f"{station}_{start.date()}_{end.date()}_{digest}.csv"
        if not path.exists():
            response = requests.get(self.endpoint, params=params, timeout=timeout)
            response.raise_for_status()
            path.write_bytes(response.content)
            path.with_suffix(".request.json").write_text(json.dumps({
                "requested_at": datetime.now(timezone.utc).isoformat(), "url": response.url,
                "sha256": hashlib.sha256(response.content).hexdigest(),
            }, indent=2), encoding="utf-8")
        frame = pd.read_csv(StringIO(path.read_text(encoding="utf-8")), na_values="null")
        frame["time"] = pd.to_datetime(frame["valid"], utc=True)
        # Use exact hourly reports only; no nearest-timestamp merge.
        frame = frame[(frame.time.dt.minute == 0) & frame.vsby.notna()].copy()
        frame["visibility"] = frame.vsby.astype(float) * 1609.344
        frame["visibility"] = frame.visibility.clip(lower=0)
        frame["source"] = self.source
        return frame[["time", "visibility", "source", "station", "lat", "lon", "metar"]].drop_duplicates("time")
