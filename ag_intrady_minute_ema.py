# -*- coding: utf-8 -*-
"""
ag_ema21_ema55_pyramid_backtest.py

AG0 1分钟：EMA21/EMA55 + 阶梯加仓 + 移动止盈(回撤止损) 的日内回测（单日）
数据：akshare.futures_zh_minute_sina(symbol="AG0", period="1")

核心逻辑（只做多）：
- 入场：EMA21 上穿 EMA55（可选 close > EMA21）+ 允许开仓时间窗
- 持仓：
    1) 更新 highest_since_entry
    2) close <= highest_since_entry - TRAIL_STEP -> 全平
    3) EMA21 <= EMA55 -> 趋势失效全平
    4) 浮盈加仓：从 base_price 开始，每上涨 ADD_STEP 点加 1 手，最多 TARGET_LOT

成本模型：
- 每次成交（买/卖）收 COMMISSION_PER_LOT * lots
- 滑点：买入 price = close + SLIPPAGE_POINTS；卖出 price = close - SLIPPAGE_POINTS
"""

import datetime as dt
from dataclasses import dataclass
from typing import List, Dict, Optional

import numpy as np
import pandas as pd
import akshare as ak


# ===================== 参数区 =====================

TRADE_DATE = "2025-12-17"      # 回测日期（YYYY-MM-DD）

EMA_FAST = 21
EMA_SLOW = 55

# 入场额外确认（减少震荡反复）
REQUIRE_CLOSE_ABOVE_EMA_FAST = True

# 允许开仓时间窗（只限制开仓，不限制平仓）
ALLOWED_TIME_WINDOWS = [
    ("21:05", "23:00"),
    ("09:05", "10:30"),
    ("13:30", "14:50"),
]

# ====== 原来那套：阶梯加仓 + 移动止盈 ======
ADD_STEP = 30        # 每上涨 30 点加一次仓（每次 +1手）
TRAIL_STEP = 40      # 从最高价回撤 40 点 -> 全平
TARGET_LOT = 2       # 最多持仓手数（建议跟你“最多开2手”一致）

# ====== 成本与合约参数（按你实际修改） ======
POINT_VALUE = 15.0           # 1点=多少元/手（示例）
SLIPPAGE_POINTS = 1.0        # 每次成交滑点（点）
COMMISSION_PER_LOT = 2.0     # 每次成交手续费（元/手/次）（开仓算一次、加仓算一次、平仓算一次）

INIT_EQUITY = 200000.0

EXPORT_XLSX = True
EXPORT_PATH = r"E:\沪银\intrady\AG0_EMA21_EMA55_PYRAMID_backtest.xlsx"


# ===================== 工具函数 =====================

def _str_to_time(s: str) -> dt.time:
    hh, mm = s.split(":")
    return dt.time(int(hh), int(mm))

ALLOWED_WINDOWS_PARSED = [(_str_to_time(s), _str_to_time(e)) for s, e in ALLOWED_TIME_WINDOWS]

def is_in_allowed_time(ts: pd.Timestamp) -> bool:
    t = ts.time()
    for start, end in ALLOWED_WINDOWS_PARSED:
        if start <= t <= end:
            return True
    return False


def get_ag_minute_data(trade_date_str: str) -> pd.DataFrame:
    """
    获取 AG0 1分钟数据，并筛选指定交易日。
    """
    df = ak.futures_zh_minute_sina(symbol="AG0", period="1")

    # 兼容时间列
    dt_col = None
    for c in ["datetime", "time", "date"]:
        if c in df.columns:
            dt_col = c
            break
    if dt_col is None:
        raise ValueError(f"无法识别分钟数据时间列，返回列：{df.columns.tolist()}")

    df["datetime"] = pd.to_datetime(df[dt_col])
    df = df.set_index("datetime").sort_index()

    # 标准化列名
    new_cols = {}
    for c in df.columns:
        lc = c.lower()
        if lc in ("open", "high", "low", "close", "volume"):
            new_cols[c] = lc
        elif lc in ("num", "trade"):
            new_cols[c] = "volume"
    df = df.rename(columns=new_cols)

    keep_cols = [c for c in ["open", "high", "low", "close", "volume"] if c in df.columns]
    df = df[keep_cols].copy()

    trade_date = pd.to_datetime(trade_date_str).date()
    df = df[df.index.date == trade_date].dropna(subset=["open", "high", "low", "close"])
    return df


def add_ema_signals(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["ema_fast"] = out["close"].ewm(span=EMA_FAST, adjust=False).mean()
    out["ema_slow"] = out["close"].ewm(span=EMA_SLOW, adjust=False).mean()

    # 用上一根确认交叉，避免“用当前bar收盘又立刻成交”的未来函数感
    fast_prev = out["ema_fast"].shift(1)
    slow_prev = out["ema_slow"].shift(1)
    fast_now = out["ema_fast"]
    slow_now = out["ema_slow"]

    out["cross_up"] = ((fast_prev <= slow_prev) & (fast_now > slow_now)).astype(int)
    out["cross_dn"] = ((fast_prev >= slow_prev) & (fast_now < slow_now)).astype(int)

    if REQUIRE_CLOSE_ABOVE_EMA_FAST:
        out["allow_long"] = ((out["close"] > out["ema_fast"]) & (out["ema_fast"] > out["ema_slow"])).astype(int)
    else:
        out["allow_long"] = (out["ema_fast"] > out["ema_slow"]).astype(int)

    # 趋势状态（用于持仓趋势失效）
    out["trend_up"] = (out["ema_fast"] > out["ema_slow"]).astype(int)
    return out


@dataclass
class Execution:
    time: pd.Timestamp
    side: str             # "BUY" / "SELL"
    lots: int
    fill_price: float
    commission: float
    note: str = ""


@dataclass
class RoundTrip:
    entry_time: pd.Timestamp
    entry_price: float
    entry_lots: int
    exit_time: Optional[pd.Timestamp] = None
    exit_price: Optional[float] = None
    max_lots: int = 1
    gross_pnl: float = 0.0
    commission: float = 0.0
    net_pnl: float = 0.0
    reason: str = ""


def backtest_ema_pyramid(df: pd.DataFrame) -> Dict[str, object]:
    cash = INIT_EQUITY

    pos = 0
    avg_cost = 0.0                # 持仓平均成本（含滑点）
    base_price = 0.0              # 阶梯加仓基准（用入场时的 close）
    added_level = 0               # 已加仓次数（每次+1手）
    highest_since_entry = 0.0

    equity_curve = []
    pos_curve = []

    executions: List[Execution] = []
    rounds: List[RoundTrip] = []
    cur_round: Optional[RoundTrip] = None

    def equity_at(mkt_close: float) -> float:
        if pos <= 0:
            return cash
        return cash + (mkt_close - avg_cost) * POINT_VALUE * pos

    def buy(ts: pd.Timestamp, lots: int, mkt_close: float, note: str):
        nonlocal cash, pos, avg_cost, cur_round
        if lots <= 0:
            return
        fill = float(mkt_close + SLIPPAGE_POINTS)
        comm = float(COMMISSION_PER_LOT * lots)
        cash -= comm

        # 更新持仓均价
        if pos == 0:
            avg_cost = fill
        else:
            avg_cost = (avg_cost * pos + fill * lots) / (pos + lots)

        pos += lots
        executions.append(Execution(ts, "BUY", lots, fill, comm, note))

        if cur_round is None:
            # 新回合
            cur_round = RoundTrip(entry_time=ts, entry_price=fill, entry_lots=lots, max_lots=pos)
            rounds.append(cur_round)
        else:
            cur_round.max_lots = max(cur_round.max_lots, pos)
        cur_round.commission += comm

    def sell_all(ts: pd.Timestamp, mkt_close: float, reason: str):
        nonlocal cash, pos, avg_cost, cur_round, added_level, base_price, highest_since_entry
        if pos <= 0:
            return
        fill = float(mkt_close - SLIPPAGE_POINTS)
        lots = pos
        comm = float(COMMISSION_PER_LOT * lots)

        gross = (fill - avg_cost) * POINT_VALUE * lots
        cash += gross
        cash -= comm

        executions.append(Execution(ts, "SELL", lots, fill, comm, reason))

        if cur_round is not None:
            cur_round.exit_time = ts
            cur_round.exit_price = fill
            cur_round.gross_pnl = float(gross)
            cur_round.commission += comm
            cur_round.net_pnl = float(cur_round.gross_pnl - cur_round.commission)
            cur_round.reason = reason
            cur_round = None

        # reset
        pos = 0
        avg_cost = 0.0
        added_level = 0
        base_price = 0.0
        highest_since_entry = 0.0

    for ts, row in df.iterrows():
        close = float(row["close"])
        cross_up = int(row["cross_up"])
        trend_up = int(row["trend_up"])
        allow_long = int(row["allow_long"])

        # ========== 有持仓：更新最高价 & 检查退出 ==========
        if pos > 0:
            highest_since_entry = max(highest_since_entry, close)

            # 1) 移动止盈（回撤止损）
            stop_price = highest_since_entry - TRAIL_STEP
            if close <= stop_price:
                sell_all(ts, close, f"回撤止盈(TRAIL_STEP={TRAIL_STEP})")
            # 2) 趋势失效全平
            elif trend_up == 0:
                sell_all(ts, close, "趋势失效(EMA21<=EMA55)")
            else:
                # 3) 趋势仍在：浮盈加仓
                move = close - base_price
                should_level = int(move // ADD_STEP)
                if should_level > added_level and pos < TARGET_LOT:
                    add_lots = min(should_level - added_level, TARGET_LOT - pos)
                    # 原逻辑：每级 +1手，所以 add_lots 就是“级数差”
                    buy(ts, int(add_lots), close, f"阶梯加仓(+{ADD_STEP}点/级)")
                    added_level += int(add_lots)

        # ========== 无持仓：检查入场 ==========
        if pos == 0:
            if is_in_allowed_time(ts) and cross_up == 1 and allow_long == 1:
                # 开 1 手
                buy(ts, 1, close, "EMA金叉开多")
                base_price = close            # 阶梯加仓基准用“市场价close”（跟你原脚本一致）
                highest_since_entry = close
                added_level = 0

        equity_curve.append(equity_at(close))
        pos_curve.append(pos)

    # 收盘强制平仓（典型日内）
    if pos > 0:
        last_ts = df.index[-1]
        last_close = float(df["close"].iloc[-1])
        sell_all(last_ts, last_close, "收盘强平")

        # 强制覆盖最后权益（避免最后一根还显示浮动）
        equity_curve[-1] = equity_at(last_close)

    out = df.copy()
    out["pos"] = pos_curve
    out["equity"] = pd.Series(equity_curve, index=out.index)

    exec_df = pd.DataFrame([e.__dict__ for e in executions]) if executions else pd.DataFrame()
    rounds_df = pd.DataFrame([r.__dict__ for r in rounds]) if rounds else pd.DataFrame()

    net_pl = float(out["equity"].iloc[-1] - INIT_EQUITY)
    max_dd = float((out["equity"] / out["equity"].cummax() - 1.0).min())

    win_rate = float((rounds_df["net_pnl"] > 0).mean()) if (not rounds_df.empty and "net_pnl" in rounds_df.columns) else np.nan
    pf = float(
        rounds_df.loc[rounds_df["net_pnl"] > 0, "net_pnl"].sum()
        / abs(rounds_df.loc[rounds_df["net_pnl"] < 0, "net_pnl"].sum())
    ) if (not rounds_df.empty and (rounds_df["net_pnl"] < 0).any()) else np.inf

    return {
        "minute_df": out,
        "executions_df": exec_df,
        "rounds_df": rounds_df,
        "net_pl": net_pl,
        "max_drawdown": max_dd,
        "win_rate": win_rate,
        "profit_factor": pf,
        "final_equity": float(out["equity"].iloc[-1]),
    }


def main():
    print(f"=== EMA{EMA_FAST}/EMA{EMA_SLOW} + Pyramid 回测 | TRADE_DATE={TRADE_DATE} ===")
    df = get_ag_minute_data(TRADE_DATE)
    if df.empty:
        print("❌ 没有取到该交易日分钟数据（Sina分钟接口可能只覆盖当日/近当日）。")
        return

    df = add_ema_signals(df)
    res = backtest_ema_pyramid(df)

    print("\n===== 绩效摘要 =====")
    print(f"最终权益：{res['final_equity']:.2f}")
    print(f"净盈亏(元)：{res['net_pl']:.2f}")
    print(f"最大回撤：{res['max_drawdown']*100:.2f}%")
    print(f"胜率：{res['win_rate']*100:.2f}%" if not np.isnan(res["win_rate"]) else "胜率：N/A")
    print(f"Profit Factor：{res['profit_factor']:.2f}" if np.isfinite(res["profit_factor"]) else "Profit Factor：inf")

    if not res["rounds_df"].empty:
        print("\n===== 交易回合（前10条） =====")
        print(res["rounds_df"].head(10))
    else:
        print("\n（本日无交易回合）")

    if EXPORT_XLSX:
        try:
            with pd.ExcelWriter(EXPORT_PATH, engine="openpyxl") as w:
                res["minute_df"].to_excel(w, sheet_name="minute_result")
                res["executions_df"].to_excel(w, sheet_name="executions", index=False)
                res["rounds_df"].to_excel(w, sheet_name="round_trips", index=False)
            print(f"\n✅ 已导出：{EXPORT_PATH}")
        except Exception as e:
            print(f"\n⚠ 导出失败：{e}")


if __name__ == "__main__":
    main()
