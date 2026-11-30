"""Forecast-only replay clock. Offsets denote elapsed hours, never row indices."""
import pandas as pd


def replay_time(frame, hour):
    if isinstance(hour, bool) or int(hour) != hour or hour < 0:
        raise ValueError("Replay hour must be a nonnegative integer")
    valid_time = pd.to_datetime(frame.time, utc=True).min() + pd.Timedelta(hours=int(hour))
    if not pd.to_datetime(frame.time, utc=True).eq(valid_time).any():
        raise ValueError(f"No forecast snapshot at {valid_time}; gaps are not skipped")
    return valid_time


def window_semantics(mode):
    historical = mode in {"REAL_HISTORICAL", "LOCALIZED_EXPERIMENTAL"}
    return {
        "comparison_kind": "fixed_lead_replay" if historical else "forecast_comparison",
        "common_decision_time_verified": False,
        "recommendation_allowed": mode == "DEMO_SYNTHETIC",
        "notice": ("固定 +24 h 回放的各时刻拥有不同信息时刻，仅作历史比较，不能作为同一次决策的起飞窗口推荐。"
                   if historical else "合成工程演示。" if mode == "DEMO_SYNTHETIC" else
                   "实时预报起报时刻不可核验，仅展示候选时刻，需核实资料时效后人工决策。"),
    }
