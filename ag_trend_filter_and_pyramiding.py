# -*- coding: utf-8 -*-
"""
AG 主力（日线）趋势过滤 + 趋势加仓示例脚本

功能：
1）从 akshare 获取 AG 主力日线
2）计算 MA20 / MA60 + MACD
3）给出每日的 trend_state（+1 上升趋势 / 0 震荡 / -1 下降趋势）
4）基于“趋势 + 简单开仓条件”做一个示例策略
5）在趋势单里做阶梯加仓 + 移动止损，回测效果

你可以单独跑这个脚本看效果，
也可以把关键函数拷贝到 silver_predict_v2.py 里复用。
"""

import akshare as ak
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import datetime as dt
import matplotlib
matplotlib.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Arial Unicode MS"]  # 挑一个你机器上有的
matplotlib.rcParams["axes.unicode_minus"] = False  # 让负号正常显示
from matplotlib.font_manager import FontProperties 
# -------- 参数区 --------
START_DATE = "2015-01-01"
END_DATE = None   # None 表示取到最新

# 趋势过滤的参数
MA_SHORT = 20
MA_LONG = 60

# 趋势加仓参数（多头）
BASE_LOT = 1        # 初始手数
MAX_LOT = 3         # 最大手数
ADD_STEP = 80       # 每涨多少点加一次仓
TRAIL_STEP = 100    # 移动止损回撤多少点出场


def get_shfe_silver(start_date: str, end_date: str | None) -> pd.Series:
    """获取 AG 主力日线收盘价"""
    df = ak.futures_zh_daily_sina(symbol="AG0")
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    if end_date is not None:
        df = df.loc[start_date:end_date]
    else:
        df = df.loc[start_date:]
    return df["close"].rename("SHFE_silver")


def calc_trend_indicators(price: pd.Series) -> pd.DataFrame:
    """
    计算 MA20/MA60 + MACD 指标，并给出 trend_state
    trend_state:
        +1 上升趋势（允许做多）
         0 震荡/信号不一致（建议空仓）
        -1 下降趋势（如果以后想做空再用）
    """
    df = price.to_frame(name="close").copy()

    # 均线
    df["MA_short"] = df["close"].rolling(MA_SHORT).mean()
    df["MA_long"] = df["close"].rolling(MA_LONG).mean()

    # MACD
    ema12 = df["close"].ewm(span=12, adjust=False).mean()
    ema26 = df["close"].ewm(span=26, adjust=False).mean()
    df["DIF"] = ema12 - ema26
    df["DEA"] = df["DIF"].ewm(span=9, adjust=False).mean()
    df["HIST"] = df["DIF"] - df["DEA"]

    # 趋势状态
    cond_up = (
        (df["MA_short"] > df["MA_long"]) &
        (df["close"] > df["MA_short"]) &
        (df["DIF"] > 0) &
        (df["HIST"] > 0)
    )

    cond_down = (
        (df["MA_short"] < df["MA_long"]) &
        (df["close"] < df["MA_short"]) &
        (df["DIF"] < 0) &
        (df["HIST"] < 0)
    )

    df["trend_state"] = 0
    df.loc[cond_up, "trend_state"] = 1
    df.loc[cond_down, "trend_state"] = -1

    return df


def simple_entry_condition(trend_df: pd.DataFrame) -> pd.Series:
    """
    一个简单的“开多信号示例”（你可以替换成自己的 ML 信号）：
    - 仅在 trend_state == 1 时考虑做多
    - 且当天收盘价突破最近 10 日高点
    """
    df = trend_df.copy()
    recent_high = df["close"].rolling(10).max()
    buy_signal = (df["trend_state"] == 1) & (df["close"] > recent_high.shift(1))
    return buy_signal.astype(int)  # 1=开多信号, 0=无信号


def backtest_trend_with_pyramiding(trend_df: pd.DataFrame,
                                   entry_signal: pd.Series):
    """
    基于趋势 + 简单开仓 + 趋势加仓 + 移动止损的回测
    只做多，不做空。
    """
    df = trend_df.copy()
    df["signal_open"] = entry_signal

    position = 0          # 当前持仓手数
    entry_price = 0.0     # 首次开仓价
    highest_price = 0.0   # 持仓期间最高价
    added_levels = 0      # 已加仓级数（0,1,2,...）

    daily_ret = []        # 记录每日策略收益（按资金 1 元基准）
    pos_list = []         # 每日持仓手数

    last_close = None

    for dt_idx, row in df.iterrows():
        close = row["close"]
        trend_state = row["trend_state"]
        open_sig = row["signal_open"] > 0

        # 1）如果无持仓，且当天满足开多信号 → 开 BASE_LOT
        if position == 0:
            if open_sig and trend_state == 1:
                position = BASE_LOT
                entry_price = close
                highest_price = close
                added_levels = 0
                daily_ret.append(0.0)  # 当天开仓，不计收益
                pos_list.append(position)
                last_close = close
                continue
            else:
                # 无仓空观望
                daily_ret.append(0.0)
                pos_list.append(0)
                last_close = close
                continue

        # 2）有持仓：先更新最高价、移动止损逻辑
        highest_price = max(highest_price, close)
        stop_price = highest_price - TRAIL_STEP

        exit_today = False

        # 移动止损触发 → 平仓
        if close < stop_price:
            # 按昨收 - 今收 近似计算，当天收益
            pnl_per_lot = (close - last_close) if last_close is not None else 0.0
            daily_ret.append(pnl_per_lot * position)
            pos_list.append(0)
            # 清空持仓
            position = 0
            entry_price = 0.0
            highest_price = 0.0
            added_levels = 0
            last_close = close
            continue

        # 3）趋势反转（trend_state != 1）→ 平仓
        if trend_state != 1:
            pnl_per_lot = (close - last_close) if last_close is not None else 0.0
            daily_ret.append(pnl_per_lot * position)
            pos_list.append(0)
            position = 0
            entry_price = 0.0
            highest_price = 0.0
            added_levels = 0
            last_close = close
            continue

        # 4）趋势仍然向上 → 考虑加仓
        if position > 0 and position < MAX_LOT:
            # 当前价相对于 entry_price 已经涨了多少
            move = close - entry_price
            # 理论上最多应该加几级
            should_levels = int(move // ADD_STEP)
            if should_levels > added_levels:
                # 可以加仓（只加到 MAX_LOT）
                add_lots = min(MAX_LOT - position, should_levels - added_levels)
                position += add_lots
                added_levels += add_lots

        # 5）正常持仓日：当天收益 = 昨收到今收的价差 * 手数
        pnl_per_lot = (close - last_close) if last_close is not None else 0.0
        daily_ret.append(pnl_per_lot * position)
        pos_list.append(position)
        last_close = close

    # 收益序列 → 净值曲线
    ret_series = pd.Series(daily_ret, index=df.index)
    equity = (1 + ret_series / 10000.0).cumprod()  # 假设 1 手 = 1 万名义资金

    df["pos"] = pos_list
    df["strategy_equity"] = equity

    return df, ret_series, equity


def main():
    print("=== 加载 AG0 日线数据 ===")
    price = get_shfe_silver(START_DATE, END_DATE)

    print("=== 计算趋势指标 ===")
    trend_df = calc_trend_indicators(price)

    print("趋势状态样例：")
    print(trend_df[["close", "MA_short", "MA_long", "DIF", "HIST", "trend_state"]].tail())

    print("=== 生成简单开仓信号（示例） ===")
    entry_sig = simple_entry_condition(trend_df)

    print("=== 回测趋势 + 加仓策略 ===")
    bt_df, ret_series, equity = backtest_trend_with_pyramiding(trend_df, entry_sig)

    print("\n回测结果（示意）：")
    print(f"总交易天数: {len(bt_df)}")
    print(f"策略最终净值: {equity.iloc[-1]:.3f}")

    # 简单画图
    plt.figure(figsize=(10, 5))
    plt.plot(equity, label="Trend + Pyramiding Strategy")
    plt.title("AG0 趋势过滤 + 加仓 策略净值示意")
    plt.legend()
    plt.tight_layout()
    plt.show()


if __name__ == "__main__":
    main()
