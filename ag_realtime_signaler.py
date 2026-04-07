# -*- coding: utf-8 -*-
"""
AG2606 实时信号机

职责：
1. 每分钟抓一次 AG2606 分钟数据
2. 更新持仓/趋势/价格状态
3. 只写实时状态文件，不刷新宏观新闻
"""

from __future__ import annotations

import datetime as dt
import json
import os
from datetime import time

import akshare as ak
import numpy as np
import pandas as pd

BASE_DIR = os.path.dirname(__file__)
STATE_PATH = os.path.join(BASE_DIR, "ag_realtime_state.json")
LOG_PATH = os.path.join(BASE_DIR, "ag_realtime_signaler.log")
LOG_DIR = os.path.join(BASE_DIR, "logs")

CONTRACT_SYMBOL = "ag2606"
CONTRACT_CANDIDATES = ["ag2606", "AG2606"]
CONTRACT_LABEL = "AG2606"

MA_FAST = 20
MA_SLOW = 60
SLOPE_LOOKBACK = 5
TRAIL_STEP = 40
HARD_STOP_STEP = 35
BREAKOUT_LOOKBACK = 12
VOL_MA_PERIOD = 30
VOL_BREAK_RATIO = 1.3
ATR_PERIOD = 14
ADX_PERIOD = 14
ADX_MIN = 20
BODY_RATIO_MIN = 0.45
MAX_POSITION = 1
REENTRY_COOLDOWN = 6

ALLOWED_TIME_WINDOWS = [
    ("21:05", "23:00"),
    ("09:05", "10:30"),
    ("13:30", "14:50"),
]


def u(text: str) -> str:
    try:
        return text.encode("ascii").decode("unicode_escape")
    except UnicodeEncodeError:
        return text


TEXT_NO_STATE_FILE = u("\\u672a\\u627e\\u5230\\u72b6\\u6001\\u6587\\u4ef6\\uff0c\\u4f7f\\u7528\\u9ed8\\u8ba4\\u7a7a\\u4ed3\\u72b6\\u6001\\u3002")
TEXT_LOAD_STATE_FAILED = u("\\u8bfb\\u53d6\\u72b6\\u6001\\u6587\\u4ef6\\u5931\\u8d25\\uff0c\\u4f7f\\u7528\\u9ed8\\u8ba4\\u72b6\\u6001")
TEXT_MINUTE_API_ERROR = u("\\u5206\\u949f\\u6570\\u636e\\u63a5\\u53e3\\u62a5\\u9519")
TEXT_MINUTE_TIME_COL_ERROR = u("\\u65e0\\u6cd5\\u8bc6\\u522b\\u5206\\u949f\\u6570\\u636e\\u65f6\\u95f4\\u5217")
TEXT_NO_MINUTE_DATA = u("\\u4eca\\u65e5\\u6682\\u65e0\\u5206\\u949f\\u6570\\u636e\\uff0c\\u53ef\\u80fd\\u672a\\u5f00\\u76d8\\u6216\\u63a5\\u53e3\\u5f02\\u5e38\\u3002")
TEXT_NO_NEW_BAR = u("\\u6ca1\\u6709\\u65b0\\u7684\\u5206\\u949f\\u6570\\u636e\\uff0c\\u5df2\\u5904\\u7406\\u5230\\u6700\\u65b0\\u4e00\\u6839 K \\u7ebf\\u3002")
TEXT_PROCESS = u("\\u672c\\u6b21\\u5904\\u7406")
TEXT_BARS_RANGE = u("\\u6839\\u65b0 K \\u7ebf\\uff0c\\u533a\\u95f4")
TEXT_STOP_PROFIT = u("\\u89e6\\u53d1\\u79fb\\u52a8\\u6b62\\u76c8\\uff0c\\u73b0\\u4ef7")
TEXT_HARD_STOP = u("\\u89e6\\u53d1\\u56fa\\u5b9a\\u6b62\\u635f\\uff0c\\u73b0\\u4ef7")
TEXT_CLOSE_ALL = u("\\uff0c\\u5168\\u90e8\\u5e73\\u4ed3\\uff0c\\u539f\\u6301\\u4ed3")
TEXT_HAND = u("\\u624b")
TEXT_TREND_FAIL = u("\\u8d8b\\u52bf\\u5931\\u6548\\uff0c\\u5168\\u90e8\\u5e73\\u4ed3\\uff0c\\u539f\\u6301\\u4ed3")
TEXT_OPEN_LONG = u("\\u5f00\\u591a")
TEXT_OPEN_SHORT = u("\\u5f00\\u7a7a")
TEXT_PRICE = u("\\u624b\\uff0c\\u4ef7\\u683c")
TEXT_BREAKOUT = u("\\uff0c\\u7a81\\u7834\\u524d\\u9ad8")
TEXT_BREAKDOWN = u("\\uff0c\\u8dcc\\u7834\\u524d\\u4f4e")
TEXT_CURRENT_STATE = u("\\u5f53\\u524d\\u72b6\\u6001")
TEXT_CONTRACT = u("\\u5408\\u7ea6")
TEXT_DIRECTION = u("\\u65b9\\u5411")
TEXT_POSITION = u("\\u6301\\u4ed3")
TEXT_ENTRY = u("\\u5165\\u573a")
TEXT_HIGHEST = u("\\u6700\\u9ad8")
TEXT_LOWEST = u("\\u6700\\u4f4e")
TEXT_LAST_PRICE = u("\\u6700\\u65b0\\u4ef7")
TEXT_SIGNALER = u("\\u5b9e\\u65f6\\u4fe1\\u53f7\\u673a")
TEXT_NO_INTRADAY_FETCH = u("\\u4eca\\u65e5\\u672a\\u83b7\\u53d6\\u5230")
TEXT_SKIP_INTRADAY = u("\\u5206\\u949f\\u6570\\u636e\\uff0c\\u8df3\\u8fc7\\u76d8\\u4e2d\\u4fe1\\u53f7\\u3002")
TEXT_FETCHED = u("\\u5df2\\u83b7\\u53d6")
TEXT_MINUTE_COUNT = u("\\u6761\\u5206\\u949f\\u6570\\u636e\\uff0c\\u6700\\u65b0\\u65f6\\u95f4")
TEXT_COOLDOWN = u("\\u51b7\\u5374\\u4e2d")
TEXT_LONG = u("\\u505a\\u591a")
TEXT_SHORT = u("\\u505a\\u7a7a")
TEXT_FLAT = u("\\u7a7a\\u4ed3")


def log(message: str) -> None:
    now = dt.datetime.now()
    timestamp = now.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{timestamp}] {message}"
    print(line)
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        daily_log_path = os.path.join(LOG_DIR, f"ag_realtime_signaler_{now.strftime('%Y-%m-%d')}.log")
        for path in (LOG_PATH, daily_log_path):
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except Exception:
        pass


def _str_to_time(value: str) -> time:
    hh, mm = value.split(":")
    return time(int(hh), int(mm))


ALLOWED_WINDOWS_PARSED = [(_str_to_time(start), _str_to_time(end)) for start, end in ALLOWED_TIME_WINDOWS]


def is_in_allowed_time(ts: pd.Timestamp) -> bool:
    current = ts.time()
    return any(start <= current <= end for start, end in ALLOWED_WINDOWS_PARSED)


def default_state() -> dict:
    return {
        "contract_symbol": CONTRACT_SYMBOL,
        "contract_label": CONTRACT_LABEL,
        "market_status": "idle",
        "last_ts": None,
        "position": 0,
        "entry_price": None,
        "base_price": None,
        "highest_since_entry": None,
        "lowest_since_entry": None,
        "added_level": 0,
        "last_close": None,
        "last_update": None,
        "last_bar_time": None,
        "last_exit_reason": None,
        "cooldown_remaining": 0,
        "pos": 0,
        "highest_price": None,
        "lowest_price": None,
        "add_count": 0,
    }


def normalize_state(state: dict) -> dict:
    merged = default_state()
    incoming = state or {}
    for key in merged.keys():
        if key in incoming:
            merged[key] = incoming[key]
    merged["contract_symbol"] = CONTRACT_SYMBOL
    merged["contract_label"] = CONTRACT_LABEL
    merged["pos"] = merged.get("position", 0)
    merged["highest_price"] = merged.get("highest_since_entry")
    merged["lowest_price"] = merged.get("lowest_since_entry")
    merged["add_count"] = merged.get("added_level", 0)
    return merged


def load_state() -> dict:
    if not os.path.exists(STATE_PATH):
        log(TEXT_NO_STATE_FILE)
        return default_state()
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return normalize_state(json.load(f))
    except Exception as exc:
        log(f"{TEXT_LOAD_STATE_FAILED}: {exc}")
        return default_state()


def save_state(state: dict) -> None:
    state = normalize_state(state)
    state["last_update"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with open(STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def get_today_str() -> str:
    return dt.date.today().strftime("%Y-%m-%d")


def get_ag_minute_data(trade_date_str: str) -> pd.DataFrame:
    last_error: Exception | None = None
    df = None
    for symbol in CONTRACT_CANDIDATES:
        try:
            df = ak.futures_zh_minute_sina(symbol=symbol, period="1")
            break
        except Exception as exc:
            last_error = exc
    if df is None:
        raise RuntimeError(f"{TEXT_MINUTE_API_ERROR}: {last_error}")

    time_cols = ["datetime", "time", "date"]
    dt_col = next((c for c in time_cols if c in df.columns), None)
    if dt_col is None:
        raise ValueError(f"{TEXT_MINUTE_TIME_COL_ERROR}: {df.columns.tolist()}")

    df["datetime"] = pd.to_datetime(df[dt_col])
    df = df.set_index("datetime").sort_index()
    rename_map = {
        "open": "open",
        "high": "high",
        "low": "low",
        "close": "close",
        "volume": "volume",
        "num": "volume",
        "trade": "volume",
    }
    df = df.rename(columns={col: rename_map[col.lower()] for col in df.columns if col.lower() in rename_map})
    keep_cols = [col for col in ["open", "high", "low", "close", "volume"] if col in df.columns]
    df = df[keep_cols]
    trade_date = pd.to_datetime(trade_date_str).date()
    return df[df.index.date == trade_date]


def calc_minute_trend(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["ma_fast"] = out["close"].ewm(span=MA_FAST, adjust=False).mean()
    out["ma_slow"] = out["close"].ewm(span=MA_SLOW, adjust=False).mean()
    out["ma_slow_prev"] = out["ma_slow"].shift(SLOPE_LOOKBACK)
    out["trend_up"] = (
        (out["ma_fast"] > out["ma_slow"])
        & (out["close"] > out["ma_fast"])
        & (out["ma_slow"] > out["ma_slow_prev"])
    ).astype(int)
    out["trend_down"] = (
        (out["ma_fast"] < out["ma_slow"])
        & (out["close"] < out["ma_fast"])
        & (out["ma_slow"] < out["ma_slow_prev"])
    ).astype(int)
    out["vol_ma"] = out["volume"].rolling(VOL_MA_PERIOD).mean()
    out["vol_break"] = (out["volume"] > out["vol_ma"] * VOL_BREAK_RATIO).astype(int)

    prev_close = out["close"].shift(1)
    true_range = pd.concat(
        [
            out["high"] - out["low"],
            (out["high"] - prev_close).abs(),
            (out["low"] - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    out["atr"] = true_range.rolling(ATR_PERIOD).mean()

    up_move = out["high"].diff()
    down_move = -out["low"].diff()
    plus_dm = pd.Series(
        np.where((up_move > down_move) & (up_move > 0), up_move, 0.0),
        index=out.index,
    )
    minus_dm = pd.Series(
        np.where((down_move > up_move) & (down_move > 0), down_move, 0.0),
        index=out.index,
    )
    atr_smooth = true_range.rolling(ADX_PERIOD).mean().replace(0, np.nan)
    plus_di = 100 * (plus_dm.rolling(ADX_PERIOD).mean() / atr_smooth)
    minus_di = 100 * (minus_dm.rolling(ADX_PERIOD).mean() / atr_smooth)
    dx = ((plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)) * 100
    out["adx"] = dx.rolling(ADX_PERIOD).mean()

    bar_range = (out["high"] - out["low"]).replace(0, np.nan)
    out["body_ratio"] = ((out["close"] - out["open"]).abs() / bar_range).fillna(0.0)
    return out


def reset_position_state(
    *,
    last_exit_reason: str | None = None,
    cooldown_remaining: int = 0,
) -> dict:
    return {
        "position": 0,
        "entry_price": None,
        "base_price": None,
        "highest_since_entry": None,
        "lowest_since_entry": None,
        "added_level": 0,
        "last_exit_reason": last_exit_reason,
        "cooldown_remaining": cooldown_remaining,
    }


def position_direction(position: int) -> str:
    if position > 0:
        return TEXT_LONG
    if position < 0:
        return TEXT_SHORT
    return TEXT_FLAT


def process_new_bars(trend_df: pd.DataFrame, state: dict) -> dict:
    if trend_df.empty:
        log(TEXT_NO_MINUTE_DATA)
        return state

    last_ts_str = state.get("last_ts")
    df_new = trend_df[trend_df.index > pd.to_datetime(last_ts_str)] if last_ts_str else trend_df.copy()
    if df_new.empty:
        log(TEXT_NO_NEW_BAR)
        return state

    log(f"{TEXT_PROCESS} {len(df_new)} {TEXT_BARS_RANGE} {df_new.index[0]} -> {df_new.index[-1]}")

    position = int(state.get("position", 0))
    entry_price = state.get("entry_price")
    base_price = state.get("base_price")
    highest_since_entry = state.get("highest_since_entry")
    lowest_since_entry = state.get("lowest_since_entry")
    cooldown_remaining = int(state.get("cooldown_remaining", 0) or 0)
    last_close = state.get("last_close")

    for ts, row in df_new.iterrows():
        close = float(row["close"])
        high = float(row["high"])
        low = float(row["low"])
        trend_up = int(row.get("trend_up", 0))
        trend_down = int(row.get("trend_down", 0))
        vol_break = int(row.get("vol_break", 0))
        atr_value = float(row.get("atr", np.nan))
        adx_value = float(row.get("adx", np.nan))
        body_ratio = float(row.get("body_ratio", 0.0))
        signal_ready = not np.isnan(atr_value) and not np.isnan(adx_value)
        atr_min = max(TRAIL_STEP * 0.35, HARD_STOP_STEP * 0.35)
        exited_this_bar = False

        if position > 0:
            highest_since_entry = close if highest_since_entry is None else max(highest_since_entry, high)
            hard_stop_price = float(entry_price) - HARD_STOP_STEP
            trail_stop_price = highest_since_entry - TRAIL_STEP
            stop_price = max(hard_stop_price, trail_stop_price)
            if close <= hard_stop_price:
                log(f"{ts} {TEXT_HARD_STOP} {close:.0f} <= {hard_stop_price:.0f}{TEXT_CLOSE_ALL} {position} {TEXT_HAND}")
                cleared = reset_position_state(last_exit_reason="hard_stop_long", cooldown_remaining=REENTRY_COOLDOWN)
                position = cleared["position"]
                entry_price = cleared["entry_price"]
                base_price = cleared["base_price"]
                highest_since_entry = cleared["highest_since_entry"]
                lowest_since_entry = cleared["lowest_since_entry"]
                cooldown_remaining = cleared["cooldown_remaining"]
                exited_this_bar = True
            elif close <= stop_price:
                log(f"{ts} {TEXT_STOP_PROFIT} {close:.0f} <= {stop_price:.0f}{TEXT_CLOSE_ALL} {position} {TEXT_HAND}")
                cleared = reset_position_state(last_exit_reason="trail_stop_long", cooldown_remaining=REENTRY_COOLDOWN)
                position = cleared["position"]
                entry_price = cleared["entry_price"]
                base_price = cleared["base_price"]
                highest_since_entry = cleared["highest_since_entry"]
                lowest_since_entry = cleared["lowest_since_entry"]
                cooldown_remaining = cleared["cooldown_remaining"]
                exited_this_bar = True
            elif trend_up == 0:
                log(f"{ts} {TEXT_TREND_FAIL} {position} {TEXT_HAND}")
                cleared = reset_position_state(last_exit_reason="trend_fail_long", cooldown_remaining=REENTRY_COOLDOWN)
                position = cleared["position"]
                entry_price = cleared["entry_price"]
                base_price = cleared["base_price"]
                highest_since_entry = cleared["highest_since_entry"]
                lowest_since_entry = cleared["lowest_since_entry"]
                cooldown_remaining = cleared["cooldown_remaining"]
                exited_this_bar = True
        elif position < 0:
            lowest_since_entry = close if lowest_since_entry is None else min(lowest_since_entry, low)
            hard_stop_price = float(entry_price) + HARD_STOP_STEP
            trail_stop_price = lowest_since_entry + TRAIL_STEP
            stop_price = min(hard_stop_price, trail_stop_price)
            if close >= hard_stop_price:
                log(f"{ts} {TEXT_HARD_STOP} {close:.0f} >= {hard_stop_price:.0f}{TEXT_CLOSE_ALL} {abs(position)} {TEXT_HAND}")
                cleared = reset_position_state(last_exit_reason="hard_stop_short", cooldown_remaining=REENTRY_COOLDOWN)
                position = cleared["position"]
                entry_price = cleared["entry_price"]
                base_price = cleared["base_price"]
                highest_since_entry = cleared["highest_since_entry"]
                lowest_since_entry = cleared["lowest_since_entry"]
                cooldown_remaining = cleared["cooldown_remaining"]
                exited_this_bar = True
            elif close >= stop_price:
                log(f"{ts} {TEXT_STOP_PROFIT} {close:.0f} >= {stop_price:.0f}{TEXT_CLOSE_ALL} {abs(position)} {TEXT_HAND}")
                cleared = reset_position_state(last_exit_reason="trail_stop_short", cooldown_remaining=REENTRY_COOLDOWN)
                position = cleared["position"]
                entry_price = cleared["entry_price"]
                base_price = cleared["base_price"]
                highest_since_entry = cleared["highest_since_entry"]
                lowest_since_entry = cleared["lowest_since_entry"]
                cooldown_remaining = cleared["cooldown_remaining"]
                exited_this_bar = True
            elif trend_down == 0:
                log(f"{ts} {TEXT_TREND_FAIL} {abs(position)} {TEXT_HAND}")
                cleared = reset_position_state(last_exit_reason="trend_fail_short", cooldown_remaining=REENTRY_COOLDOWN)
                position = cleared["position"]
                entry_price = cleared["entry_price"]
                base_price = cleared["base_price"]
                highest_since_entry = cleared["highest_since_entry"]
                lowest_since_entry = cleared["lowest_since_entry"]
                cooldown_remaining = cleared["cooldown_remaining"]
                exited_this_bar = True
        else:
            if cooldown_remaining > 0:
                log(f"{ts} {TEXT_COOLDOWN} {cooldown_remaining} bars")
                cooldown_remaining -= 1
            elif is_in_allowed_time(ts) and signal_ready and adx_value >= ADX_MIN and atr_value >= atr_min and vol_break == 1 and body_ratio >= BODY_RATIO_MIN:
                recent_high_seg = trend_df.loc[:ts, "high"].tail(BREAKOUT_LOOKBACK + 1)[:-1]
                recent_high = recent_high_seg.max() if not recent_high_seg.empty else -np.inf
                recent_low_seg = trend_df.loc[:ts, "low"].tail(BREAKOUT_LOOKBACK + 1)[:-1]
                recent_low = recent_low_seg.min() if not recent_low_seg.empty else np.inf
                if trend_up == 1 and close > recent_high:
                    position = MAX_POSITION
                    entry_price = close
                    base_price = close
                    highest_since_entry = high
                    lowest_since_entry = None
                    log(f"{ts} {TEXT_OPEN_LONG} {MAX_POSITION} {TEXT_PRICE} {close:.0f}{TEXT_BREAKOUT} {recent_high:.0f}")
                elif trend_down == 1 and close < recent_low:
                    position = -MAX_POSITION
                    entry_price = close
                    base_price = close
                    highest_since_entry = None
                    lowest_since_entry = low
                    log(f"{ts} {TEXT_OPEN_SHORT} {MAX_POSITION} {TEXT_PRICE} {close:.0f}{TEXT_BREAKDOWN} {recent_low:.0f}")

        if exited_this_bar:
            highest_since_entry = None
            lowest_since_entry = None

        last_close = close
        state["last_ts"] = ts.strftime("%Y-%m-%d %H:%M:%S")
        state["last_bar_time"] = ts.strftime("%Y-%m-%d %H:%M:%S")

    state["position"] = position
    state["entry_price"] = entry_price
    state["base_price"] = base_price
    state["highest_since_entry"] = highest_since_entry
    state["lowest_since_entry"] = lowest_since_entry
    state["added_level"] = 0
    state["cooldown_remaining"] = cooldown_remaining
    state["last_close"] = last_close
    state["pos"] = position
    state["highest_price"] = highest_since_entry
    state["lowest_price"] = lowest_since_entry
    state["add_count"] = 0

    log(
        f"{TEXT_CURRENT_STATE}: {TEXT_CONTRACT} {CONTRACT_LABEL} | "
        f"{TEXT_DIRECTION} {position_direction(position)} | {TEXT_POSITION} {abs(position)} {TEXT_HAND} | {TEXT_ENTRY} {entry_price} | "
        f"{TEXT_HIGHEST} {highest_since_entry} | {TEXT_LOWEST} {lowest_since_entry} | "
        f"{TEXT_LAST_PRICE} {last_close}"
    )
    return state


def main() -> None:
    trade_date = get_today_str()
    log(f"=== {CONTRACT_LABEL} {TEXT_SIGNALER} {trade_date} ===")
    state = load_state()

    df_min = get_ag_minute_data(trade_date)
    if df_min.empty:
        log(f"{TEXT_NO_INTRADAY_FETCH} {CONTRACT_LABEL} {TEXT_SKIP_INTRADAY}")
        state["market_status"] = "no_intraday_data"
        state["last_close"] = None
        state["last_bar_time"] = None
    else:
        log(f"{TEXT_FETCHED} {len(df_min)} {TEXT_MINUTE_COUNT} {df_min.index[-1]}")
        state["market_status"] = "live"
        trend_df = calc_minute_trend(df_min)
        state = process_new_bars(trend_df, state)

    save_state(state)


if __name__ == "__main__":
    main()
