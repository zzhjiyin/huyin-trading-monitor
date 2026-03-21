"""
silver_link_backtest.py

沪银 + 外盘银 + 美元指数 联动策略回测脚本（简易版）

使用方法：
1. 准备 3 个 CSV（UTF-8 编码）：
   - shfe_silver.csv  : 沪银主力或指定合约日线  columns: date, close
   - foreign_silver.csv: 外盘银（COMEX或伦敦银）日线 columns: date, close
   - usd_index.csv    : 美元指数日线           columns: date, close

   例：
   date,close
   2024-01-02,12034
   2024-01-03,12100
   ...

2. 在命令行中（你刚建好的 conda 环境里）运行：
   python silver_link_backtest.py

3. 根据输出的收益指标 + 图形，调参数玩。
"""

import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from dataclasses import dataclass

# ========== 参数区，可以随便改 ==========

# CSV 文件路径（可以改成你自己的路径）
SHFE_PATH = "shfe_silver.csv"
FOREIGN_SILVER_PATH = "foreign_silver.csv"
USD_INDEX_PATH = "usd_index.csv"

# 回测时间范围（留空则用全部数据）
START_DATE = None      # e.g. "2023-01-01"
END_DATE = None        # e.g. "2024-11-01"

# 策略参数
MA_SHORT = 5           # 短期均线
MA_LONG = 20          # 长期均线
USD_MA_SHORT = 5
USD_MA_LONG = 20

# 进出场信号逻辑：
# 条件（默认多头趋势策略）：
# 1) 外盘银 短期均线 > 长期均线 （外盘走强）
# 2) 美元指数 短期均线 < 长期均线 （美元走弱）
# 3) 沪银 当前价 > 沪银长期均线 （本地趋势向上）
#
# 满足则持有满仓（多头），否则空仓
#
# 你可以自行增加：价差、相关系数、RSI等过滤条件
INITIAL_CAPITAL = 100000.0   # 初始资金
SLIPPAGE = 0.0               # 简易回测，先不加滑点
FEE_RATE = 0.0005            # 单边手续费（按名义金额）


@dataclass
class BacktestResult:
    equity: pd.Series
    trades: pd.DataFrame
    stats: dict


# ========== 工具函数 ==========

def load_series(path: str, name: str) -> pd.Series:
    """
    从 CSV 读取时间序列：date, close
    返回：pd.Series，index 为 pd.DatetimeIndex，name 为 name
    """
    df = pd.read_csv(path)
    # 适配可能大小写不同的列名
    close_col = None
    for c in df.columns:
        if c.lower() == "close":
            close_col = c
            break
    date_col = None
    for c in df.columns:
        if c.lower() in ("date", "trade_date"):
            date_col = c
            break
    if close_col is None or date_col is None:
        raise ValueError(f"{path} 中没有找到 date / close 列")

    df[date_col] = pd.to_datetime(df[date_col])
    df = df.sort_values(date_col)
    s = df.set_index(date_col)[close_col].astype(float)
    s.name = name
    return s


def align_data():
    """读取并对齐三条时间序列，返回 DataFrame"""
    shfe = load_series(SHFE_PATH, "shfe")
    foreign = load_series(FOREIGN_SILVER_PATH, "foreign")
    usd = load_series(USD_INDEX_PATH, "usd")

    df = pd.concat([shfe, foreign, usd], axis=1)
    df = df.dropna(how="any")

    # 按日期范围裁剪
    if START_DATE:
        df = df[df.index >= pd.to_datetime(START_DATE)]
    if END_DATE:
        df = df[df.index <= pd.to_datetime(END_DATE)]

    return df


def generate_signals(df: pd.DataFrame) -> pd.DataFrame:
    """根据联动条件生成 signals 列：1 = 多头，0 = 空仓"""

    df = df.copy()

    # 均线
    df["shfe_ma_short"] = df["shfe"].rolling(MA_SHORT).mean()
    df["shfe_ma_long"] = df["shfe"].rolling(MA_LONG).mean()

    df["foreign_ma_short"] = df["foreign"].rolling(MA_SHORT).mean()
    df["foreign_ma_long"] = df["foreign"].rolling(MA_LONG).mean()

    df["usd_ma_short"] = df["usd"].rolling(USD_MA_SHORT).mean()
    df["usd_ma_long"] = df["usd"].rolling(USD_MA_LONG).mean()

    # 条件
    cond_foreign_strong = df["foreign_ma_short"] > df["foreign_ma_long"]
    cond_usd_weak = df["usd_ma_short"] < df["usd_ma_long"]
    cond_shfe_up = df["shfe"] > df["shfe_ma_long"]

    df["signal_raw"] = (cond_foreign_strong & cond_usd_weak & cond_shfe_up).astype(int)

    # 信号滞后一天执行（避免未来函数）
    df["signal"] = df["signal_raw"].shift(1).fillna(0)

    return df


def backtest_vectorized(df: pd.DataFrame) -> BacktestResult:
    """
    简易向量化回测：
    - 使用 df["signal"]（0/1）控制仓位
    - 收益基于沪银日收益率
    - 手续费按换仓时收取
    """

    df = df.copy()

    # 日收益率（这里简单用收盘价涨跌，实际期货可用结算价或乘以合约乘数）
    df["ret_shfe"] = df["shfe"].pct_change().fillna(0.0)

    # 仓位（0或1）
    df["pos"] = df["signal"]

    # 换手（今天仓位 - 昨天仓位）的绝对值，用来计算手续费
    df["trade_change"] = df["pos"].diff().abs().fillna(df["pos"].abs())
    # 手续费按名义金额近似：|Δ仓位| * FEE_RATE
    df["fee"] = df["trade_change"] * FEE_RATE

    # 策略日收益：仓位 * 标的日收益 - 手续费（这里近似处理）
    df["strategy_ret"] = df["pos"] * df["ret_shfe"] - df["fee"]

    # 资金曲线
    df["equity"] = (1 + df["strategy_ret"]).cumprod() * INITIAL_CAPITAL

    # 生成交易记录（信号切换点）
    trades = []
    current_pos = 0
    entry_price = None
    entry_date = None

    for dt, row in df.iterrows():
        pos = row["pos"]
        price = row["shfe"]
        if current_pos == 0 and pos == 1:
            # 开多
            current_pos = 1
            entry_price = price
            entry_date = dt
        elif current_pos == 1 and pos == 0:
            # 平多
            exit_price = price
            pct = (exit_price - entry_price) / entry_price
            trades.append(
                {
                    "entry_date": entry_date,
                    "exit_date": dt,
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "pct": pct,
                }
            )
            current_pos = 0
            entry_price = None
            entry_date = None

    trades_df = pd.DataFrame(trades)

    # 统计指标
    equity = df["equity"]
    total_ret = equity.iloc[-1] / equity.iloc[0] - 1
    ann_ret = (1 + total_ret) ** (252 / len(df)) - 1 if len(df) > 0 else 0
    max_dd = ((equity.cummax() - equity) / equity.cummax()).max()

    stats = {
        "初始资金": INITIAL_CAPITAL,
        "最终净值": float(equity.iloc[-1]),
        "总收益": float(total_ret),
        "年化收益": float(ann_ret),
        "最大回撤": float(max_dd),
        "交易次数": int(len(trades_df)),
        "胜率": float((trades_df["pct"] > 0).mean()) if not trades_df.empty else None,
        "单笔平均收益": float(trades_df["pct"].mean()) if not trades_df.empty else None,
    }

    return BacktestResult(equity=equity, trades=trades_df, stats=stats)


def plot_result(df: pd.DataFrame, result: BacktestResult):
    plt.figure(figsize=(12, 6))
    ax1 = plt.gca()
    ax1.plot(df.index, df["shfe"], label="SHFE Silver", alpha=0.7)
    ax1.set_ylabel("SHFE Price")

    ax2 = ax1.twinx()
    ax2.plot(result.equity.index, result.equity, label="Equity", alpha=0.7, linestyle="--")
    ax2.set_ylabel("Equity")

    ax1.legend(loc="upper left")
    ax2.legend(loc="upper right")
    plt.title("沪银 联动策略 回测")
    plt.tight_layout()
    plt.show()


def main():
    df = align_data()
    print("对齐后的数据起止：", df.index[0], " ~ ", df.index[-1])
    df = generate_signals(df)
    result = backtest_vectorized(df)

    print("\n===== 回测结果 =====")
    for k, v in result.stats.items():
        if isinstance(v, float):
            print(f"{k}: {v:.4f}")
        else:
            print(f"{k}: {v}")

    print("\n===== 前几笔交易 =====")
    print(result.trades.head())

    plot_result(df, result)


if __name__ == "__main__":
    main()
