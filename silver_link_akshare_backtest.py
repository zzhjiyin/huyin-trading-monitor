import akshare as ak
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import matplotlib
matplotlib.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Arial Unicode MS"]  # 挑一个你机器上有的
matplotlib.rcParams["axes.unicode_minus"] = False  # 让负号正常显示
from matplotlib.font_manager import FontProperties
ch_font = FontProperties(fname=r"C:\Windows\Fonts\msyh.ttc")
# 用时显式传入：plt.title("沪银 + 外盘 + 美指 联动策略回测（AKShare 数据）", fontproperties=ch_font)
# 其他标签同理：ax1.set_ylabel(..., fontproperties=ch_font)


def get_shfe_silver():
    """
    获取上期所 沪银主力连续合约（日线）- 使用 akshare 1.17.90 兼容写法
    """
    df = ak.futures_zh_daily_sina(symbol="AG0")
    df.reset_index(inplace=True)
    df.rename(columns={
        "date": "trade_date",
        "open": "open",
        "high": "high",
        "low": "low",
        "close": "close",
        "volume": "volume"
    }, inplace=True)
    df["trade_date"] = pd.to_datetime(df["trade_date"])
    df.sort_values("trade_date", inplace=True)
    df.set_index("trade_date", inplace=True)
    return df


def load_and_align():
    """
    只加载沪银数据，并返回 df，index 为日期，包含 close 等字段
    """
    print("正在获取 沪银 ag8888 日线数据（SHFE）...")
    shfe = get_shfe_silver()
    print(f"沪银数据条数：{len(shfe)}")
    return shfe

def generate_signal(df):
    """
    只基于沪银自身的 MA5 / MA20 做趋势信号
    """
    df["ma_fast"] = df["close"].rolling(5).mean()
    df["ma_slow"] = df["close"].rolling(20).mean()

    # 金叉做多 +1，死叉清仓 0
    signal = pd.Series(0, index=df.index, dtype=float)
    cond_long = (df["ma_fast"] > df["ma_slow"]) & (df["ma_fast"].shift(1) <= df["ma_slow"].shift(1))
    cond_flat = (df["ma_fast"] < df["ma_slow"]) & (df["ma_fast"].shift(1) >= df["ma_slow"].shift(1))

    signal[cond_long] = 1
    signal[cond_flat] = 0

    # 持仓信号向前填充
    signal = signal.replace(0, np.nan).ffill().fillna(0)
    df["signal"] = signal
    return df

def backtest(df, initial_capital=100000, contract_size=15):
    """
    简单回测：信号=1 全仓多；信号=0 空仓
    contract_size：每点对应多少盈亏（按沪银1手15kg粗略写）
    """
    df = df.dropna(subset=["signal"])
    df["ret_pct"] = df["close"].pct_change().fillna(0)

    # 仓位：0 或 1
    pos = df["signal"]
    df["strategy_ret_pct"] = df["ret_pct"] * pos

    # 资金曲线
    df["equity"] = (1 + df["strategy_ret_pct"]).cumprod() * initial_capital
    return df

def main():
    df = load_and_align()
    df = generate_signal(df)
    df_bt = backtest(df)

    print("回测区间：", df_bt.index.min(), "到", df_bt.index.max())
    print("期末权益：", round(df_bt["equity"].iloc[-1], 2))

    plt.figure(figsize=(10, 5))
    ax1 = plt.gca()
    ax1.plot(df_bt.index, df_bt["close"], label="SHFE Silver")
    ax2 = ax1.twinx()
    ax2.plot(df_bt.index, df_bt["equity"], label="Equity", linestyle="--")
    ax1.set_title("沪银 MA 策略回测（仅沪银数据）")
    ax1.legend(loc="upper left")
    ax2.legend(loc="upper right")
    plt.tight_layout()
    plt.show()


if __name__ == "__main__":
    main()
