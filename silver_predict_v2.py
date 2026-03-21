# -*- coding: utf-8 -*-
"""
沪银 (AG0) - 美元指数 (DXY) - 伦敦银 (XAG)
三者相关性 + 技术指标 + 银价差因子
机器学习预测沪银明日涨跌
"""
import datetime as _dt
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
import json
import os

# 日线–>分钟 联动配置文件路径
SIGNAL_CONFIG_PATH = r"E:\沪银\ag_signal_config.json"

# ---------------- 配置区 ----------------
START_DATE = "2015-01-01"
END_DATE = None
ENABLE_DXY = True 
LONDON_SILVER_SYMBOL = "XAG"
ROLLING_WINDOWS = [30, 60, 120]   # 如果后面要继续画滚动相关可以用
N_SEGMENTS = 4                    # 稳定性分析用（现在暂时不用）

# ---------------- 数据获取 ----------------

def get_shfe_silver(start_date: str, end_date: str | None) -> pd.Series:
    df = ak.futures_zh_daily_sina(symbol="AG0")
    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    if end_date is not None:
        df = df.loc[start_date:end_date]
    else:
        df = df.loc[start_date:]
    return df["close"].rename("SHFE_silver")

def get_dxy(start_date: str, end_date: str | None) -> pd.Series | None:
    """
    获取美元指数日线价格。
    如果因为网络/代理问题失败，则返回 None，让上游自动降级不用 DXY。
    """
    import requests
    from requests.exceptions import RequestException, ProxyError
    from urllib3.exceptions import ProtocolError
    import time

    max_retries = 3
    for i in range(max_retries):
        try:
            dxy_df = ak.index_global_hist_em(symbol="美元指数")
            break
        except (ProxyError, ProtocolError, RequestException) as e:
            print(f"[警告] 获取美元指数失败，第 {i+1} 次重试... 错误：{e}")
            if i == max_retries - 1:
                print("[警告] 多次尝试获取美元指数失败，本次将不使用 DXY 因子。")
                return None
            time.sleep(2)

    print("DXY columns:", dxy_df.columns.tolist())

    dxy_df["date"] = pd.to_datetime(dxy_df["日期"])
    dxy_df = dxy_df.set_index("date").sort_index()
    if end_date is not None:
        dxy_df = dxy_df.loc[start_date:end_date]
    else:
        dxy_df = dxy_df.loc[start_date:]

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

def check_with_trade_calendar(prices, tolerance_days: int = 3):
    last_date = prices.index.max().date()
    today = _dt.date.today()

    # 1）获取 A 股交易日历
    trade_cal = ak.tool_trade_date_hist_sina()
    trade_cal["trade_date"] = pd.to_datetime(trade_cal["trade_date"]).dt.date
    tradedays = trade_cal["trade_date"].tolist()

    # 2）找到 <= today 的最近一个交易日
    tradedays_before_today = [d for d in tradedays if d <= today]
    if not tradedays_before_today:
        print("⚠ 未找到早于今天的交易日（日历异常）")
        return False
    last_trade_day = max(tradedays_before_today)

    # 3）判断数据是否覆盖到了这个交易日附近
    diff = (last_date - last_trade_day).days   # 数据最后日期 - 最新交易日

    if abs(diff) <= tolerance_days:
        print(f"✔ 数据覆盖到最新交易日附近：最后K线日期 {last_date}，最新交易日 {last_trade_day}，diff={diff} 天")
        return True
    else:
        print(f"⚠ 数据可能有问题：最后K线日期 {last_date}，最新交易日 {last_trade_day}，diff={diff} 天")
        return False

def get_london_silver(start_date: str, end_date: str | None, symbol: str) -> pd.Series:
    raw = ak.futures_foreign_hist(symbol=symbol)
    df = pd.DataFrame(raw) if isinstance(raw, list) else raw

    df["date"] = pd.to_datetime(df["date"])
    df = df.set_index("date").sort_index()
    if end_date is not None:
        df = df.loc[start_date:end_date]
    else:
        df = df.loc[start_date:]
    return df["close"].rename("London_silver")


def build_price_and_return_df(start_date, end_date, symbol):
    shfe   = get_shfe_silver(start_date, end_date)
    london = get_london_silver(start_date, end_date, symbol)
    dxy    = get_dxy(start_date, end_date) if ENABLE_DXY else None

    df_list = [shfe, london]
    if dxy is not None:
        df_list.insert(1, dxy)

    prices = pd.concat(df_list, axis=1).dropna()

    # 日期过滤仅在 end_date 不为 None 时处理
    if end_date is not None:
        prices = prices.loc[start_date:end_date]
    else:
        prices = prices.loc[start_date:]

    rets = np.log(prices / prices.shift(1)).dropna()
    return prices, rets



# ---------------- 技术指标 & 价差因子 ----------------

def calc_tech_and_spread_factors(prices: pd.DataFrame) -> pd.DataFrame:
    """
    基于价格计算：
    - MA5 / MA10 / MA20 及 price/MA-1
    - MACD: DIF, DEA, HIST
    - 银价差：ratio + 60 日 z-score
    """
    df = prices.copy()
    p = df["SHFE_silver"]

    # MA
    df["MA5"]  = p.rolling(5).mean()
    df["MA10"] = p.rolling(10).mean()
    df["MA20"] = p.rolling(20).mean()

    df["pos_MA5"]  = p / df["MA5"]  - 1
    df["pos_MA10"] = p / df["MA10"] - 1
    df["pos_MA20"] = p / df["MA20"] - 1

    # MACD（12,26,9）
    ema12 = p.ewm(span=12, adjust=False).mean()
    ema26 = p.ewm(span=26, adjust=False).mean()
    dif   = ema12 - ema26
    dea   = dif.ewm(span=9, adjust=False).mean()
    hist  = dif - dea

    df["MACD_DIF"]  = dif
    df["MACD_DEA"]  = dea
    df["MACD_HIST"] = hist

    # 银价差：内外盘比值 & z-score
    df["spread_ratio"] = df["SHFE_silver"] / df["London_silver"]

    log_spread = np.log(df["spread_ratio"])
    roll_mean = log_spread.rolling(60).mean()
    roll_std  = log_spread.rolling(60).std()
    df["spread_z60"] = (log_spread - roll_mean) / roll_std

    # 只保留我们需要的这些列
    factor_cols = [
        "MA5", "MA10", "MA20",
        "pos_MA5", "pos_MA10", "pos_MA20",
        "MACD_DIF", "MACD_DEA", "MACD_HIST",
        "spread_ratio", "spread_z60",
    ]
    return df[factor_cols]


# ---------------- 特征工程 ----------------

def build_ml_dataset(prices: pd.DataFrame, rets: pd.DataFrame):
    """
    综合：
    - 日收益（SHFE_silver, DXY(可选), London_silver）
    - 动量（3d,5d）
    - 波动率（20d）
    - 滚动相关（20d）
    - 技术指标（MA & MACD）
    - 银价差因子
    """
    df = rets.copy()

    # 1）动量因子：对当前存在的品种逐个处理
    base_cols = [c for c in ["SHFE_silver", "DXY", "London_silver"] if c in df.columns]
    for col in base_cols:
        df[f"{col}_ret_3d"] = df[col].rolling(3).sum()
        df[f"{col}_ret_5d"] = df[col].rolling(5).sum()

    # 2）波动率因子（只用沪银）
    df["SHFE_vol_20"] = df["SHFE_silver"].rolling(20).std()

    # 3）滚动相关性因子
    if "London_silver" in df.columns:
        df["corr_shfe_london_20"] = df["SHFE_silver"].rolling(20).corr(df["London_silver"])
    if "DXY" in df.columns:
        df["corr_shfe_dxy_20"] = df["SHFE_silver"].rolling(20).corr(df["DXY"])

    # 4）技术指标 + 价差因子（基于价格）
    tech_spread = calc_tech_and_spread_factors(prices.loc[df.index])
    df = pd.concat([df, tech_spread], axis=1)

    # 5）标签：明日沪银是否上涨
    # df["y"] = (df["SHFE_silver"].shift(-1) > 0).astype(int)
    df["y"] = (prices["SHFE_silver"].shift(-1) > prices["SHFE_silver"]).astype(int) #**比较明日收盘和今日收盘**
    
    df = df.dropna()
    X = df.drop(columns=["y"])
    y = df["y"]

    return X, y



# ---------------- 模型训练 & 回测 ----------------

def train_and_evaluate_model(prices: pd.DataFrame, rets: pd.DataFrame):
    """
    使用自适应动态阈值的版本：
    - 根据 20 日波动率 SHFE_vol_20 和 pos_MA20 判断行情状态
    - 震荡 → 阈值高（0.55），趋势 → 阈值低（0.50），中间状态 → 0.525
    """
    X, y = build_ml_dataset(prices, rets)

    # 时间序列切分
    split = int(len(X) * 0.8)
    X_train, X_test = X.iloc[:split], X.iloc[split:]
    y_train, y_test = y.iloc[:split], y.iloc[split:]

    print(f"训练样本数: {len(X_train)}, 测试样本数: {len(X_test)}")

    # 随机森林模型
    model = RandomForestClassifier(
        n_estimators=400,
        max_depth=7,
        min_samples_leaf=30,
        random_state=42,
        n_jobs=-1,
    )
    model.fit(X_train, y_train)

    # 预测上涨概率
    prob_test = model.predict_proba(X_test)[:, 1]

    # ========= 自适应动态阈值部分 =========
    # 用训练集的分位数定义“高波动 / 低波动、强趋势 / 弱趋势”的标准
    vol_train = X_train["SHFE_vol_20"]
    trend_train = X_train["pos_MA20"].abs()

    vol_high = vol_train.quantile(0.7)   # 上 30% 视为高波动
    vol_low  = vol_train.quantile(0.3)   # 下 30% 视为低波动
    trend_high = trend_train.quantile(0.7)  # 偏离大 → 趋势强
    trend_low  = trend_train.quantile(0.3)  # 偏离小 → 趋势弱

    dyn_thresholds = []
    for idx, row in X_test.iterrows():
        vol = row["SHFE_vol_20"]
        trend = abs(row["pos_MA20"])

        # 震荡市：高波动 + 弱趋势 → 更谨慎
        if (vol > vol_high) and (trend < trend_low):
            thr = 0.55
        # 强趋势市：低波动 + 强趋势 → 更激进跟随
        elif (vol < vol_low) and (trend > trend_high):
            thr = 0.50
        # 其他中间状态
        else:
            thr = 0.525

        dyn_thresholds.append(thr)

    dyn_thresholds = np.array(dyn_thresholds)

    # 使用动态阈值生成信号
    y_pred = (prob_test > dyn_thresholds).astype(int)

    # ========= 分类表现评估 =========
    acc = accuracy_score(y_test, y_pred)
    print("\n=== 测试集准确率（动态阈值） ===")
    print(acc)

    print("\n=== 分类报告（动态阈值） ===")
    print(classification_report(y_test, y_pred, digits=4))

    # ========= 策略回测 =========
    shfe_ret_test = rets.loc[X_test.index, "SHFE_silver"]
    signal = y_pred  # 1=做多，0=空仓

    strategy_ret = signal * shfe_ret_test
    strat_eq = (1 + strategy_ret).cumprod()
    hold_eq  = (1 + shfe_ret_test).cumprod()

    print("\n动态阈值策略最终收益:", float(strat_eq.iloc[-1]))
    print("买入持有收益:", float(hold_eq.iloc[-1]))
    print("平均使用阈值:", float(dyn_thresholds.mean()))

    # 净值曲线
    plt.figure(figsize=(10, 5))
    plt.plot(strat_eq, label="Model Strategy (Dynamic Threshold)")
    plt.plot(hold_eq, label="Buy & Hold")
    plt.legend()
    plt.title("沪银策略 vs 买入持有（自适应动态阈值）")
    plt.tight_layout()
    plt.show()

    return model

def generate_daily_advice(model, prices: pd.DataFrame, rets: pd.DataFrame):
    """
    根据当前最新数据，生成一条“明日操作建议”
    - 输出：P_up、动态阈值、做多/空仓、建议仓位、支撑/压力位、次日动作文字
    """
    # 1）重新构建全量特征
    X_all, y_all = build_ml_dataset(prices, rets)
      
    # === 趋势过滤：只在上升趋势考虑做多 ===
    trend_feat = calc_trend_indicators_for_prices(prices)
    trend_state_today = int(trend_feat["trend_state"].iloc[-1])

    # 用全样本来估计分位数（实战时没有未来数据，这一步是安全的）
    vol_series = X_all["SHFE_vol_20"]
    trend_series = X_all["pos_MA20"].abs()

    vol_high = vol_series.quantile(0.7)
    vol_low  = vol_series.quantile(0.3)
    trend_high = trend_series.quantile(0.7)
    trend_low  = trend_series.quantile(0.3)

    # 2）取“今天”这一行特征
    x_today = X_all.iloc[[-1]]
    prob_up = float(model.predict_proba(x_today)[:, 1][0])

    vol_today   = float(x_today["SHFE_vol_20"].iloc[0])
    trend_today = float(abs(x_today["pos_MA20"].iloc[0]))

    # 3）根据今天的波动率 & 趋势，算动态阈值
    if (vol_today > vol_high) and (trend_today < trend_low):
        # 高波动 + 弱趋势 → 震荡市，谨慎
        t_dyn = 0.55
        market_state = "震荡市（高波动 + 弱趋势）"
    elif (vol_today < vol_low) and (trend_today > trend_high):
        # 低波动 + 强趋势 → 趋势市，激进
        t_dyn = 0.50
        market_state = "趋势市（低波动 + 强趋势）"
    else:
        t_dyn = 0.525
        market_state = "中性市（过渡状态）"

    # 4）生成信号：做多 or 空仓
    if (prob_up > t_dyn) and (trend_state_today == 1):
        signal = "做多"
    else:
        signal = "空仓（被趋势过滤器拦截或模型偏空）"

    # 5）根据“prob - t_dyn”决定建议仓位
    # 根据 prob_up - t_dyn 决定基础仓位
    diff = prob_up - t_dyn
    base_lot = 1
    max_lot = 3

    if signal.startswith("空仓"):
        target_lot = 0
        position_suggestion = "空仓观望"
    else:
        if diff > 0.10:
            target_lot = max_lot
            position_suggestion = f"趋势较强，建议 {max_lot} 手左右（满仓区间）"
        elif diff > 0.05:
            target_lot = 2
            position_suggestion = "趋势不错，建议 2 手左右（中等仓位）"
        else:
            target_lot = base_lot
            position_suggestion = "信号一般，建议 1 手试多"

    # 你也可以把 target_lot 打印出来，方便实盘参考
    print(f"建议目标持仓手数：{target_lot} 手")

    # 6）支撑位 & 压力位，用最近 20 日高低点
    recent_prices = prices["SHFE_silver"].iloc[-20:]
    support = float(recent_prices.min())
    resistance = float(recent_prices.max())

    # 7）当前收盘 & 外盘信息
    last_row = prices.iloc[-1]
    ag_close = float(last_row["SHFE_silver"])
    xag_close = float(last_row["London_silver"])
    dxy_close = float(last_row["DXY"]) if "DXY" in prices.columns else None

    # 8）生成文字版操作建议
    print("\n====== 今日模型实战建议 ======")
    print(f"日期：{last_row.name.date()}")
    print(f"AG 收盘价：{ag_close:.2f}")
    print(f"XAG 收盘价：{xag_close:.2f}")
    if dxy_close is not None:
        print(f"DXY 收盘价：{dxy_close:.2f}")

    print(f"\n市场状态：{market_state}")
    print(f"模型预测明日上涨概率 P_up：{prob_up:.3f}")
    print(f"今日动态阈值 T_dyn：{t_dyn:.3f}")
    print(f"模型信号：{signal}")
    print(f"建议仓位：{position_suggestion}")

    print(f"\n参考支撑位：{support:.2f}")
    print(f"参考压力位：{resistance:.2f}")

    # 次日动作建议
    if signal == "做多":
        action = (
            "次日计划：按建议仓位做多 AG 主力；"
            "跌破支撑位考虑减仓或止损；"
            "若突破压力位且量价配合，可考虑加仓。"
        )
    else:
        action = (
            "次日计划：暂不做多，保持现金或关注其他标的；"
            "若明日盘后模型再次给出强多信号，再考虑入场。"
        )

    print(f"\n次日动作：{action}")

    # 如果你要在代码里继续用这些数据，也可以返回一个 dict
    result= {
        "date": last_row.name,
        "AG_close": ag_close,
        "XAG_close": xag_close,
        "DXY_close": dxy_close,
        "P_up": prob_up,
        "T_dyn": t_dyn,
        "signal": signal,
        "position": position_suggestion,
        "support": support,
        "resistance": resistance,
        "market_state": market_state,
        "action": action,
    }
     # === 把日线信号写到 json，给分钟脚本用 ===
    try:
        cfg = {
            "trade_date": str(last_row.name.date()),  # 例如 "2025-12-01"
            # 只做多/空仓两个状态，暂不做系统性做空逻辑
            "bias_direction": "long" if signal == "做多" else "flat",
            "P_up": float(prob_up),
            "T_dyn": float(t_dyn),
            "AG_close": float(ag_close),
            "XAG_close": float(xag_close),
            "DXY_close": float(dxy_close) if dxy_close is not None else None,
            "support": float(support),
            "resistance": float(resistance),
            "market_state": market_state,
        }
        with open(SIGNAL_CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        print(f"\n✅ 已写入日线信号配置：{SIGNAL_CONFIG_PATH}")
    except Exception as e:
        print(f"\n⚠ 写入日线信号配置失败：{e}")

    return result

def calc_trend_indicators_for_prices(prices: pd.DataFrame) -> pd.DataFrame:
    """
    基于已有 prices DataFrame（有 SHFE_silver 列），
    计算趋势状态 trend_state：+1 上升 / 0 震荡 / -1 下降
    """
    df = prices.copy()
    p = df["SHFE_silver"]

    df["MA_short"] = p.rolling(20).mean()
    df["MA_long"] = p.rolling(60).mean()

    ema12 = p.ewm(span=12, adjust=False).mean()
    ema26 = p.ewm(span=26, adjust=False).mean()
    df["DIF"] = ema12 - ema26
    df["DEA"] = df["DIF"].ewm(span=9, adjust=False).mean()
    df["HIST"] = df["DIF"] - df["DEA"]

    cond_up = (
        (df["MA_short"] > df["MA_long"]) &
        (p > df["MA_short"]) &
        (df["DIF"] > 0) &
        (df["HIST"] > 0)
    )
    cond_down = (
        (df["MA_short"] < df["MA_long"]) &
        (p < df["MA_short"]) &
        (df["DIF"] < 0) &
        (df["HIST"] < 0)
    )

    df["trend_state"] = 0
    df.loc[cond_up, "trend_state"] = 1
    df.loc[cond_down, "trend_state"] = -1

    return df[["MA_short", "MA_long", "DIF", "DEA", "HIST", "trend_state"]]

# ---------------- 主程序入口 ----------------

def main():
    print("=== 开始数据处理 ===")
    prices, rets = build_price_and_return_df(
        START_DATE, END_DATE, LONDON_SILVER_SYMBOL
    )
    check_with_trade_calendar(prices, tolerance_days=3)
    print("数据样例：")
    print(prices.tail())

    print("\n=== 开始训练预测模型（含技术指标 + 价差因子） ===")
    model = train_and_evaluate_model(prices, rets)

    # 训练完之后，基于最新数据给出一条“明日操作建议”
    generate_daily_advice(model, prices, rets)



if __name__ == "__main__":
    main()
