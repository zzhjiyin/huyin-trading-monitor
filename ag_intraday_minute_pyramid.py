# -*- coding: utf-8 -*-
"""
AG 主力 1 分钟线：日内趋势跟随 + 仓位阶梯加仓示例

步骤：
1）取 AG0 1 分钟数据
2）只交易指定交易日 TRADE_DATE 内的分钟K
3）使用简单趋势过滤（1min MA 快慢线 + 上升）决定是否允许做多
4）在允许做多的前提下：
    - 首次满足条件开 1 手
    - 每上涨 ADD_STEP 点加 1 手，最多 MAX_LOT 手
    - 跌破移动止损 TRAIL_STEP 点全部平仓
5）输出每分钟的持仓手数，并计算日内盈亏曲线
"""

import akshare as ak
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import datetime as dt
import matplotlib
import matplotlib.dates as mdates
matplotlib.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Arial Unicode MS"]  # 挑一个你机器上有的
matplotlib.rcParams["axes.unicode_minus"] = False  # 让负号正常显示
from matplotlib.font_manager import FontProperties 
import json
import os

SIGNAL_CONFIG_PATH = r"E:\沪银\ag_signal_config.json"
DAILY_EQUITY_PATH = r"E:\沪银\月结单\日结单_资金曲线_daily_equity.xlsx"
# ======== 配置区 ========
def load_daily_signal():
    """
    从 silver_predict_v2 生成的 json 中读取：
    - trade_date: 分钟回测/实盘使用的交易日
    - bias_direction: 'long' / 'flat'
    返回: trade_date_str, bias_direction, allow_long_from_daily, raw_cfg
    """
    if not os.path.exists(SIGNAL_CONFIG_PATH):
        print(f"⚠ 未找到日线信号配置：{SIGNAL_CONFIG_PATH}，请先跑 silver_predict_v2.py")
        return None, "flat", False, {}

    try:
        with open(SIGNAL_CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        trade_date = cfg.get("trade_date")
        bias_direction = cfg.get("bias_direction", "flat")
        allow_long = (bias_direction == "long")
        print(f"📥 已加载日线信号配置：trade_date={trade_date}, bias_direction={bias_direction}")
        return trade_date, bias_direction, allow_long, cfg
    except Exception as e:
        print(f"⚠ 读取日线信号配置失败：{e}")
        return None, "flat", False, {}

# ---- 从日线模型读取交易日 & 方向 ----
TRADE_DATE, BIAS_DIRECTION, ALLOW_LONG_DAILY, DAILY_CFG = load_daily_signal()

# 如果读取失败，给个兜底值（避免脚本直接挂）
if TRADE_DATE is None:
    TRADE_DATE = dt.date.today().strftime("%Y-%m-%d")
    BIAS_DIRECTION = "flat"
    ALLOW_LONG_DAILY = False



# 分钟级策略参数
MA_FAST = 20        # 1min 快线
MA_SLOW = 60        # 1min 慢线
ADD_STEP = 30       # 每上涨 30 点加一次仓（你自己调）
TRAIL_STEP = 40     # 回撤 40 点止盈    
OPEN_FILTER = 5     # 开仓时，close 要高于最近 N 根高点（防假突破）

from datetime import time

ALLOWED_TIME_WINDOWS = [
    ("21:05", "23:00"),
    ("09:05", "10:30"),
    ("13:30", "14:50"),
]

def _str_to_time(s: str) -> time:
    hh, mm = s.split(":")
    return time(int(hh), int(mm))


ALLOWED_WINDOWS_PARSED = [
    (_str_to_time(s), _str_to_time(e)) for s, e in ALLOWED_TIME_WINDOWS
]

def is_in_allowed_time(dt_ts) -> bool:
    """
    判断当前分钟是否在允许开仓的时间段内。
    dt_ts：DatetimeIndex 的时间戳
    """
    t = dt_ts.time()
    for start, end in ALLOWED_WINDOWS_PARSED:
        if start <= t <= end:
            return True
    return False
RISK_PROFILE_PATH = r"E:\沪银\月结单\risk_profile.json"

def load_start_equity_from_daily(trade_date_str: str):
    """
    从 parse_trade_reports.py 导出的日级资金曲线中，
    计算某个交易日：
        - start_equity: 日初资金（前一日 Equity）
        - target_equity: 日末资金（当日 Equity）
        - net_pl_day: 当日净盈亏
    找不到就返回 (None, None, None)
    """
    if not os.path.exists(DAILY_EQUITY_PATH):
        print(f"⚠ 找不到日级资金曲线文件：{DAILY_EQUITY_PATH}，仍使用归一化资金曲线。")
        return None, None, None

    df = pd.read_excel(DAILY_EQUITY_PATH)
    if "TradeDate" not in df.columns:
        print("⚠ 日级资金曲线缺少 TradeDate 列，无法对齐。")
        return None, None, None

    df["TradeDate"] = pd.to_datetime(df["TradeDate"]).dt.date
    df = df.sort_values("TradeDate").reset_index(drop=True)

    td = pd.to_datetime(trade_date_str).date()
    mask_today = df["TradeDate"] == td
    if not mask_today.any():
        print(f"⚠ 日级资金曲线里没有 {td} 这一天的数据，仍使用归一化资金曲线。")
        return None, None, None

    idx_today = df.index[mask_today][0]
    row_today = df.loc[idx_today]

    # 当日净盈亏、期末权益
    net_pl_day = float(row_today.get("NetPL_day", 0.0))
    target_equity = float(row_today.get("Equity", float("nan")))

    # 日初权益 = 前一日期末权益；如果是第一天，就用 “期末 - 当日净盈亏” 反推
    if idx_today > 0:
        start_equity = float(df.loc[idx_today - 1, "Equity"])
    else:
        start_equity = target_equity - net_pl_day

    print(
        f"📈 资金曲线联动：{td} 日初资金 ≈ {start_equity:.2f}，"
        f"报表日末资金 {target_equity:.2f}，当日净盈亏 {net_pl_day:.2f}"
    )
    return start_equity, target_equity, net_pl_day

def load_risk_profile():
    if not os.path.exists(RISK_PROFILE_PATH):
        print("⚠ 未找到 risk_profile.json，使用默认资金&仓位参数。")
        return {
            "last_equity": 200000,
            "daily_loss_limit_suggest": 4000,
            "max_lot_suggest": 3,
        }
    try:
        with open(RISK_PROFILE_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        return cfg
    except Exception as e:
        print(f"⚠ 读取 risk_profile.json 失败：{e}")
        return {
            "last_equity": 200000,
            "daily_loss_limit_suggest": 4000,
            "max_lot_suggest": 3,
        }

RISK_CFG = load_risk_profile()
ACCOUNT_EQUITY = RISK_CFG["last_equity"]
DAILY_LOSS_LIMIT = RISK_CFG["daily_loss_limit_suggest"]
TARGET_LOT = int(RISK_CFG["max_lot_suggest"])

def get_ag_minute_data() -> pd.DataFrame:
    """
    获取 AG 主力 1 分钟数据（兼容不同 akshare 返回格式）
    """
    try:
        df = ak.futures_zh_minute_sina(symbol="AG0", period="1")
    except Exception as e:
        raise RuntimeError(f"分钟数据接口报错：{e}")

    # ---- 兼容多种列名 ----
    # 时间列
    time_cols = ["datetime", "time", "date"]
    dt_col = None
    for c in time_cols:
        if c in df.columns:
            dt_col = c
            break

    if dt_col is None:
        raise ValueError(f"无法识别分钟数据时间列，返回列为：{df.columns.tolist()}")

    df["datetime"] = pd.to_datetime(df[dt_col])
    df = df.set_index("datetime").sort_index()

    # 标准化列名
    rename_map = {
        "open": "open",
        "high": "high",
        "low": "low",
        "close": "close",
        "volume": "volume",
        "num": "volume",      # 有些版本用 num
        "trade": "volume",    # 少数版本 trade 成交量
    }

    new_cols = {}
    for c in df.columns:
        lc = c.lower()
        if lc in rename_map:
            new_cols[c] = rename_map[lc]

    df = df.rename(columns=new_cols)

    # 只保留核心字段
    keep_cols = ["open", "high", "low", "close", "volume"]
    exist_cols = [c for c in keep_cols if c in df.columns]
    df = df[exist_cols]

    # ---- 只保留指定 TRADE_DATE 的分钟线 ----
    trade_date = pd.to_datetime(TRADE_DATE).date()
    df = df[df.index.date == trade_date]

    return df


def calc_minute_trend(df: pd.DataFrame) -> pd.DataFrame:
    """
    在 1 分钟线上计算更精细的趋势指标：
    - ma_fast / ma_slow：短期趋势
    - MACD 1min + 5min
    - 顶背离过滤（bear_div_1m / bear_div_5m）
    - 成交量放大过滤（vol_break）
    """
    out = df.copy()

    # ===== 1）1min 均线趋势 =====
    out["ma_fast"] = out["close"].rolling(MA_FAST).mean()
    out["ma_slow"] = out["close"].rolling(MA_SLOW).mean()

    cond_up = (out["ma_fast"] > out["ma_slow"]) & (out["close"] > out["ma_fast"])
    out["trend_up"] = cond_up.astype(int)  # 1=趋势向上, 0=非趋势

    # ===== 2）1min MACD =====
    ema12_1m = out["close"].ewm(span=12, adjust=False).mean()
    ema26_1m = out["close"].ewm(span=26, adjust=False).mean()
    out["DIF_1m"] = ema12_1m - ema26_1m
    out["DEA_1m"] = out["DIF_1m"].ewm(span=9, adjust=False).mean()
    out["HIST_1m"] = out["DIF_1m"] - out["DEA_1m"]

    # 1min 顶背离近似：最近 20 根价格创新高，但 MACD 柱子没创新高
    win_div = 20
    out["price_high_20"] = out["close"].rolling(win_div).max()
    out["hist_high_20"] = out["HIST_1m"].rolling(win_div).max()

    out["price_high_20_prev"] = out["price_high_20"].shift(win_div)
    out["hist_high_20_prev"] = out["hist_high_20"].shift(win_div)

    bear_div_1m = (
        (out["price_high_20_prev"].notna()) &
        (out["price_high_20"] >= out["price_high_20_prev"] * 0.999) &  # 价格至少不比之前低
        (out["hist_high_20"] < out["hist_high_20_prev"])              # MACD 柱子反而变弱
    )
    out["bear_div_1m"] = bear_div_1m.astype(int)

    # ===== 3）5min MACD + 顶背离近似 =====
    # 用收盘价重采样成 5 分钟 K
    close_5m = out["close"].resample("5min").last().dropna()
    ema12_5m = close_5m.ewm(span=12, adjust=False).mean()
    ema26_5m = close_5m.ewm(span=26, adjust=False).mean()
    dif_5m = ema12_5m - ema26_5m
    dea_5m = dif_5m.ewm(span=9, adjust=False).mean()
    hist_5m = dif_5m - dea_5m

    df_5m = pd.DataFrame({
        "close_5m": close_5m,
        "HIST_5m": hist_5m,
    })

    df_5m["price_high_20"] = df_5m["close_5m"].rolling(win_div).max()
    df_5m["hist_high_20"] = df_5m["HIST_5m"].rolling(win_div).max()
    df_5m["price_high_20_prev"] = df_5m["price_high_20"].shift(win_div)
    df_5m["hist_high_20_prev"] = df_5m["hist_high_20"].shift(win_div)

    bear_div_5m = (
        (df_5m["price_high_20_prev"].notna()) &
        (df_5m["price_high_20"] >= df_5m["price_high_20_prev"] * 0.999) &
        (df_5m["hist_high_20"] < df_5m["hist_high_20_prev"])
    )
    df_5m["bear_div_5m"] = bear_div_5m.astype(int)

    # 把 5min 的结果映射回 1min 时间轴（向前填充）
    bear_div_5m_1m = df_5m["bear_div_5m"].reindex(out.index, method="ffill")
    out["bear_div_5m"] = bear_div_5m_1m.fillna(0).astype(int)

    # ===== 4）成交量放大过滤 =====
    vol_win = 30
    vol_mult = 1.5  # 可调
    out["vol_ma"] = out["volume"].rolling(vol_win).mean()
    out["vol_break"] = (out["volume"] > out["vol_ma"] * vol_mult).astype(int)
    # === MACD（12,26,9）——如果以后要画 MACD 再用
    ema12 = out["close"].ewm(span=12, adjust=False).mean()
    ema26 = out["close"].ewm(span=26, adjust=False).mean()
    out["macd_dif"] = ema12 - ema26
    out["macd_dea"] = out["macd_dif"].ewm(span=9, adjust=False).mean()
    out["macd_hist"] = out["macd_dif"] - out["macd_dea"]

    return out


def backtest_intraday(
    df: pd.DataFrame,
    allow_long: bool = True,
    start_equity: float | None = None,
) -> pd.DataFrame:
    """
    日内回测：只做多
    - 整体过滤：BIAS_DIRECTION != 'long' 或 allow_long=False → 本日不做多
    - 分钟级：
        * 无持仓时：时间段过滤 + 趋势过滤 + MACD 顶背离过滤 + 放量过滤 + 价格突破
        * 有持仓时：浮盈加仓（不超过 TARGET_LOT）、移动止盈、趋势失效平仓
    ⚠ 关键设计：每一根 K 都会 append 一次 pnl、pos，保证长度与 df.index 完全相同
    """
    # 整体层面：日线 / 外盘 不允许做多，直接空跑
    if (BIAS_DIRECTION != "long") or (not allow_long):
        df = df.copy()
        df["pos"] = 0
        df["pnl"] = 0.0
        df["equity_norm"] = 1.0   # 归一化保持 1.0，不交易
        
        # ---- 使用真实资金 ----
        if start_equity is not None:
            df["equity"] = float(start_equity)
        else:
            df["equity"] = 1.0

        print("\n⚠ 日线/外盘信号不支持多头，本日不进行多头交易。")
        return df


    df = df.copy()

    highest_since_entry = 0.0
    entry_price = 0.0
    base_price = 0.0
    position = 0           # 当前持仓手数
    added_level = 0        # 已加仓级数
    last_close = None

    pnl_list = []
    pos_list = []

    for ts, row in df.iterrows():
        close = row["close"]
        trend_up = row.get("trend_up", 0)
        bear_div_1m = row.get("bear_div_1m", 0)
        bear_div_5m = row.get("bear_div_5m", 0)
        vol_break   = row.get("vol_break", 0)

        pnl = 0.0  # 默认当前这一分钟收益为 0

        # ========== 有持仓状态 ==========
        if position > 0:
            # 更新最高价
            highest_since_entry = max(highest_since_entry, close)
            stop_price = highest_since_entry - TRAIL_STEP

            # 1）移动止损：从最高价回撤 >= TRAIL_STEP → 全平
            if close <= stop_price:
                if last_close is not None:
                    pnl = (close - last_close) * position
                position = 0
                entry_price = 0.0
                base_price = 0.0
                added_level = 0

            # 2）趋势失效：不再 trend_up → 全平
            elif trend_up == 0:
                if last_close is not None:
                    pnl = (close - last_close) * position
                position = 0
                entry_price = 0.0
                base_price = 0.0
                added_level = 0

            # 3）趋势仍在 → 正常持仓 & 考虑加仓
            else:
                # 正常持仓收益（昨收到今收）
                if last_close is not None:
                    pnl = (close - last_close) * position

                # 浮盈加仓：从 base_price 开始，每 ADD_STEP 点加一手
                move = close - base_price
                should_level = int(move // ADD_STEP)
                if should_level > added_level and position < TARGET_LOT:
                    add_lots = min(should_level - added_level, TARGET_LOT - position)
                    position += add_lots
                    added_level += add_lots

        # ========== 无持仓状态 ==========
        else:
            # 无持仓时，不计算 pnl（保持 0.0）

            # 时间过滤：不在允许开仓时间段，直接空仓观望
            if not is_in_allowed_time(ts):
                # 什么都不做，保持 position=0, pnl=0
                pass
            else:
                # 价格突破 + 各种过滤
                # 注意：tail(OPEN_FILTER+1)[:-1] 避免用当前 K 计算 recent_high
                recent_high = df.loc[:ts, "high"].tail(OPEN_FILTER + 1)[:-1].max()

                allow_trend = (trend_up == 1)
                allow_macd  = (bear_div_1m == 0) and (bear_div_5m == 0)
                allow_vol   = (vol_break == 1)
                allow_price = (close > recent_high)

                if allow_trend and allow_macd and allow_vol and allow_price:
                    # 开 1 手
                    position = 1
                    entry_price = close
                    base_price = close
                    highest_since_entry = close
                    added_level = 0
                    # 当分钟开仓，不计 pnl（依旧为 0.0）

        # === 每一根 K 都要记录 pnl & pos ===
        pnl_list.append(pnl)
        pos_list.append(position)
        last_close = close

    # ========== 构建回测结果 ==========
    df["pos"] = pos_list
    df["pnl"] = pnl_list

    # 先算“相对收益曲线”（从 1 起步）
    ret = df["pnl"] / 10000.0          # 这里仍然是“每 1 点 = 1/10000 资金”，你可以以后再精调
    rel_equity = (1 + ret).cumprod()   # 归一化资金曲线，从 1.0 起

    if start_equity is None:
        # 没有真实资金，就保持归一化：1 → 1.01 → ...
        equity = rel_equity
    else:
        # 把归一化曲线映射到真实金额：start_equity * relative_equity
        equity = start_equity * rel_equity

    df["equity_norm"] = rel_equity   # 保存归一化曲线，方便以后做对比
    df["equity"] = equity
    return df


def plot_trend_signals(trend_df: pd.DataFrame, bt_df: pd.DataFrame, trade_date: str):
    """
    B 版：只画 2 个子图
    1）价格 + MA20/60 + 开仓/平仓信号
    2）成交量 + 趋势过滤（trend_up）+ 放量突破（vol_break）
    """
    if trend_df.empty:
        print("⚠ 趋势数据为空，无法绘制趋势图。")
        return

    df = trend_df.copy()

    # 如果回测 df 索引和趋势 df 不完全对齐，则对齐一下
    if bt_df is not None and not bt_df.empty:
        df = df.reindex(bt_df.index).dropna(how="all")

    fig, (ax_price, ax_vol) = plt.subplots(
        2, 1, sharex=True, figsize=(12, 8)
    )

    # ===== 1）价格 + MA20/60 + 开平仓标记 =====
    ax_price.plot(df.index, df["close"], label="收盘价", linewidth=1.4)
    ax_price.plot(df.index, df["ma_fast"], label="MA20", linewidth=1.0)
    ax_price.plot(df.index, df["ma_slow"], label="MA60", linewidth=1.0)

    # 从 bt_df 中识别开仓 / 平仓
    if bt_df is not None and not bt_df.empty and "pos" in bt_df.columns:
        pos_change = bt_df["pos"].diff().fillna(bt_df["pos"])
        open_mask = pos_change > 0
        close_mask = pos_change < 0

        open_idx = bt_df.index[open_mask]
        close_idx = bt_df.index[close_mask]

        if len(open_idx) > 0:
            ax_price.scatter(
                open_idx,
                df.loc[open_idx, "close"],
                marker="^",
                color="green",
                s=60,
                label="开仓多单",
                zorder=5,
            )
        if len(close_idx) > 0:
            ax_price.scatter(
                close_idx,
                df.loc[close_idx, "close"],
                marker="v",
                color="red",
                s=60,
                label="平仓",
                zorder=5,
            )

    ax_price.set_ylabel("价格", fontsize=11)
    ax_price.set_title(f"沪银主力 AG0 分钟级趋势与信号（{trade_date}）", fontsize=13)
    ax_price.grid(True, axis="y", linestyle="--", alpha=0.4)
    ax_price.legend(loc="upper left", fontsize=9)

    # ===== 2）成交量 + 趋势过滤 + 放量突破 =====
    if "volume" in df.columns:
        ax_vol.bar(df.index, df["volume"], label="成交量", alpha=0.4)

        # 趋势过滤通过（多头）
        if "trend_up" in df.columns:
            tu = df["trend_up"] == 1
            ax_vol.plot(
                df.index[tu],
                df.loc[tu, "volume"],
                ".",
                color="orange",
                label="趋势过滤通过（多头）",
            )

        # 成交量突破
        if "vol_break" in df.columns:
            vb = df["vol_break"] == 1
            ax_vol.vlines(
                df.index[vb],
                0,
                df.loc[vb, "volume"],
                color="purple",
                linewidth=0.8,
                label="放量突破",
            )

        ax_vol.set_ylabel("成交量", fontsize=11)
        ax_vol.set_xlabel("时间（分钟）", fontsize=11)
        ax_vol.grid(True, axis="y", linestyle="--", alpha=0.3)
        ax_vol.legend(loc="upper left", fontsize=9)

    # 时间轴格式
    ax_vol.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    fig.autofmt_xdate(rotation=30)
    plt.tight_layout()
    plt.show()


def get_external_bias_for_date(trade_date: str):
    """
    计算指定交易日的外盘共振信号（XAG + DXY）
    返回：
        allow_long: bool 是否允许今日做多
        info: str 文字说明
    """
    td = pd.to_datetime(trade_date).date()
    start_date = td - dt.timedelta(days=10)
    end_date   = td + dt.timedelta(days=1)

    # 注意这里直接用 date 对象做索引
    start = start_date
    end   = end_date

    # 1）XAG（日线）
    try:
        xag_df = ak.futures_foreign_hist(symbol="XAG")
        xag_df["date"] = pd.to_datetime(xag_df["date"]).dt.date
        xag_df = xag_df.set_index("date").sort_index()
        xag_df = xag_df.loc[start:end]
        xag_close = xag_df["close"]
    except Exception as e:
        print(f"⚠ 获取伦敦银失败：{e}")
        xag_close = None

    # 2）DXY（日线）
    try:
        dxy_df = ak.index_global_hist_em(symbol="美元指数")
        dxy_df["date"] = pd.to_datetime(dxy_df["日期"]).dt.date
        dxy_df = dxy_df.set_index("date").sort_index()
        dxy_df = dxy_df.loc[start:end]

        # 价格列兼容
        cand_cols = ["收盘", "最新价", "close", "Close", "价格"]
        price_col = None
        for c in cand_cols:
            if c in dxy_df.columns:
                price_col = c
                break
        if price_col is None:
            raise KeyError(f"DXY 没有价格列: {dxy_df.columns}")
        dxy_close = dxy_df[price_col].astype(float)
    except Exception as e:
        print(f"⚠ 获取美元指数失败：{e}")
        dxy_close = None

    # 如果任一失败，默认不过滤
    if xag_close is None or dxy_close is None:
        return True, "外盘数据缺失，默认允许做多"

    # 找指定交易日的收盘 & 前一日收盘
    try:
        xag_today = xag_close.loc[td]
        xag_prev = xag_close.iloc[xag_close.index.get_loc(td) - 1]
        xag_ret = (xag_today / xag_prev) - 1.0
    except Exception:
        xag_ret = 0.0

    try:
        dxy_today = dxy_close.loc[td]
        dxy_prev = dxy_close.iloc[dxy_close.index.get_loc(td) - 1]
        dxy_ret = (dxy_today / dxy_prev) - 1.0
    except Exception:
        dxy_ret = 0.0

    # 简单的方向判定
    # XAG 涨>0, DXY 跌<0 → 强多共振
    if xag_ret > 0 and dxy_ret < 0:
        info = f"外盘强多共振：XAG涨 {xag_ret:.2%}, DXY跌 {dxy_ret:.2%}"
        return True, info
    # XAG 涨 / DXY 小幅波动 → 中性偏多
    elif xag_ret > 0 and abs(dxy_ret) < 0.003:
        info = f"外盘中性偏多：XAG涨 {xag_ret:.2%}, DXY变动 {dxy_ret:.2%}"
        return True, info
    # 其他情况 → 不建议主动做多
    else:
        info = f"外盘不利多头：XAG {xag_ret:.2%}, DXY {dxy_ret:.2%}"
        return False, info

def main():
    print(f"=== 加载 {TRADE_DATE} AG0 1分钟数据 ===")
    df_min = get_ag_minute_data()
    if df_min.empty:
        print("当日无分钟数据（可能当天未交易或接口限制），请检查 TRADE_DATE。")
        return

    print("数据样例：")
    print(df_min.head())
    
    # 1) 日级资金曲线联动
    start_equity, target_equity, net_pl_day = load_start_equity_from_daily(TRADE_DATE)

    # === 外盘共振信号（XAG + DXY） ===
    allow_long, ext_info = get_external_bias_for_date(TRADE_DATE)
    print("\n=== 外盘共振信号（XAG + DXY） ===")
    print(ext_info)
    print(f"今日外盘允许做多？ → {allow_long}")
    final_allow_long = ALLOW_LONG_DAILY and allow_long

    # === 计算分钟级趋势指标 ===
    print("\n=== 计算分钟级趋势指标 ===")
    trend_df = calc_minute_trend(df_min)

    # === 日内回测：趋势过滤 + 阶梯加仓 ===
    print("\n=== 日内回测：趋势过滤 + 阶梯加仓 ===")
    bt_df = backtest_intraday(
    trend_df,
    allow_long=final_allow_long,
    start_equity=start_equity,   # 传入真实日初资金
)



    print(f"\n日内最后权益：{bt_df['equity'].iloc[-1]:.4f}")
    print(f"日内最大持仓手数：{bt_df['pos'].max()}")

    # 这里是资金曲线 + 仓位图（之前我们已经改成中文版本）
    # 打印一下和日结单资金的对比
    print(f"\n日内最后 equity（分钟策略）：{bt_df['equity'].iloc[-1]:.2f}")
    if target_equity is not None:
        diff = bt_df["equity"].iloc[-1] - target_equity
        print(f"报表日末权益（全账户）：{target_equity:.2f}，差额：{diff:.2f}")
        print("（注意：分钟策略只是账户中的一个子策略，不要求完全相等，这里主要是用真实资金做缩放。）")

    # ===== 1）趋势 + 信号图（B 版）=====
    plot_trend_signals(trend_df, bt_df, TRADE_DATE)

    # ===== 2）资金曲线 + 仓位图（单独一张）=====
    fig, ax1 = plt.subplots(figsize=(12, 6))

    ax1.plot(bt_df.index, bt_df["equity"], label="资金曲线", linewidth=1.6)
    ax1.set_ylabel("资金曲线（元）", fontsize=11)
    ax1.set_xlabel("时间（分钟）", fontsize=11)

    ax1.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    fig.autofmt_xdate(rotation=30)
    ax1.grid(True, axis="y", linestyle="--", alpha=0.4)

    ax2 = ax1.twinx()
    ax2.plot(bt_df.index, bt_df["pos"], label="持仓手数", linestyle="--", linewidth=1.4)
    ax2.set_ylabel("持仓手数（手）", fontsize=11)

    ax1.set_title(f"沪银主力 AG0 日内趋势 + 阶梯加仓回测（{TRADE_DATE}）", fontsize=13)

    lines1, labels1 = ax1.get_legend_handles_labels()
    lines2, labels2 = ax2.get_legend_handles_labels()
    ax1.legend(lines1 + lines2, labels1 + labels2, loc="upper left", fontsize=10)

    plt.tight_layout()
    plt.show()


    # 导出
    out_path = rf"E:\沪银\intrady\AG0_intraday_{TRADE_DATE}.xlsx"
    bt_df.to_excel(out_path)
    print(f"\n✅ 已导出日内明细：{out_path}")




if __name__ == "__main__":
    main()
