from html import escape
from pathlib import Path

import streamlit as st
import pandas as pd

from app.ui.theme import MODE_STYLE, ROUTE_COLORS
from app.ui.branding import brand_icon_html


def inject_styles():
    css = (Path(__file__).parent / "styles.css").read_text(encoding="utf-8")
    st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def mode_badge(mode):
    label, css_class = MODE_STYLE.get(mode, (mode.replace("_", " "), "experimental"))
    return f'<span class="aw-badge aw-badge-{css_class}">{escape(label)}</span>'


def status_badge(label, level="ready"):
    css = level.lower().replace(" ", "-")
    return f'<span class="aw-badge aw-badge-{css}">{escape(str(label))}</span>'


def render_brand():
    st.sidebar.markdown(
        '<div class="aw-brand">' + brand_icon_html() + '<div class="aw-brand-cn">智航云盾</div>'
        '<div class="aw-brand-en">AEROWEATHER</div>'
        '<div class="aw-brand-sub">LOW-ALTITUDE WEATHER INTELLIGENCE</div></div>',
        unsafe_allow_html=True,
    )


def render_sidebar(mode, presentation=False):
    st.sidebar.markdown("---")
    st.sidebar.markdown("<div class='aw-card-label'>气象资料</div>", unsafe_allow_html=True)
    st.sidebar.markdown(mode_badge(mode), unsafe_allow_html=True)
    if presentation:
        st.sidebar.caption("演示视图 · 放大地图与指标")


def render_header(mode, model, dataset, page_name, description):
    header = f"""
    <div class="aw-header" data-testid="aeroweather-header">
      <div>
        <div class="aw-header-title">{brand_icon_html()} 智航云盾 <span>AeroWeather</span></div>
        <div class="aw-header-sub">低空气象与航线规划</div>
      </div>
      <div class="aw-header-meta">
        {mode_badge(mode)}
      </div>
    </div>
    <div class="aw-page-heading">
      <div class="aw-page-kicker">任务分析</div>
      <div class="aw-page-title">{escape(page_name)}</div>
      <div class="aw-page-description">{escape(description)}</div>
    </div>
    """
    st.markdown(header, unsafe_allow_html=True)


def section_header(title, kicker="SYSTEM VIEW", note=""):
    st.markdown(
        f'<div class="aw-section"><div><div class="aw-section-kicker">{escape(kicker)}</div>'
        f'<div class="aw-section-title">{escape(title)}</div></div>'
        f'<div class="aw-section-note">{escape(note)}</div></div>', unsafe_allow_html=True)


def metric_card(label, value, unit="", note="", tone="accent"):
    st.markdown(
        f'<div class="aw-card aw-card-{escape(tone)}"><div class="aw-card-label">{escape(label)}</div>'
        f'<div class="aw-card-value">{escape(str(value))}<span class="aw-card-unit">{escape(unit)}</span></div>'
        f'<div class="aw-card-note">{escape(note)}</div></div>', unsafe_allow_html=True)


def risk_level(value):
    if value < .25:
        return "低评分", "safe"
    if value < .50:
        return "中低评分", "moderate"
    if value < .65:
        return "中等评分", "caution"
    if value < .85:
        return "高评分", "high-risk"
    return "极高评分", "critical"


def risk_card(value, low=None, high=None, exceedance=None, label="航线平均风险评分"):
    level, css = risk_level(float(value))
    low = float(value) if low is None else float(low)
    high = float(value) if high is None else float(high)
    exceedance_text = "—" if exceedance is None else f"{float(exceedance):.1%}"
    st.markdown(
        f'<div class="aw-risk-card" data-testid="risk-score-card"><div class="aw-risk-top">'
        f'<div><div class="aw-card-label">{escape(label)}</div><div class="aw-risk-value">{float(value):.3f}</div></div>'
        f'{status_badge(level, css)}</div><div class="aw-risk-track"><div class="aw-risk-fill" style="width:{min(100,max(1,float(value)*100)):.1f}%"></div></div>'
        f'<div class="aw-risk-range"><span>90%采样区间 · {low:.3f} — {high:.3f}</span>'
        f'<span>任务平均评分超阈比例 · {exceedance_text}</span></div></div>',
        unsafe_allow_html=True,
    )


def mission_status_bar(task, risk, uncertainty, route_status, valid_time=None):
    departure=pd.Timestamp(valid_time).tz_convert('Asia/Shanghai').strftime('%m/%d %H:%M') if valid_time is not None else f"模拟 +{task.get('hour',0)} 小时"
    items = [
        ("任务端点", f"{task['start']} → {task['goal']}"), ("飞行高度", f"{task['height']} m"),
        ("起飞时间（北京时间）", departure), ("平均风险评分", f"{risk:.3f}" if risk is not None else "无可用结果"),
        ("风险评分标准差", f"{uncertainty:.3f}"), ("航线状态", route_status),
    ]
    html = "".join(f'<div class="aw-statusitem"><div class="aw-status-label">{escape(k)}</div>'
                   f'<div class="aw-status-value">{escape(v)}</div></div>' for k, v in items)
    st.markdown(f'<div class="aw-statusbar" data-testid="mission-status-bar">{html}</div>', unsafe_allow_html=True)


def route_card(key, route, recommended=False, unsafe_ratio=None):
    names = {"direct": "直飞对照", "shortest": "最短路径", "weather": "气象优化",
             "robust": "稳健规划"}
    if route is None:
        st.markdown(f'<div class="aw-route-card" style="--route-color:{ROUTE_COLORS.get(key)}">'
                    f'<div class="aw-route-name">{names.get(key, key)}</div><div class="aw-route-main">无可行航线</div>'
                    '<div class="aw-card-note">当前条件下无可行航线</div></div>', unsafe_allow_html=True)
        return
    tag = "推荐路线" if recommended else ("路径可行" if route.feasible else "不满足约束")
    st.markdown(
        f'<div class="aw-route-card {"recommended" if recommended else ""}" style="--route-color:{ROUTE_COLORS.get(key)}">'
        f'<div class="aw-route-name">{names.get(key, key)}</div><div class="aw-route-main">{route.distance_m/1000:.2f}<span class="aw-card-unit">km</span></div>'
        f'<div class="aw-route-grid"><div class="aw-route-stat">平均风险评分<strong>{route.expected_risk:.3f}</strong></div>'
        f'<div class="aw-route-stat">最高点风险评分<strong>{route.max_risk:.3f}</strong></div>'
        f'<div class="aw-route-stat">风险评分标准差<strong>{route.risk_std:.3f}</strong></div>'
        f'<div class="aw-route-stat">评分超阈航段占比<strong>{"—" if unsafe_ratio is None else f"{unsafe_ratio:.1%}"}</strong></div>'
        f'<div class="aw-route-stat">路径可行<strong>{"是" if route.feasible else "否"}</strong></div></div>'
        f'<span class="aw-route-tag">{tag}</span></div>', unsafe_allow_html=True)


def info_banner(title, text, tone="info"):
    st.markdown(f'<div class="aw-banner aw-banner-{escape(tone)}"><strong>{escape(title)}</strong>{escape(text)}</div>',
                unsafe_allow_html=True)


def render_limitations(items):
    rows = "".join(f"<li>{escape(str(item))}</li>" for item in items)
    st.markdown(f'<div class="aw-limitations"><div class="aw-limitations-title">数据与参数</div><ul>{rows}</ul></div>',
                unsafe_allow_html=True)


def empty_state(title, text):
    st.markdown(f'<div class="aw-empty"><div class="aw-empty-title">{escape(title)}</div>'
                f'<div class="aw-empty-text">{escape(text)}</div></div>', unsafe_allow_html=True)


def window_card(time, level, risk, best=False):
    _, css = risk_level(risk)
    st.markdown(f'<div class="aw-window {"best" if best else ""}"><div class="aw-window-time">{escape(time)}</div>'
                f'{status_badge("最低综合评分" if best else level, "safe" if best else css)}'
                f'<div class="aw-window-risk">风险评分 {risk:.3f}</div></div>', unsafe_allow_html=True)
