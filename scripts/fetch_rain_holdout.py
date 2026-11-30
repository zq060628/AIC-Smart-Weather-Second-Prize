"""Predeclared April 2026 holdout; no selection by weather outcome."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
import scripts.fetch_external_validation as acquisition
acquisition.OUT=ROOT/'outputs/rain'
acquisition.PERIODS=[('spring','2026-04-01','2026-04-30')]
if __name__=='__main__':acquisition.run()
