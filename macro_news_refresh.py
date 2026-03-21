# -*- coding: utf-8 -*-
"""
沪银宏观新闻刷新器

职责：
1. 抓取国内外白银/沪银相关新闻
2. 计算宏观偏多偏空分数
3. 写入独立宏观状态文件
4. 可选写入 MySQL
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import time
from types import SimpleNamespace

BASE_DIR = os.path.dirname(__file__)
MACRO_STATE_PATH = os.path.join(BASE_DIR, "macro_news_state.json")
LOG_PATH = os.path.join(BASE_DIR, "ag_realtime_signaler.log")

MYSQL_ENABLED = os.getenv("SILVER_NEWS_ENABLE_MYSQL", "0").lower() in {"1", "true", "yes", "on"}
MYSQL_HOST = os.getenv("SILVER_NEWS_MYSQL_HOST", "127.0.0.1")
MYSQL_PORT = int(os.getenv("SILVER_NEWS_MYSQL_PORT", "3306"))
MYSQL_USER = os.getenv("SILVER_NEWS_MYSQL_USER", "root")
MYSQL_PASSWORD = os.getenv("SILVER_NEWS_MYSQL_PASSWORD", "")
MYSQL_DB = os.getenv("SILVER_NEWS_MYSQL_DB", "silver_news")
ASSET = "AG2606"
NEWS_LIMIT = 12
INTRADAY_INTERVAL_SECONDS = 30 * 60
OFFHOURS_INTERVAL_SECONDS = 2 * 60 * 60

MARKET_WINDOWS = [
    ((9, 0), (10, 15)),
    ((10, 30), (11, 30)),
    ((13, 30), (15, 0)),
    ((21, 0), (23, 59)),
    ((0, 0), (2, 30)),
]


def log(message: str) -> None:
    timestamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{timestamp}] {message}"
    print(line)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def in_market_hours(now: dt.datetime) -> bool:
    current = now.time()
    for (sh, sm), (eh, em) in MARKET_WINDOWS:
        start = dt.time(sh, sm)
        end = dt.time(eh, em)
        if start <= current <= end:
            return True
    return False


def next_interval_seconds(now: dt.datetime) -> int:
    return INTRADAY_INTERVAL_SECONDS if in_market_hours(now) else OFFHOURS_INTERVAL_SECONDS


def default_macro_state() -> dict:
    return {
        "asset": ASSET,
        "last_refresh": None,
        "bias": "中性",
        "score": 0.0,
        "confidence": "低",
        "summary": "尚未刷新宏观新闻。",
        "news_score": 0.0,
        "slv_inventory_score": 0.0,
        "slv_inventory_bias": "中性",
        "slv_inventory_summary": "尚未生成 SLV 持仓因子。",
        "slv_inventory_titles": [],
        "slv_inventory_current": None,
        "slv_inventory_previous": None,
        "slv_inventory_change": None,
        "slv_inventory_change_pct": None,
        "slv_inventory_date": None,
        "slv_inventory_direction": "flat",
        "slv_inventory_source_url": None,
        "news_count": 0,
        "top_bullish_titles": [],
        "top_bearish_titles": [],
        "error": None,
    }


def save_macro_state(state: dict) -> None:
    with open(MACRO_STATE_PATH, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def refresh_once() -> None:
    import silver_news_signal as sns

    log(f"=== {ASSET} 宏观新闻刷新 {dt.date.today()} ===")
    state = default_macro_state()
    try:
        items = sns.fetch_all_news(limit=NEWS_LIMIT)
        view = sns.overall_view(items)
        bullish_titles = [item.title for item in sorted([it for it in items if it.score > 0], key=lambda x: x.score, reverse=True)[:3]]
        bearish_titles = [item.title for item in sorted([it for it in items if it.score < 0], key=lambda x: x.score)[:3]]

        state.update(
            {
                "last_refresh": dt.datetime.now().isoformat(timespec="seconds"),
                "bias": view["bias"],
                "score": view["score"],
                "news_score": view.get("news_score", view["score"]),
                "confidence": view["confidence"],
                "summary": view["summary"],
                "slv_inventory_score": view.get("slv_inventory_score", 0.0),
                "slv_inventory_bias": view.get("slv_inventory_bias", "中性"),
                "slv_inventory_summary": view.get("slv_inventory_summary", "最近没有足够明确的SLV持仓线索。"),
                "slv_inventory_titles": view.get("slv_inventory_titles", []),
                "slv_inventory_current": view.get("slv_inventory_current"),
                "slv_inventory_previous": view.get("slv_inventory_previous"),
                "slv_inventory_change": view.get("slv_inventory_change"),
                "slv_inventory_change_pct": view.get("slv_inventory_change_pct"),
                "slv_inventory_date": view.get("slv_inventory_date"),
                "slv_inventory_direction": view.get("slv_inventory_direction", "flat"),
                "slv_inventory_source_url": view.get("slv_inventory_source_url"),
                "news_count": len(items),
                "top_bullish_titles": bullish_titles,
                "top_bearish_titles": bearish_titles,
                "error": None,
            }
        )

        if MYSQL_ENABLED:
            args = SimpleNamespace(
                mysql_host=MYSQL_HOST,
                mysql_port=MYSQL_PORT,
                mysql_user=MYSQL_USER,
                mysql_password=MYSQL_PASSWORD,
                mysql_db=MYSQL_DB,
                asset=ASSET,
            )
            sns.persist_to_mysql(items, view, args)

        save_macro_state(state)
        log(f"宏观刷新完成: bias={view['bias']} | score={view['score']} | confidence={view['confidence']} | news={len(items)}")
    except Exception as exc:
        state["last_refresh"] = dt.datetime.now().isoformat(timespec="seconds")
        state["error"] = str(exc)
        save_macro_state(state)
        log(f"宏观新闻刷新失败: {exc}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--daemon", action="store_true", help="持续运行：盘中 30 分钟刷新一次，盘外 2 小时刷新一次")
    args = parser.parse_args()

    if not args.daemon:
        refresh_once()
        return

    while True:
        refresh_once()
        now = dt.datetime.now()
        interval = next_interval_seconds(now)
        next_run = now + dt.timedelta(seconds=interval)
        label = "盘中30分钟" if interval == INTRADAY_INTERVAL_SECONDS else "盘外2小时"
        log(f"下一次宏观刷新: {next_run.strftime('%Y-%m-%d %H:%M:%S')} | 调度={label}")
        time.sleep(interval)


if __name__ == "__main__":
    main()
