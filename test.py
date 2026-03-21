# -*- coding: utf-8 -*-
"""
沪银 (AG0) - 美元指数 (DXY) - 伦敦银 (XAG)
三者相关性分析 + 可视化

功能：
1）获取三者日线价格，计算日对数收益
2）整体 Pearson & Spearman 相关性
3）滚动 Pearson 相关性曲线（多窗口）
4）三者相关性的热力图
5）把时间等分为若干段，做“相关性稳定性”分析
"""

import akshare as ak
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib
matplotlib.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Arial Unicode MS"]  # 挑一个你机器上有的
matplotlib.rcParams["axes.unicode_minus"] = False  # 让负号正常显示
from matplotlib.font_manager import FontProperties
ch_font = FontProperties(fname=r"C:\Windows\Fonts\msyh.ttc")
# ---------------- 配置区 ----------------
START_DATE = "2015-01-01"
END_DATE   = "2025-11-27"

LONDON_SILVER_SYMBOL = "XAG"        # 你已经确认过的伦敦银 symbol
ROLLING_WINDOWS = [30, 60, 120]     # 滚动窗口长度（单位：交易日）
N_SEGMENTS = 4                      # 稳定性分析：时间等分成几段

# ---------------- 数据获取 ----------------

def get_shfe_silver(start_date: str, end_date: str) -> pd.Series:
    """沪银主连 AG0 日线收盘价"""
    df = ak.futures_zh_daily_sina(symbol="AG0")
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    df = df.loc[start_date:end_date]
    return df["close"].rename("SHFE_silver")


def get_dxy(start_date: str, end_date: str) -> pd.Series:
    """
    美元指数历史日线价格
    使用东财接口 index_global_hist_em(symbol="美元指数")
    自动从列名中识别价格列
    """
    dxy_df = ak.index_global_hist_em(symbol="美元指数")

    # 打印列名方便调试
    print("DXY columns:", dxy_df.columns.tolist())

    dxy_df["date"] = pd.to_datetime(dxy_df["日期"])
    dxy_df = dxy_df.set_index("date").sort_index()
    dxy_df = dxy_df.loc[start_date:end_date]

    candidate_price_cols = ["收盘", "最新价", "close", "Close", "价格"]
    price_col = None
    for col in candidate_price_cols:
        if col in dxy_df.columns:
            price_col = col
            break

    if price_col is None:
        raise KeyError(f"在 DXY 数据中找不到价格列，现有列名: {dxy_df.columns.tolist()}")

    print(f"使用美元指数价格列: {price_col}")
    return dxy_df[price_col].astype(float).rename("DXY")


def get_london_silver(start_date: str, end_date: str, symbol: str) -> pd.Series:
    """伦敦银外盘期货日线收盘价"""
    raw = ak.futures_foreign_hist(symbol=symbol)

    if isinstance(raw, list):
        df = pd.DataFrame(raw)
    else:
        df = raw

    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    df = df.loc[start_date:end_date]
    return df["close"].rename("London_silver")


def build_price_and_return_df(start_date: str, end_date: str,
                              london_symbol: str):
    """组装价格 & 日对数收益率"""
    shfe   = get_shfe_silver(start_date, end_date)
    dxy    = get_dxy(start_date, end_date)
    london = get_london_silver(start_date, end_date, symbol=london_symbol)

    prices = pd.concat([shfe, dxy, london], axis=1).dropna()
    rets   = np.log(prices / prices.shift(1)).dropna()
    return prices, rets


# ---------------- 可视化函数 ----------------

def plot_rolling_corr(rets: pd.DataFrame, windows: list[int]):
    """
    画滚动 Pearson 相关性曲线：
    - 沪银 vs 伦敦银
    - 沪银 vs 美指
    - 美指 vs 伦敦银
    每个窗口单独一张图，方便看结构变化
    """
    for win in windows:
        roll_shfe_london = (
            rets["SHFE_silver"]
            .rolling(win)
            .corr(rets["London_silver"])
        )
        roll_shfe_dxy = (
            rets["SHFE_silver"]
            .rolling(win)
            .corr(rets["DXY"])
        )
        roll_dxy_london = (
            rets["DXY"]
            .rolling(win)
            .corr(rets["London_silver"])
        )

        plt.figure(figsize=(12, 6))
        plt.plot(roll_shfe_london, label="沪银 vs 伦敦银")
        plt.plot(roll_shfe_dxy,   label="沪银 vs 美指")
        plt.plot(roll_dxy_london, label="美指 vs 伦敦银")
        plt.axhline(0, linestyle="--")
        plt.title(f"滚动相关性（窗口 = {win} 日，Pearson）")
        plt.xlabel("日期")
        plt.ylabel("相关系数")
        plt.legend()
        plt.tight_layout()
        plt.show()


def plot_corr_heatmap(rets: pd.DataFrame):
    """
    画三者整体 Pearson 相关性的热力图
    """
    corr = rets.corr(method="pearson")

    plt.figure(figsize=(6, 5))
    im = plt.imshow(corr.values, vmin=-1, vmax=1, cmap="coolwarm")
    plt.colorbar(im, fraction=0.046, pad=0.04)

    labels = corr.columns.tolist()
    plt.xticks(range(len(labels)), labels, rotation=45)
    plt.yticks(range(len(labels)), labels)

    # 在格子里标数值
    for i in range(len(labels)):
        for j in range(len(labels)):
            val = corr.values[i, j]
            plt.text(j, i, f"{val:.2f}",
                     ha="center", va="center", color="black")

    plt.title("三者 Pearson 相关性热力图")
    plt.tight_layout()
    plt.show()


def analyze_stability(rets: pd.DataFrame, n_segments: int = 4):
    """
    把时间等分成 n_segments 段，比较每一段里的相关性，
    看“相关性是不是随时间结构性变化很大”。
    """
    idx = np.arange(len(rets))
    segments = np.array_split(idx, n_segments)

    records = []
    for i, seg in enumerate(segments, start=1):
        seg_rets = rets.iloc[seg]
        start_date = seg_rets.index[0].strftime("%Y-%m-%d")
        end_date   = seg_rets.index[-1].strftime("%Y-%m-%d")

        corr = seg_rets.corr(method="pearson")

        records.append({
            "段": f"第{i}段",
            "起止日期": f"{start_date} ~ {end_date}",
            "沪银 vs 美指":   corr.loc["SHFE_silver", "DXY"],
            "沪银 vs 伦敦银": corr.loc["SHFE_silver", "London_silver"],
            "美指 vs 伦敦银": corr.loc["DXY", "London_silver"],
        })

    stability_df = pd.DataFrame(records)
    print("\n====== 相关性稳定性分析（按时间等分）======")
    print(stability_df.to_string(index=False))
    return stability_df


# ---------------- 主流程 ----------------

def main():
    print("=== 开始计算三者相关性 ===")
    print(f"时间区间: {START_DATE} ~ {END_DATE}")
    print(f"伦敦银 symbol: {LONDON_SILVER_SYMBOL}")

    prices, rets = build_price_and_return_df(
        START_DATE, END_DATE, london_symbol=LONDON_SILVER_SYMBOL
    )

    print("\n【收盘价样例】")
    print(prices.tail())

    print("\n【日对数收益率样例】")
    print(rets.tail())

    corr_pearson  = rets.corr(method="pearson")
    corr_spearman = rets.corr(method="spearman")

    print("\n====== 皮尔逊相关性 (Pearson) ======")
    print(corr_pearson)

    print("\n====== 斯皮尔曼相关性 (Spearman) ======")
    print(corr_spearman)

    print("\n👉 重点相关（基于日收益率 / Pearson）：")
    print(f"沪银 vs 美指:   {corr_pearson.loc['SHFE_silver', 'DXY']:.4f}")
    print(f"沪银 vs 伦敦银: {corr_pearson.loc['SHFE_silver', 'London_silver']:.4f}")
    print(f"美指 vs 伦敦银: {corr_pearson.loc['DXY', 'London_silver']:.4f}")

    # 1）热力图
    plot_corr_heatmap(rets)

    # 2）滚动相关性曲线
    plot_rolling_corr(rets, ROLLING_WINDOWS)

    # 3）相关性稳定性分析
    analyze_stability(rets, N_SEGMENTS)


if __name__ == "__main__":
    main()
