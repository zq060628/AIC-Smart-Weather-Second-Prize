import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import requests


def cached_json(url, params, cache_dir, prefix, timeout=120):
    """Cache the unmodified response body and a request sidecar."""
    cache_dir = Path(cache_dir)
    cache_dir.mkdir(parents=True, exist_ok=True)
    canonical = json.dumps({"url": url, "params": params}, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:20]
    body_path = cache_dir / f"{prefix}_{digest}.json"
    request_path = cache_dir / f"{prefix}_{digest}.request.json"
    if body_path.exists():
        return json.loads(body_path.read_text(encoding="utf-8")), body_path, True
    response = requests.get(url, params=params, timeout=timeout)
    response.raise_for_status()
    payload = response.json()
    if isinstance(payload, dict) and payload.get("error"):
        raise ValueError(payload.get("reason", "weather provider error"))
    body_path.write_text(response.text, encoding="utf-8")
    request_path.write_text(json.dumps({
        "requested_at": datetime.now(timezone.utc).isoformat(),
        "url": url,
        "params": params,
        "response_url": response.url,
        "sha256": hashlib.sha256(response.content).hexdigest(),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload, body_path, False
