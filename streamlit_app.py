"""Stable public entrypoint: deep links always initialize navigation and package paths."""
from pathlib import Path
import runpy
import sys

ROOT=Path(__file__).resolve().parent
if str(ROOT) in sys.path:sys.path.remove(str(ROOT))
sys.path.insert(0,str(ROOT))
runpy.run_path(str(ROOT/'app/app.py'),run_name='__main__')
