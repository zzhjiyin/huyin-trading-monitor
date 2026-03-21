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

CONTRACT_SYMBOL = "ag2606"
CONTRACT_CANDIDATES = ["ag2606", "AG2606"]
CONTRACT_LABEL = "AG2606"

MA_FAST = 20
MA_SLOW = 60
ADD_STEP = 30
TRAIL_STEP = 40
OPEN_FILTER = 5
TARGET_LOT = 3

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
TEXT_CLOSE_ALL = u("\\uff0c\\u5168\\u90e8\\u5e73\\u4ed3\\uff0c\\u539f\\u6301\\u4ed3")
TEXT_HAND = u("\\u624b")
TEXT_TREND_FAIL = u("\\u8d8b\\u52bf\\u5931\\u6548\\uff0c\\u5168\\u90e8\\u5e73\\u4ed3\\uff0c\\u539f\\u6301\\u4ed3")
TEXT_ADD_POSITION = u("\\u6d6e\\u76c8\\u52a0\\u4ed3")
TEXT_AT_PRICE = u("\\u624b\\uff0c\\u73b0\\u4ef7")
TEXT_TOTAL_POSITION = u("\\uff0c\\u603b\\u6301\\u4ed3")
TEXT_OPEN_LONG = u("\\u5f00\\u591a")
TEXT_PRICE = u("\\u624b\\uff0c\\u4ef7\\u683c")
TEXT_BREAKOUT = u("\\uff0c\\u7a81\\u7834\\u524d\\u9ad8")
TEXT_CURRENT_STATE = u("\\u5f53\\u524d\\u72b6\\u6001")
TEXT_CONTRACT = u("\\u5408\\u7ea6")
TEXT_POSITION = u("\\u6301\\u4ed3")
TEXT_ENTRY = u("\\u5165\\u573a")
TEXT_HIGHEST = u("\\u6700\\u9ad8")
TEXT_ADD_LEVEL = u("\\u52a0\\u4ed3\\u7ea7\\u6570")
TEXT_LAST_PRICE = u("\\u6700\\u65b0\\u4ef7")
TEXT_SIGNALER = u("\\u5b9e\\u65f6\\u4fe1\\u53f7\\u673a")
TEXT_NO_INTRADAY_FETCH = u("\\u4eca\\u65e5\\u672a\\u83b7\\u53d6\\u5230")
TEXT_SKIP_INTRADAY = u("\\u5206\\u949f\\u6570\\u636e\\uff0c\\u8df3\\u8fc7\\u76d8\\u4e2d\\u4fe1\\u53f7\\u3002")
TEXT_FETCHED = u("\\u5df2\\u83b7\\u53d6")
TEXT_MINUTE_COUNT = u("\\u6761\\u5206\\u949f\\u6570\\u636e\\uff0c\\u6700\\u65b0\\u65f6\\u95f4")


def log(message: str) -> None:
    timestamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{timestamp}] {message}"
    print(line)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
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
        "added_level": 0,
        "last_close": None,
        "last_update": None,
        "last_bar_time": None,
        "pos": 0,
        "highest_price": None,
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
    out["ma_fast"] = out["close"].rolling(MA_FAST).mean()
    out["ma_slow"] = out["close"].rolling(MA_SLOW).mean()
    out["trend_up"] = ((out["ma_fast"] > out["ma_slow"]) & (out["close"] > out["ma_fast"])).astype(int)
    out["vol_ma"] = out["volume"].rolling(30).mean()
    out["vol_break"] = (out["volume"] > out["vol_ma"] * 1.5).astype(int)
    return out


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
    added_level = int(state.get("added_level", 0))
    last_close = state.get("last_close")

    for ts, row in df_new.iterrows():
        close = float(row["close"])
        high = float(row["high"])
        trend_up = int(row.get("trend_up", 0))
        vol_break = int(row.get("vol_break", 0))

        if position > 0:
            highest_since_entry = close if highest_since_entry is None else max(highest_since_entry, high)
            stop_price = highest_since_entry - TRAIL_STEP
            if close <= stop_price:
                log(f"{ts} {TEXT_STOP_PROFIT} {close:.0f} <= {stop_price:.0f}{TEXT_CLOSE_ALL} {position} {TEXT_HAND}")
                position = 0
                entry_price = None
                base_price = None
                highest_since_entry = None
                added_level = 0
            elif trend_up == 0:
                log(f"{ts} {TEXT_TREND_FAIL} {position} {TEXT_HAND}")
                position = 0
                entry_price = None
                base_price = None
                highest_since_entry = None
                added_level = 0
            else:
                move = close - (base_price if base_price is not None else close)
                should_level = int(move // ADD_STEP)
                if should_level > added_level and position < TARGET_LOT:
                    add_lots = min(should_level - added_level, TARGET_LOT - position)
                    position += add_lots
                    added_level += add_lots
                    if base_price is None:
                        base_price = close
                    log(f"{ts} {TEXT_ADD_POSITION} {add_lots} {TEXT_AT_PRICE} {close:.0f}{TEXT_TOTAL_POSITION} {position} {TEXT_HAND}")
        else:
            if is_in_allowed_time(ts):
                recent_seg = trend_df.loc[:ts, "high"].tail(OPEN_FILTER + 1)[:-1]
                recent_high = recent_seg.max() if not recent_seg.empty else -np.inf
                if trend_up == 1 and vol_break == 1 and close > recent_high:
                    position = 1
                    entry_price = close
                    base_price = close
                    highest_since_entry = high
                    added_level = 0
                    log(f"{ts} {TEXT_OPEN_LONG} 1 {TEXT_PRICE} {close:.0f}{TEXT_BREAKOUT} {recent_high:.0f}")

        last_close = close
        state["last_ts"] = ts.strftime("%Y-%m-%d %H:%M:%S")
        state["last_bar_time"] = ts.strftime("%Y-%m-%d %H:%M:%S")

    state["position"] = position
    state["entry_price"] = entry_price
    state["base_price"] = base_price
    state["highest_since_entry"] = highest_since_entry
    state["added_level"] = added_level
    state["last_close"] = last_close
    state["pos"] = position
    state["highest_price"] = highest_since_entry
    state["add_count"] = added_level

    log(
        f"{TEXT_CURRENT_STATE}: {TEXT_CONTRACT} {CONTRACT_LABEL} | "
        f"{TEXT_POSITION} {position} {TEXT_HAND} | {TEXT_ENTRY} {entry_price} | "
        f"{TEXT_HIGHEST} {highest_since_entry} | {TEXT_ADD_LEVEL} {added_level} | "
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
