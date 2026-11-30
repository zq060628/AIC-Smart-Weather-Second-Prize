import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Streamlit puts app/ first, even when ROOT already exists later in sys.path.
# Always promote ROOT so "app" resolves to app/__init__.py, not this file.
if str(ROOT) in sys.path:
    sys.path.remove(str(ROOT))
sys.path.insert(0, str(ROOT))

import streamlit as st
from app.ui.components import inject_styles, render_brand
from app.ui.branding import ICON_PATH

st.set_page_config(page_title="智航云盾 · AeroWeather", page_icon=ICON_PATH, layout="wide")
inject_styles()
render_brand()
if st.query_params.get("mode") not in {"DEMO_SYNTHETIC", "REAL_HISTORICAL", "LOCALIZED_EXPERIMENTAL", "LIVE_FORECAST"}:
    st.query_params["mode"] = "REAL_HISTORICAL"
initial_mode = st.query_params.get("mode", "REAL_HISTORICAL")
if "page_data_mode" not in st.session_state:
    st.session_state["page_data_mode"] = initial_mode
if "data_mode" not in st.session_state:
    st.session_state["data_mode"] = initial_mode
pages = [
    st.Page(ROOT / "app/pages/01_task_planning.py", title="01 任务规划", icon="🧭"),
    st.Page(ROOT / "app/pages/02_risk_map.py", title="02 气象任务工作台", icon="🌦️"),
    st.Page(ROOT / "app/pages/03_route_compare.py", title="03 航线对比", icon="🛤️"),
    st.Page(ROOT / "app/pages/04_flight_window.py", title="04 飞行窗口", icon="🕒"),
    st.Page(ROOT / "app/pages/05_explainability.py", title="05 风险解释", icon="📊"),
    st.Page(ROOT / "app/pages/06_benchmark.py", title="06 验证与回测", icon="🧪"),
    st.Page(ROOT / "app/pages/07_mission_optimizer.py", title="07 任务方案优化", icon="🎯"),
    st.Page(ROOT / "app/pages/08_external_validation.py", title="08 独立时段验证", icon="📈"),
    st.Page(ROOT / "app/pages/09_precipitation_validation.py", title="09 零降水任务验证", icon="🌧️"),
]
st.navigation(pages).run()
