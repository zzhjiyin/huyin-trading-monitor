# -*- coding: utf-8 -*-
"""
ag_last10days_seasonality.py

功能：
1) 获取沪银主力 AG0 日线收盘价（AkShare: futures_zh_daily_sina）
2) 统计近 N 年每年最后 K 个交易日（默认 10年、最后10个交易日）
3) 输出：
   - 每年最后K天的日期与收盘价
   - “持有这K个交易日”的涨跌幅（close_last/close_first - 1）
   - 平均持仓涨跌幅、中位数、胜率、最大/最小
4) 画图：
   - 每年的路径（归一化：第1天=1）
   - 平均路径（跨年平均）
"""

import datetime as dt
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import akshare as ak
import matplotlib
import matplotlib.dates as mdates
matplotlib.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Arial Unicode MS"]  # 挑一个你机器上有的
matplotlib.rcParams["axes.unicode_minus"] = False  # 让负号正常显示
from matplotlib.font_manager import FontProperties 

SYMBOL = "AG0"
N_YEARS = 10
K_DAYS = 10

EXPORT_EXCEL = True
OUT_XLSX = "AG0_last10_trading_days_last10y.xlsx"


def get_ag0_daily_close() -> pd.Series:
    """获取 AG0 日线收盘价 Series（DatetimeIndex）"""
    df = ak.futures_zh_daily_sina(symbol=SYMBOL)
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    close = df["close"].astype(float).rename("AG0_close")
    return close


def pick_last_k_trading_days_per_year(close: pd.Series, n_years: int, k_days: int):
    """
    返回：
    - paths_df：每年最后k天的“归一化路径”（index = -k+1..0, columns=year）
    - yearly_detail：每年的明细DataFrame（日期、收盘、相对日）
    - stats_df：每年的持仓K天涨跌幅等
    """
    s = close.dropna().copy()
    s.index = pd.to_datetime(s.index)
    s = s.sort_index()

    last_year = int(s.index[-1].year)
    years = list(range(last_year - n_years + 1, last_year + 1))

    # 相对交易日：-9..0（0=该年最后一个交易日）
    rel_index = np.arange(-k_days + 1, 1)

    paths = {}
    yearly_detail = {}
    stats_rows = []

    for y in years:
        sy = s[s.index.year == y]
        if len(sy) < k_days:
            continue

        last_k = sy.tail(k_days).copy()
        last_k = last_k.to_frame("close")
        last_k["year"] = y
        last_k["rel_day"] = rel_index  # 与 last_k 的行数匹配

        # 归一化路径（第一天=1）
        norm_path = last_k["close"].values / last_k["close"].iloc[0]
        paths[str(y)] = pd.Series(norm_path, index=rel_index)

        # 持仓K天涨跌幅：最后一天 / 第一天 - 1
        hold_ret = (last_k["close"].iloc[-1] / last_k["close"].iloc[0]) - 1.0

        stats_rows.append({
            "year": y,
            "first_date": last_k.index[0].date().isoformat(),
            "last_date": last_k.index[-1].date().isoformat(),
            "first_close": float(last_k["close"].iloc[0]),
            "last_close": float(last_k["close"].iloc[-1]),
            "hold_return": float(hold_ret),
        })

        yearly_detail[str(y)] = last_k.reset_index().rename(columns={"date": "trade_date"})

    if not paths:
        raise RuntimeError("没有足够数据生成近10年每年最后10个交易日（请检查数据源是否覆盖）。")

    paths_df = pd.DataFrame(paths).sort_index()
    stats_df = pd.DataFrame(stats_rows).sort_values("year").reset_index(drop=True)

    return paths_df, yearly_detail, stats_df


def summarize_hold_returns(stats_df: pd.DataFrame) -> dict:
    r = stats_df["hold_return"].dropna()
    if r.empty:
        return {}

    summary = {
        "years_count": int(len(r)),
        "avg_hold_return": float(r.mean()),
        "median_hold_return": float(r.median()),
        "win_rate": float((r > 0).mean()),
        "max_hold_return": float(r.max()),
        "min_hold_return": float(r.min()),
        "std_hold_return": float(r.std(ddof=1)) if len(r) >= 2 else float("nan"),
    }
    return summary


def plot_paths(paths_df: pd.DataFrame, stats_summary: dict, k_days: int):
    plt.figure(figsize=(12, 6))

    # 每年路径
    for col in paths_df.columns:
        plt.plot(paths_df.index, paths_df[col], linewidth=1, alpha=0.6)

    # 平均路径
    mean_path = paths_df.mean(axis=1)
    plt.plot(mean_path.index, mean_path.values, linewidth=2.5, label="平均路径（跨年均值）")

    plt.axvline(0, linewidth=1)
    plt.grid(True, alpha=0.3)
    plt.xlabel("相对交易日（0=该年最后一个交易日）")
    plt.ylabel("归一化收盘价（第1天=1.0）")

    if stats_summary:
        title = (
            f"AG0 近{stats_summary['years_count']}年：每年最后{k_days}个交易日走势（归一化） | "
            f"平均持仓涨跌幅={stats_summary['avg_hold_return']:.2%} "
            f"胜率={stats_summary['win_rate']:.0%}"
        )
    else:
        title = f"AG0 近10年：每年最后{k_days}个交易日走势（归一化）"

    plt.title(title)
    plt.legend()
    plt.tight_layout()
    plt.show()


def main():
    close = get_ag0_daily_close()

    paths_df, yearly_detail, stats_df = pick_last_k_trading_days_per_year(
        close=close, n_years=N_YEARS, k_days=K_DAYS
    )

    summary = summarize_hold_returns(stats_df)

    # 打印年度持仓收益
    print("\n=== 每年“最后10个交易日持有”涨跌幅（close_last/close_first - 1） ===")
    out = stats_df.copy()
    out["hold_return_pct"] = (out["hold_return"] * 100).round(2)
    print(out[["year", "first_date", "last_date", "first_close", "last_close", "hold_return_pct"]].to_string(index=False))

    # 打印汇总
    print("\n=== 汇总统计 ===")
    if summary:
        for k, v in summary.items():
            if "return" in k or "rate" in k:
                print(f"{k}: {v:.4f} ({v:.2%})" if "return" in k or "rate" in k else f"{k}: {v}")
            else:
                print(f"{k}: {v}")
        print(f"\n平均持仓涨跌幅（最后10个交易日）：{summary['avg_hold_return']:.2%}")
    else:
        print("无有效统计。")

    # 画图（每年路径 + 平均路径）
    plot_paths(paths_df, summary, K_DAYS)

    # 导出 Excel（可选）
    if EXPORT_EXCEL:
        with pd.ExcelWriter(OUT_XLSX, engine="openpyxl") as writer:
            paths_df.to_excel(writer, sheet_name="normalized_paths")
            stats_df.to_excel(writer, sheet_name="hold_returns", index=False)
            # 每年明细单独一个 sheet（不超过31字符限制）
            for y, df in yearly_detail.items():
                sheet = f"Y{y}_detail"
                df.to_excel(writer, sheet_name=sheet, index=False)

        print(f"\n✅ 已导出：{OUT_XLSX}")


if __name__ == "__main__":
    main()