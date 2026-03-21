# -*- coding: utf-8 -*-
"""
沪银 (AG0) - 美元指数 (DXY) - 伦敦银 (XAG)
三者相关性分析 + 机器学习预测沪银走势模型
"""

import akshare as ak
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report
import matplotlib
matplotlib.rcParams["font.sans-serif"] = ["SimHei", "Microsoft YaHei", "Arial Unicode MS"]  # 挑一个你机器上有的
matplotlib.rcParams["axes.unicode_minus"] = False  # 让负号正常显示
from matplotlib.font_manager import FontProperties
# ---------------- 配置区 ----------------
START_DATE = "2015-01-01"
END_DATE   = "2025-11-27"

LONDON_SILVER_SYMBOL = "XAG"
ROLLING_WINDOWS = [30, 60, 120]
N_SEGMENTS = 4


# ---------------- 数据获取 ----------------

def get_shfe_silver(start_date: str, end_date: str) -> pd.Series:
    df = ak.futures_zh_daily_sina(symbol="AG0")
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    df = df.loc[start_date:end_date]
    return df["close"].rename("SHFE_silver")


def get_dxy(start_date: str, end_date: str) -> pd.Series:
    dxy_df = ak.index_global_hist_em(symbol="美元指数")
    print("DXY columns:", dxy_df.columns.tolist())

    dxy_df["date"] = pd.to_datetime(dxy_df["日期"])
    dxy_df = dxy_df.set_index("date").sort_index()
    dxy_df = dxy_df.loc[start_date:end_date]

    candidate_cols = ["收盘", "最新价", "close", "Close", "价格"]
    price_col = None

    for c in candidate_cols:
        if c in dxy_df.columns:
            price_col = c
            break

    if price_col is None:
        raise KeyError(f"没有找到价格列：{dxy_df.columns}")

    print(f"使用美元指数价格列: {price_col}")
    return dxy_df[price_col].astype(float).rename("DXY")


def get_london_silver(start_date: str, end_date: str, symbol: str) -> pd.Series:
    raw = ak.futures_foreign_hist(symbol=symbol)
    df = pd.DataFrame(raw) if isinstance(raw, list) else raw

    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    df = df.loc[start_date:end_date]
    return df["close"].rename("London_silver")


def build_price_and_return_df(start_date: str, end_date: str, symbol: str):
    shfe   = get_shfe_silver(start_date, end_date)
    dxy    = get_dxy(start_date, end_date)
    london = get_london_silver(start_date, end_date, symbol)

    prices = pd.concat([shfe, dxy, london], axis=1).dropna()
    rets   = np.log(prices / prices.shift(1)).dropna()
    return prices, rets


# ---------------- 特征工程 ----------------

def build_ml_dataset(rets: pd.DataFrame):
    df = rets.copy()

    # 动量因子
    for col in ["SHFE_silver", "DXY", "London_silver"]:
        df[f"{col}_ret_3d"] = df[col].rolling(3).sum()
        df[f"{col}_ret_5d"] = df[col].rolling(5).sum()

    # 波动率因子
    df["SHFE_vol_20"] = df["SHFE_silver"].rolling(20).std()

    # 相关性因子
    df["corr_shfe_london_20"] = df["SHFE_silver"].rolling(20).corr(df["London_silver"])
    df["corr_shfe_dxy_20"] = df["SHFE_silver"].rolling(20).corr(df["DXY"])

    # 标签：预测明日上涨？（分类）
    df["y"] = (df["SHFE_silver"].shift(-1) > 0).astype(int)

    df = df.dropna()
    X = df.drop(columns=["y"])
    y = df["y"]

    return X, y


# ---------------- 模型训练 ----------------

def train_and_evaluate_model(rets: pd.DataFrame):

    X, y = build_ml_dataset(rets)

    split = int(len(X) * 0.8)
    X_train, X_test = X.iloc[:split], X.iloc[split:]
    y_train, y_test = y.iloc[:split], y.iloc[split:]

    print(f"训练样本数: {len(X_train)}, 测试样本数: {len(X_test)}")

    model = RandomForestClassifier(
        n_estimators=300,
        max_depth=5,
        min_samples_leaf=50,
        random_state=42,
        n_jobs=-1,
    )

    model.fit(X_train, y_train)

    # 预测
    prob = model.predict_proba(X_test)[:, 1]
    y_pred = (prob > 0.5).astype(int)

    acc = accuracy_score(y_test, y_pred)
    print("\n=== 测试集准确率 ===")
    print(acc)

    print("\n=== 分类报告 ===")
    print(classification_report(y_test, y_pred, digits=4))

    # 策略回测
    shfe_ret_test = rets.loc[X_test.index, "SHFE_silver"]
    strategy_ret = (prob > 0.55).astype(int) * shfe_ret_test

    strat_eq = (1 + strategy_ret).cumprod()
    hold_eq  = (1 + shfe_ret_test).cumprod()

    print("\n策略最终收益（>0.55 做多）:", strat_eq.iloc[-1])
    print("买入持有收益:", hold_eq.iloc[-1])

    # 可视化
    plt.figure(figsize=(10,5))
    plt.plot(strat_eq, label="Model Strategy")
    plt.plot(hold_eq, label="Buy & Hold")
    plt.legend()
    plt.title("沪银策略 vs 买入持有")
    plt.tight_layout()
    plt.show()

    return model


# ---------------- 主程序入口 ----------------

def main():
    print("=== 开始数据处理 ===")

    prices, rets = build_price_and_return_df(
        START_DATE, END_DATE, LONDON_SILVER_SYMBOL
    )

    print("数据样例：")
    print(prices.tail())

    print("\n=== 开始训练预测模型 ===")
    model = train_and_evaluate_model(rets)


if __name__ == "__main__":
    main()
