# -*- coding: utf-8 -*-
"""
从中信建投【日结单 *.txt】里：
- 提取成交明细
- 自动匹配开仓→平仓，生成“每笔完整交易统计”
- 计算：最大回撤、Sharpe、盈利分布、Profit Factor
- 按交易品种汇总（不再输出逐日日结单汇总）
- 对 AG 品种做交易风格分析（多空偏好、追涨杀跌/逆势、持仓周期等）

使用方法：
1）把本脚本保存为  parse_trade_reports.py
2）修改 REPORT_DIR 为你本地“日结单”所在目录
3）在 quant_env 里运行：  python parse_trade_reports.py
"""

import os
import re
import math
from typing import List, Tuple
import json
import numpy as np
import pandas as pd


# ========= 配置 =========
REPORT_DIR = r"E:\沪银\月结单"   # <-- 改成你的日结单所在目录
FILE_PATTERN = "日结单 "          # 只读取以这个开头的 txt


# ========= 工具函数 =========

def read_text_auto(path: str) -> Tuple[str, str]:
    """自动尝试 utf-8 / gbk 读取 txt，返回 (文本, 使用编码)"""
    for enc in ("utf-8", "gbk"):
        try:
            with open(path, "r", encoding=enc) as f:
                txt = f.read()
            return txt, enc
        except UnicodeDecodeError:
            continue
    # 最后一搏：不指定编码直接读（二进制转 str）
    with open(path, "rb") as f:
        data = f.read()
    txt = data.decode("gbk", errors="ignore")
    return txt, "gbk(ignored)"


def parse_transaction_table(text: str) -> List[List[str]]:
    """
    从整份日结单文本中，把“成交记录 Transaction Record”表格解析成二维列表。
    每一行是：Date, InvestUnit, Exchange, TradeCode, Product, Instrument,
              BS, SH, Price, Lots, Turnover, OC, Fee, RealizedPL,
              Premium, TransNo, AccountID
    """
    lines = text.splitlines()
    rows: List[List[str]] = []
    in_table = False

    for line in lines:
        if "成交记录 Transaction Record" in line:
            in_table = True
            continue
        if not in_table:
            continue

        # 表格结束：遇到“平仓明细”等模块就停
        if "平仓明细" in line or "Position Close Detail" in line:
            break

        if not line.startswith("|"):
            continue

        parts = [p.strip() for p in line.split("|")[1:-1]]
        # 跳过表头两行
        if parts[0] in ("成交日期", "Date"):
            continue
        if parts[0].startswith("共"):
            continue
        # 只保留形如 20251120 的日期行
        if not re.fullmatch(r"\d{8}", parts[0]):
            continue

        rows.append(parts)

    return rows


def parse_account_summary(text: str) -> dict:
    """
    从【资金状况 Account Summary】区域提取：
    - Realized P/L、持仓盯市盈亏、手续费、交割盈亏/手续费
    - 期初结存、出入金、期末结存、客户权益
    """

    def f(pattern: str) -> float:
        m = re.search(pattern, text)
        return float(m.group(1)) if m else float("nan")

    return {
        "RealizedPL_total": f(r"平仓盈亏 Realized P/L：\s*([-0-9.]+)"),
        "MTMPL_total":      f(r"持仓盯市盈亏 MTM P/L：\s*([-0-9.]+)"),
        "Commission_total": f(r"手 续 费 Commission：\s*([-0-9.]+)"),
        "DeliveryPL_total": f(r"交割盈亏 Delivery P/L：\s*([-0-9.]+)"),
        "DeliveryFee_total": f(r"交割手续费 Delivery Fee：\s*([-0-9.]+)"),
        "BalanceBF":        f(r"期初结存 Balance B/F：\s*([-0-9.]+)"),
        "DepositWithdraw":  f(r"出 入 金 Deposit/Withdrawal：\s*([-0-9.]+)"),
        "BalanceCF":        f(r"期末结存 Balance C/F：\s*([-0-9.]+)"),
        "ClientEquity":     f(r"客户权益 Client Equity：\s*([-0-9.]+)"),
    }


def parse_trade_date_from_filename(filename: str) -> pd.Timestamp:
    """
    从文件名里抽取日期：
    - 支持 “日结单 2025-11-20.txt”
    - 支持 “日结单20251120.txt”
    - 支持 “日结单 2025-12-1.txt”（单数字日/月）
    """
    base = os.path.basename(filename)
    # 允许 1~2 位月日
    m = re.search(r"(\d{4}-\d{1,2}-\d{1,2}|\d{8})", base)
    if not m:
        return pd.NaT
    s = m.group(1)
    # 8 位纯数字按 20251201 解析
    if re.fullmatch(r"\d{8}", s):
        return pd.to_datetime(s, format="%Y%m%d")
    # 其它交给 to_datetime 自动解析（可识别 2025-12-1）
    return pd.to_datetime(s)



def parse_single_report(path: str) -> Tuple[pd.DataFrame, dict]:
    """解析单个日结单，返回 (trades_df, summary_dict)"""
    text, enc = read_text_auto(path)
    # 1）成交记录
    rows = parse_transaction_table(text)
    columns = [
        "Date", "InvestUnit", "Exchange", "TradeCode", "Product", "Instrument",
        "BS", "SH", "Price", "Lots", "Turnover", "OC", "Fee", "RealizedPL",
        "Premium", "TransNo", "AccountID",
    ]
    trades_df = pd.DataFrame(rows, columns=columns)
    if not trades_df.empty:
        trades_df["Date"] = pd.to_datetime(trades_df["Date"], format="%Y%m%d")
        num_cols = ["Price", "Lots", "Turnover", "Fee", "RealizedPL", "Premium"]
        for c in num_cols:
            trades_df[c] = pd.to_numeric(trades_df[c], errors="coerce")
    trades_df["SourceFile"] = os.path.basename(path)

    # 2）资金汇总
    summary = parse_account_summary(text)
    summary["SourceFile"] = os.path.basename(path)

    # 优先从文件名解析
    trade_date = parse_trade_date_from_filename(path)

    # 如果文件名解析失败（NaT），再从正文里兜底解析
    if pd.isna(trade_date):
        m = re.search(r"日期\s*Date：\s*(\d{8})", text)
        if m:
            trade_date = pd.to_datetime(m.group(1), format="%Y%m%d")

    summary["TradeDate"] = trade_date

    return trades_df, summary



def parse_all_reports(report_dir: str) -> Tuple[pd.DataFrame, pd.DataFrame]:
    """遍历目录下所有【日结单 *.txt】，汇总成交明细 & 资金汇总"""
    all_trades = []
    summaries = []

    for fname in sorted(os.listdir(report_dir)):
        if not fname.lower().endswith(".txt"):
            continue
        if FILE_PATTERN not in fname:
            continue
        full_path = os.path.join(report_dir, fname)
        print(f"读取 {full_path}")
        trades_df, summary = parse_single_report(full_path)
        if not trades_df.empty:
            all_trades.append(trades_df)
        summaries.append(summary)

    if all_trades:
        trades_df_all = pd.concat(all_trades, ignore_index=True)
    else:
        trades_df_all = pd.DataFrame()

    summary_df = pd.DataFrame(summaries)
    # 确保日期排序，并过滤掉没有日期的行
    if "TradeDate" in summary_df.columns:
        summary_df = summary_df[summary_df["TradeDate"].notna()]
        summary_df = summary_df.sort_values("TradeDate")

    return trades_df_all, summary_df


# ========= 构建“完整交易”明细 =========

def build_round_trades(trades_df: pd.DataFrame) -> pd.DataFrame:
    """
    按品种，把“开仓 / 平今 / 平昨”自动配对成完整交易：
    - Long： 买开 → 卖平*
    - Short：卖开 → 买平*
    采用 FIFO 匹配，支持分批开/平。
    手续费：把开仓手续费 + 平仓手续费按成交量比例分摊到每一笔 round-trip。
    RealizedPL 使用成交表里的“平仓盈亏”字段。
    """
    if trades_df.empty:
        return pd.DataFrame()

    df = trades_df.sort_values(["Date", "TransNo"]).copy()
    round_trades = []

    for inst, g in df.groupby("Instrument"):
        long_q = []   # [{qty, orig_qty, price, date, fee}]
        short_q = []

        for _, row in g.iterrows():
            side = row["BS"]
            oc = row["OC"]
            qty = int(row["Lots"])
            price = float(row["Price"])
            fee = float(row["Fee"])
            date = row["Date"]
            realized = float(row["RealizedPL"])

            # 开仓腿
            if str(oc).startswith("开"):
                leg = {
                    "qty": qty,
                    "orig_qty": qty,
                    "price": price,
                    "date": date,
                    "fee": fee,
                }
                if side == "买":
                    long_q.append(leg)
                elif side == "卖":
                    short_q.append(leg)
                continue

            # 平仓腿
            if str(oc).startswith("平"):
                if side == "卖":      # 卖平 → 平多
                    queue = long_q
                    direction = "Long"
                elif side == "买":    # 买平 → 平空
                    queue = short_q
                    direction = "Short"
                else:
                    continue

                remaining = qty
                remaining_realized = realized
                remaining_close_fee = fee

                # 账上没有对应开仓（理论上不应该发生），直接记为一笔独立平仓
                if not queue:
                    round_trades.append({
                        "Instrument": inst,
                        "Direction": direction,
                        "OpenDate": pd.NaT,
                        "CloseDate": date,
                        "HoldingDays": 0,
                        "Qty": qty,
                        "EntryPrice": np.nan,
                        "ExitPrice": price,
                        "GrossPL": realized,
                        "FeeOpen": 0.0,
                        "FeeClose": fee,
                        "FeeTotal": fee,
                        "NetPL": realized - fee,
                    })
                    continue

                while remaining > 0 and queue:
                    leg = queue[0]
                    lot = min(remaining, leg["qty"])

                    # 平仓腿手续费按成交量分摊
                    w_close = lot / qty
                    # 开仓腿手续费按原始开仓量分摊
                    w_open = lot / leg["orig_qty"]

                    entry_price = leg["price"]
                    entry_date = leg["date"]

                    gross_pl = remaining_realized * w_close
                    fee_open_part = leg["fee"] * w_open
                    fee_close_part = remaining_close_fee * w_close
                    fee_total = fee_open_part + fee_close_part

                    holding_days = (date - entry_date).days

                    round_trades.append({
                        "Instrument": inst,
                        "Direction": direction,
                        "OpenDate": entry_date,
                        "CloseDate": date,
                        "HoldingDays": holding_days,
                        "Qty": lot,
                        "EntryPrice": entry_price,
                        "ExitPrice": price,
                        "GrossPL": gross_pl,
                        "FeeOpen": fee_open_part,
                        "FeeClose": fee_close_part,
                        "FeeTotal": fee_total,
                        "NetPL": gross_pl - fee_total,
                    })

                    remaining -= lot
                    leg["qty"] -= lot
                    if leg["qty"] == 0:
                        queue.pop(0)

        # 剩余 long_q / short_q 为未平仓头寸（可以按需另做持仓分析）

    round_df = pd.DataFrame(round_trades)
    return round_df


# ========= 风险指标：最大回撤、Sharpe =========

def compute_risk_metrics(summary_df: pd.DataFrame) -> dict:
    if summary_df.empty:
        empty_series = pd.Series(dtype=float)
        empty_df = pd.DataFrame(columns=["NetPL_day", "Equity", "EquityNorm"])
        return {
            "equity_curve": empty_series,
            "max_drawdown": float("nan"),
            "daily_returns": empty_series,
            "sharpe": float("nan"),
            "net_pl_total": 0.0,
            "daily_equity_df": empty_df,
        }

    df = summary_df.copy().sort_values("TradeDate")

    # 每日净盈亏（含盯市 + 交割 - 手续费）
    df["NetPL_day"] = (
        df["RealizedPL_total"].fillna(0)
        + df["MTMPL_total"].fillna(0)
        + df["DeliveryPL_total"].fillna(0)
        - df["Commission_total"].fillna(0)
        - df["DeliveryFee_total"].fillna(0)
    )

    # 资金曲线：优先用报表期末结存 Balance C/F
    if df["BalanceCF"].notna().all():
        equity = df["BalanceCF"].astype(float)
    else:
        start_equity = df["BalanceBF"].iloc[0] + max(df["DepositWithdraw"].iloc[0], 0)
        equity = start_equity + df["NetPL_day"].cumsum()

    equity.index = df["TradeDate"]
    equity_norm = equity / equity.iloc[0]  # 归一化净值，从 1 起步

    daily_equity_df = pd.DataFrame({
        "TradeDate": df["TradeDate"],
        "NetPL_day": df["NetPL_day"],
        "Equity": equity.values,
        "EquityNorm": equity_norm.values,
    }).set_index("TradeDate")

    # 最大回撤（基于权益曲线）
    cummax = equity.cummax()
    drawdown = equity / cummax - 1
    max_dd = float(drawdown.min()) if not drawdown.empty else float("nan")

    # 日收益率
    equity_start = df["BalanceBF"].copy()
    if not equity_start.empty:
        equity_start.iloc[0] += max(df["DepositWithdraw"].iloc[0], 0)
    equity_start = equity_start.replace(0, np.nan)
    daily_ret = df["NetPL_day"] / equity_start
    daily_ret = daily_ret.replace([np.inf, -np.inf], np.nan).dropna()

    if len(daily_ret) >= 2 and daily_ret.std(ddof=1) > 0:
        sharpe = float(daily_ret.mean() / daily_ret.std(ddof=1) * math.sqrt(252))
    else:
        sharpe = float("nan")

    return {
        "equity_curve": equity,
        "max_drawdown": max_dd,
        "daily_returns": daily_ret,
        "sharpe": sharpe,
        "net_pl_total": float(df["NetPL_day"].sum()),
        "daily_equity_df": daily_equity_df,
    }



# ========= 风格分析（以 AG 品种为主） =========

def analyze_ag_style(trades_df: pd.DataFrame, round_df: pd.DataFrame) -> dict:
    ag_trades = trades_df[trades_df["Instrument"].str.startswith("ag")]
    ag_round = round_df[round_df["Instrument"].str.startswith("ag")]

    if ag_round.empty:
        return {}

    # per-trade 维度
    wins = ag_round[ag_round["NetPL"] > 0]
    losses = ag_round[ag_round["NetPL"] < 0]

    win_rate = len(wins) / len(ag_round)
    avg_win = float(wins["NetPL"].mean()) if not wins.empty else 0.0
    avg_loss = float(losses["NetPL"].mean()) if not losses.empty else 0.0
    profit_factor = (
        float(wins["NetPL"].sum() / abs(losses["NetPL"].sum()))
        if not losses.empty
        else float("inf")
    )

    intraday_ratio = float((ag_round["HoldingDays"] == 0).mean())
    dir_summary = ag_round.groupby("Direction")["NetPL"].agg(["count", "sum", "mean"])

    # 简单“追涨/杀跌 vs 逆势”识别：
    # 以【当日自身成交 VWAP】为参考：
    #   多头开仓价 > VWAP → 追涨
    #   多头开仓价 < VWAP → 逆势/抄底
    #   空头开仓价 < VWAP → 追跌
    #   空头开仓价 > VWAP → 逆势做空
    ag_trades = ag_trades.copy()
    ag_trades["TradeDate"] = ag_trades["Date"].dt.date

    vwap_tbl = (
        ag_trades.assign(v=ag_trades["Price"] * ag_trades["Lots"])
        .groupby(["Instrument", "TradeDate"])
        .agg(total_v=("v", "sum"), total_lots=("Lots", "sum"))
    )
    vwap_tbl["VWAP"] = vwap_tbl["total_v"] / vwap_tbl["total_lots"]
    vwap = vwap_tbl["VWAP"]

    labels = []
    for _, row in ag_trades[ag_trades["OC"].astype(str).str.startswith("开")].iterrows():
        key = (row["Instrument"], row["TradeDate"])
        if key not in vwap:
            continue
        ref = vwap.loc[key]
        price = row["Price"]
        side = row["BS"]

        if side == "买":
            label = "追涨" if price > ref else "逆势/抄底"
        elif side == "卖":
            label = "追跌" if price < ref else "逆势做空"
        else:
            continue
        labels.append(label)

    n_labels = len(labels)
    chasing = sum(1 for x in labels if x in ("追涨", "追跌"))
    chasing_ratio = chasing / n_labels if n_labels > 0 else float("nan")

    return {
        "win_rate": win_rate,
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "profit_factor": profit_factor,
        "intraday_ratio": intraday_ratio,
        "dir_summary": dir_summary,
        "chasing_ratio": chasing_ratio,
        "num_labelled_opens": n_labels,
    }


# ========= 主程序 =========

def main():
    trades_df, summary_df = parse_all_reports(REPORT_DIR)

    if trades_df.empty:
        print("❌ 未解析到任何成交记录，请检查 REPORT_DIR / 文件名。")
        return

    print("\n===== 📄 交易明细预览 =====")
    print(trades_df.head())
    print(f"\n共解析成交记录 {len(trades_df)} 条，资金汇总 {len(summary_df)} 天。")

    # 1）构建每笔完整交易
    round_df = build_round_trades(trades_df)

    print("\n===== 📊 按品种汇总（基于“完整交易” NetPL） =====")
    inst_summary = (
        round_df.groupby("Instrument")["NetPL"]
        .agg(count="count", net_pl_sum="sum", net_pl_mean="mean")
        .sort_values("net_pl_sum", ascending=False)
    )
    print(inst_summary)

    # 2）全账户层面的风险指标
    metrics = compute_risk_metrics(summary_df)
    print("\n===== 📈 全账户统计（按日） =====")
    print(f"总净盈亏（Realized+MTM-手续费）：{metrics['net_pl_total']:.2f}")
    if not metrics["equity_curve"].empty:
        print(f"期末权益：{metrics['equity_curve'].iloc[-1]:.2f}")
    print(f"最大回撤（基于权益曲线）：{metrics['max_drawdown']*100:.2f}%")
    if not math.isnan(metrics["sharpe"]):
        print(f"Sharpe 比率（近似，按日 252 年化）：{metrics['sharpe']:.2f}")
    else:
        print("Sharpe 比率：样本太少或波动为 0，无法计算。")

        # 2.1 导出每日资金曲线（合适的资金曲线）
    daily_eq = metrics["daily_equity_df"]

    if not daily_eq.empty:
        # 先丢掉 index 为 NaT 的行，避免后面 .strftime() 报错
        daily_eq = daily_eq[~daily_eq.index.isna()]

        if daily_eq.empty:
            print("\n⚠ 资金曲线没有有效日期（全部是 NaT），跳过 risk_profile.json 生成。")
        else:
            out_eq = os.path.join(REPORT_DIR, "日结单_资金曲线_daily_equity.xlsx")
            daily_eq.to_excel(out_eq)
            print(f"\n✅ 已导出资金曲线（按交易日）：{out_eq}")
            print("资金曲线预览：")
            print(daily_eq.tail())

            # 同时写一份风控配置给其他脚本联动（JSON）
            last_date = daily_eq.index[-1]        # Timestamp
            last_equity = float(daily_eq["Equity"].iloc[-1])
            max_dd = float(metrics["max_drawdown"])
            sharpe = float(metrics["sharpe"])

            DAILY_LOSS_LIMIT = last_equity * 0.02      # 建议单日最大亏损 2%
            POINT_VALUE = 15                           # AG 每点价值（元/手）
            RISK_PER_TRADE = 0.005                     # 单笔风险 0.5% 资金
            TRAIL_STEP_POINTS = 40                     # 和日内脚本保持一致

            max_lot_suggest = max(
                1,
                int(last_equity * RISK_PER_TRADE / (TRAIL_STEP_POINTS * POINT_VALUE))
            )

            risk_profile = {
                "last_trade_date": last_date.strftime("%Y-%m-%d"),
                "last_equity": last_equity,
                "max_drawdown": max_dd,
                "sharpe": sharpe,
                "daily_loss_limit_suggest": DAILY_LOSS_LIMIT,
                "max_lot_suggest": max_lot_suggest,
            }

            risk_path = os.path.join(REPORT_DIR, "risk_profile.json")
            try:
                with open(risk_path, "w", encoding="utf-8") as f:
                    json.dump(risk_profile, f, ensure_ascii=False, indent=2)
                print(f"✅ 已导出风险配置供其他脚本联动：{risk_path}")
            except Exception as e:
                print(f"⚠ 写入 risk_profile.json 失败：{e}")


    # 3）盈利分布 & Profit Factor（全品种）
    pl_all = round_df["NetPL"]
    wins_all = pl_all[pl_all > 0]
    losses_all = pl_all[pl_all < 0]
    if not pl_all.empty:
        print("\n===== 📊 盈利分布（每笔完整交易） =====")
        print(f"总笔数：{len(pl_all)}, 胜率：{(len(wins_all)/len(pl_all))*100:.2f}%")
        print(f"单笔平均盈亏：{pl_all.mean():.2f}，标准差：{pl_all.std(ddof=1):.2f}")
        q = pl_all.quantile([0.1, 0.25, 0.5, 0.75, 0.9])
        print("分位数(净盈亏)：")
        print(q)
        if not losses_all.empty:
            pf_all = wins_all.sum() / abs(losses_all.sum())
            print(f"全账户 Profit Factor：{pf_all:.2f}")
        else:
            print("全账户 Profit Factor：无亏损交易，视为无穷大。")

    # 4）AG 品种交易风格分析
    ag_style = analyze_ag_style(trades_df, round_df)
    if ag_style:
        print("\n===== 🧠 AG 品种交易风格分析 =====")
        print(f"AG 完整交易笔数：{len(round_df[round_df['Instrument'].str.startswith('ag')])}")
        print(f"胜率：{ag_style['win_rate']*100:.2f}%")
        print(f"平均盈利单：{ag_style['avg_win']:.2f}")
        print(f"平均亏损单：{ag_style['avg_loss']:.2f}")
        print(f"AG Profit Factor：{ag_style['profit_factor']:.2f}")
        print(f"日内平仓比例：{ag_style['intraday_ratio']*100:.2f}%")
        print("\n多空表现（基于 NetPL）：")
        print(ag_style["dir_summary"])
        if ag_style["num_labelled_opens"] > 0:
            print(
                f"\n按“当日 VWAP”粗略统计："
                f"{ag_style['chasing_ratio']*100:.2f}% 的开仓属于追涨/杀跌，"
                f"{(1-ag_style['chasing_ratio'])*100:.2f}% 属于逆势/抄底。"
            )
        else:
            print("\n暂未能对 AG 开仓做“追涨/逆势”标记（可能样本过少）。")

    # 5）可选：导出到 Excel 方便你再做深度分析
    out_trades = os.path.join(REPORT_DIR, "日结单_成交明细_原始汇总.xlsx")
    out_round  = os.path.join(REPORT_DIR, "日结单_完整交易_roundtrips.xlsx")
    try:
        trades_df.to_excel(out_trades, index=False)
        round_df.to_excel(out_round, index=False)
        print(f"\n✅ 已导出原始成交明细：{out_trades}")
        print(f"✅ 已导出完整交易明细：{out_round}")
    except Exception as e:
        print(f"\n⚠ 导出 Excel 失败：{e}")


if __name__ == "__main__":
    main()
