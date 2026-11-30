"""Shared original project identity for both interfaces."""
from pathlib import Path
from base64 import b64encode
from functools import lru_cache

ICON_PATH = Path(__file__).resolve().parents[2] / "web3d/public/brand/project-icon.svg"


@lru_cache(maxsize=1)
def brand_icon_html():
    encoded = b64encode(ICON_PATH.read_bytes()).decode("ascii")
    return f'<img class="aw-project-icon" src="data:image/svg+xml;base64,{encoded}" alt="智航云盾原版图标" width="38" height="38">'
