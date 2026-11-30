"""Start this project's local 3D services with explicit proxy configuration."""
from pathlib import Path
import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
BUILD = "workbench-architecture-v2"


def metadata(url):
    try:
        with urllib.request.urlopen(url + "/api/metadata", timeout=2) as response:
            return json.load(response)
    except (OSError, ValueError):
        return None


def occupied(port):
    with socket.socket() as sock:
        return sock.connect_ex(("127.0.0.1", port)) == 0


def ensure(command, cwd, port, url, logfile, env=None):
    current = metadata(url)
    if occupied(port):
        if current and current.get("build_id") == BUILD:
            return "reused"
        raise RuntimeError(f"Port {port} belongs to another service. Choose --api-port / --web-port; no existing service was stopped.")
    with logfile.open("ab") as log:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    deadline = time.monotonic() + 35
    while time.monotonic() < deadline:
        found = metadata(url)
        if found and found.get("build_id") == BUILD:
            return process.pid
        if process.poll() is not None:
            raise RuntimeError(f"Service exited; see {logfile}")
        time.sleep(.25)
    raise RuntimeError(f"Service startup timed out; see {logfile}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-port", type=int, default=8001)
    parser.add_argument("--web-port", type=int, default=5174)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    if args.api_port == args.web_port or not all(1024 <= p <= 65535 for p in [args.api_port, args.web_port]):
        parser.error("Use different ports in 1024..65535")
    node = shutil.which("node")
    vite = ROOT / "web3d/node_modules/vite/bin/vite.js"
    if not node or not vite.exists():
        raise RuntimeError("Install Node.js, then run npm ci inside web3d first.")
    logs = Path(tempfile.gettempdir()) / "AeroWeatherRuntime"
    logs.mkdir(parents=True, exist_ok=True)
    api_url, web_url = f"http://127.0.0.1:{args.api_port}", f"http://127.0.0.1:{args.web_port}"
    api_pid = ensure([sys.executable, "-m", "uvicorn", "api.main:app", "--host", "127.0.0.1", "--port", str(args.api_port)],
                     ROOT, args.api_port, api_url, logs / "api.log")
    environment = dict(os.environ, AEROWEATHER_API_TARGET=api_url)
    web_pid = ensure([node, str(vite), "--config", "vite.config.ts", "--host", "127.0.0.1", "--port", str(args.web_port), "--strictPort"],
                     ROOT / "web3d", args.web_port, web_url, logs / "web.log", environment)
    print(json.dumps({"url": web_url, "api": api_url, "api_process": api_pid, "web_process": web_pid}, ensure_ascii=False))
    if not args.no_browser:
        webbrowser.open(web_url)


if __name__ == "__main__":
    main()
