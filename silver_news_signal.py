# -*- coding: utf-8 -*-
"""
沪银新闻信号程序

功能：
1. 搜索国内外与沪银/白银相关的新闻
2. 基于关键词与宏观逻辑给出利多/利空评分
3. 输出一份简洁的观点报告
4. 可选将新闻、打分和宏观快照写入 MySQL

说明：
- 默认使用 Google News RSS 搜索，适合个人监控用途。
- 这是启发式规则模型，不是投资建议。
"""

from __future__ import annotations

import argparse
import dataclasses
import datetime as dt
import email.utils
import hashlib
import html
import json
import re
import sys
import textwrap
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterable
from urllib.parse import quote_plus

import requests
try:
    import cloudscraper
except ImportError:
    cloudscraper = None

try:
    import pymysql
    from pymysql.cursors import DictCursor
except ImportError:
    pymysql = None
    DictCursor = None


USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

DEFAULT_TIMEOUT = 12
DEFAULT_OUTPUT = "silver_news_report.md"
DEFAULT_DB_NAME = "silver_news"
DEFAULT_ASSET = "AG0"
MODEL_VERSION = "rules_v1"
MM_SLV_URL = "https://sc.macromicro.me/series/7618/silver-ishare-silver-trust-etf-tonnes"
BASE_DIR = Path(__file__).resolve().parent
SLV_CACHE_PATH = BASE_DIR / "slv_inventory_cache.json"
SLV_RETRY_HOURS = 4

DOMESTIC_QUERIES = [
    "沪银 白银期货 when:7d",
    "白银 光伏 工业需求 when:7d",
    "人民币 贵金属 白银 when:7d",
    "白银ETF 持仓 增减 when:7d",
]

GLOBAL_QUERIES = [
    "silver price COMEX LBMA when:7d",
    "silver Fed dollar yields when:7d",
    "silver ETF demand supply when:7d",
    "SLV holdings silver ETF inflow outflow when:7d",
    "iShares Silver Trust holdings when:7d",
]

SLV_ENTITY_KEYWORDS = (
    "slv",
    "ishares silver trust",
    "silver etf",
    "white metal etf",
    "白银etf",
    "白银 etf",
)

SLV_POSITIVE_KEYWORDS = {
    "slv holdings rise": 1.8,
    "slv holdings increase": 1.8,
    "slv inventory falls": 1.6,
    "slv inflow": 1.6,
    "silver etf inflow": 1.4,
    "silver etf holdings rise": 1.6,
    "ishares silver trust holdings rise": 1.8,
    "白银etf增持": 1.8,
    "白银etf持仓增加": 1.8,
    "白银etf净流入": 1.5,
    "slv adds": 1.4,
}

SLV_NEGATIVE_KEYWORDS = {
    "slv holdings fall": 1.8,
    "slv holdings decrease": 1.8,
    "slv inventory builds": 1.6,
    "slv outflow": 1.6,
    "silver etf outflow": 1.4,
    "silver etf holdings fall": 1.6,
    "ishares silver trust holdings fall": 1.8,
    "白银etf减持": 1.8,
    "白银etf持仓下降": 1.8,
    "白银etf净流出": 1.5,
    "slv sheds": 1.4,
}

POSITIVE_KEYWORDS = {
    "降息": 2.2,
    "宽松": 1.8,
    "通胀升温": 1.7,
    "避险": 1.8,
    "地缘冲突": 1.5,
    "美元走弱": 2.3,
    "美元回落": 2.0,
    "美债收益率下行": 2.2,
    "白银短缺": 2.4,
    "供应短缺": 2.0,
    "需求增长": 1.8,
    "工业需求改善": 1.8,
    "光伏需求": 1.9,
    "太阳能需求": 1.9,
    "ETF增持": 1.7,
    "净流入": 1.3,
    "silver rally": 1.8,
    "silver rises": 1.5,
    "fed cuts": 2.3,
    "rate cut": 2.1,
    "dollar weakens": 2.2,
    "yields fall": 2.0,
    "safe haven": 1.5,
    "supply deficit": 2.3,
    "industrial demand": 1.6,
    "solar demand": 1.8,
    "etf inflow": 1.5,
}

NEGATIVE_KEYWORDS = {
    "加息": 2.4,
    "鹰派": 1.7,
    "美元走强": 2.3,
    "美元上涨": 2.0,
    "美债收益率上行": 2.2,
    "库存增加": 1.8,
    "需求疲弱": 2.0,
    "工业放缓": 1.7,
    "经济衰退担忧缓解": 1.1,
    "风险偏好回升": 1.0,
    "ETF减持": 1.8,
    "净流出": 1.3,
    "silver falls": 1.6,
    "silver drops": 1.8,
    "fed hike": 2.4,
    "higher for longer": 2.0,
    "dollar strengthens": 2.2,
    "yields rise": 2.0,
    "inventory builds": 1.7,
    "weak demand": 1.9,
    "outflow": 1.2,
}

IMPORTANT_THEMES = {
    "美元": 0.8,
    "美债": 0.8,
    "利率": 0.9,
    "通胀": 0.8,
    "白银": 1.0,
    "沪银": 1.2,
    "贵金属": 0.6,
    "工业需求": 0.9,
    "光伏": 1.0,
    "ETF": 0.7,
    "持仓": 0.8,
    "库存": 0.8,
    "dollar": 0.8,
    "yield": 0.8,
    "silver": 1.0,
    "slv": 1.0,
    "holdings": 0.8,
    "inventory": 0.8,
    "fed": 0.9,
    "rates": 0.8,
    "solar": 1.0,
    "etf": 0.7,
}

SCHEMA_SQL = """
CREATE DATABASE IF NOT EXISTS `{db_name}` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE `{db_name}`;

CREATE TABLE IF NOT EXISTS news_items (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    content_hash CHAR(64) NOT NULL,
    related_asset VARCHAR(32) NOT NULL DEFAULT 'AG0',
    title VARCHAR(1024) NOT NULL,
    summary TEXT NULL,
    url VARCHAR(2048) NOT NULL,
    source VARCHAR(255) NULL,
    region VARCHAR(32) NULL,
    language_code VARCHAR(16) NULL,
    query_text VARCHAR(255) NULL,
    published_at DATETIME NULL,
    fetched_at DATETIME NOT NULL,
    raw_payload JSON NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_news_items_content_hash (content_hash),
    KEY idx_news_items_asset_published (related_asset, published_at),
    KEY idx_news_items_fetched_at (fetched_at),
    KEY idx_news_items_source (source)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS news_scores (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    news_id BIGINT UNSIGNED NOT NULL,
    scored_at DATETIME NOT NULL,
    model_version VARCHAR(64) NOT NULL,
    score DECIMAL(10,3) NOT NULL,
    bias ENUM('bullish','bearish','neutral') NOT NULL,
    confidence ENUM('low','medium','high') NOT NULL,
    recency_weight DECIMAL(10,4) NOT NULL,
    theme_weight DECIMAL(10,4) NOT NULL,
    keyword_hits JSON NULL,
    reason_text TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    UNIQUE KEY uk_news_scores_once (news_id, model_version, scored_at),
    KEY idx_news_scores_scored_at (scored_at),
    KEY idx_news_scores_bias (bias),
    CONSTRAINT fk_news_scores_news_id FOREIGN KEY (news_id) REFERENCES news_items (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS macro_snapshots (
    id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    snapshot_time DATETIME NOT NULL,
    asset VARCHAR(32) NOT NULL,
    model_version VARCHAR(64) NOT NULL,
    macro_score DECIMAL(10,3) NOT NULL,
    macro_bias VARCHAR(32) NOT NULL,
    confidence VARCHAR(16) NOT NULL,
    bullish_count INT NOT NULL DEFAULT 0,
    bearish_count INT NOT NULL DEFAULT 0,
    neutral_count INT NOT NULL DEFAULT 0,
    total_news_count INT NOT NULL DEFAULT 0,
    top_bullish_news_ids JSON NULL,
    top_bearish_news_ids JSON NULL,
    summary_text TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_macro_snapshots_asset_time (asset, snapshot_time),
    KEY idx_macro_snapshots_bias (macro_bias)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
"""


@dataclasses.dataclass
class NewsItem:
    title: str
    summary: str
    link: str
    source: str
    published_at: dt.datetime | None
    region: str
    query: str
    score: float = 0.0
    reasons: list[str] = dataclasses.field(default_factory=list)

    @property
    def text(self) -> str:
        return f"{self.title}\n{self.summary}".strip()


@dataclasses.dataclass
class MacroFactor:
    name: str
    score: float
    bias: str
    summary: str
    matched_titles: list[str] = dataclasses.field(default_factory=list)
    current_value: float | None = None
    previous_value: float | None = None
    change_value: float | None = None
    change_pct: float | None = None
    as_of_date: str | None = None
    direction: str = "flat"
    source_url: str = MM_SLV_URL


def console_safe(value: object) -> str:
    text = str(value)
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    return text.encode(encoding, errors="replace").decode(encoding, errors="replace")


def normalize_text(value: str) -> str:
    value = html.unescape(value or "")
    value = re.sub(r"<[^>]+>", " ", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def fetch_google_news_rss(query: str, market: str, language: str, geo: str, ceid: str) -> list[NewsItem]:
    url = (
        "https://news.google.com/rss/search?"
        f"q={quote_plus(query)}&hl={language}&gl={geo}&ceid={ceid}"
    )
    headers = {"User-Agent": USER_AGENT}
    response = requests.get(url, headers=headers, timeout=DEFAULT_TIMEOUT)
    response.raise_for_status()

    root = ET.fromstring(response.content)
    items: list[NewsItem] = []
    for node in root.findall("./channel/item"):
        raw_title = normalize_text(node.findtext("title", default=""))
        description = normalize_text(node.findtext("description", default=""))
        link = normalize_text(node.findtext("link", default=""))
        source = normalize_text(node.findtext("source", default="Google News"))
        published_raw = normalize_text(node.findtext("pubDate", default=""))
        published_at = parse_pub_date(published_raw)
        title, title_source = split_google_title(raw_title)
        final_source = source or title_source or "Google News"
        if not title and raw_title:
            title = raw_title
        if not title or not link:
            continue
        items.append(
            NewsItem(
                title=title,
                summary=description,
                link=link,
                source=final_source,
                published_at=published_at,
                region=market,
                query=query,
            )
        )
    return items


def split_google_title(raw_title: str) -> tuple[str, str]:
    if " - " not in raw_title:
        return raw_title, ""
    title, source = raw_title.rsplit(" - ", 1)
    return title.strip(), source.strip()


def parse_pub_date(value: str) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = email.utils.parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except (TypeError, ValueError, IndexError):
        return None


def deduplicate(items: Iterable[NewsItem]) -> list[NewsItem]:
    seen: set[str] = set()
    deduped: list[NewsItem] = []
    for item in items:
        key = normalize_text(re.sub(r"https?://", "", item.link.lower()))
        if not key:
            key = normalize_text(item.title.lower())
        if key in seen:
            continue
        seen.add(key)
        deduped.append(item)
    return deduped


def hours_since(published_at: dt.datetime | None) -> float:
    if published_at is None:
        return 72.0
    now = dt.datetime.now(dt.timezone.utc)
    return max((now - published_at).total_seconds() / 3600.0, 0.0)


def recency_weight(item: NewsItem) -> float:
    age_hours = hours_since(item.published_at)
    if age_hours <= 12:
        return 1.35
    if age_hours <= 24:
        return 1.2
    if age_hours <= 72:
        return 1.0
    if age_hours <= 168:
        return 0.75
    return 0.5


def theme_weight(text: str) -> float:
    lower = text.lower()
    score = 1.0
    for keyword, weight in IMPORTANT_THEMES.items():
        if keyword.lower() in lower:
            score += weight
    return min(score, 3.0)


def score_text(text: str) -> tuple[float, list[str]]:
    lower = text.lower()
    score = 0.0
    reasons: list[str] = []

    for keyword, weight in POSITIVE_KEYWORDS.items():
        if keyword.lower() in lower:
            score += weight
            reasons.append(f"利多:{keyword}")

    for keyword, weight in NEGATIVE_KEYWORDS.items():
        if keyword.lower() in lower:
            score -= weight
            reasons.append(f"利空:{keyword}")

    return score, reasons


def item_confidence(item: NewsItem) -> str:
    absolute_score = abs(item.score)
    if absolute_score >= 4:
        return "high"
    if absolute_score >= 1.5:
        return "medium"
    return "low"


def item_bias(item: NewsItem) -> str:
    if item.score > 0:
        return "bullish"
    if item.score < 0:
        return "bearish"
    return "neutral"


def evaluate_items(items: list[NewsItem]) -> list[NewsItem]:
    evaluated: list[NewsItem] = []
    for item in items:
        base_score, reasons = score_text(item.text)
        multiplier = recency_weight(item) * theme_weight(item.text)
        item.score = round(base_score * multiplier, 3)
        item.reasons = reasons[:6]
        evaluated.append(item)
    return evaluated


def load_slv_cache() -> dict[str, object]:
    if not SLV_CACHE_PATH.exists():
        return {}
    try:
        return json.loads(SLV_CACHE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_slv_cache(cache: dict[str, object]) -> None:
    SLV_CACHE_PATH.write_text(
        json.dumps(cache, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def parse_iso_datetime(value: object) -> dt.datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return dt.datetime.fromisoformat(value)
    except ValueError:
        return None


def should_fetch_slv_snapshot(cache: dict[str, object]) -> bool:
    now = dt.datetime.now()
    cached_snapshot = cache.get("snapshot") if isinstance(cache.get("snapshot"), dict) else None
    cached_as_of = None
    if cached_snapshot:
        try:
            cached_as_of = dt.date.fromisoformat(str(cached_snapshot.get("as_of_date")))
        except (TypeError, ValueError):
            cached_as_of = None

    # Daily holdings data is typically published with a one-day lag.
    # Only stop retrying for the day after we have at least yesterday's data.
    latest_expected_date = now.date() - dt.timedelta(days=1)
    last_success_at = parse_iso_datetime(cache.get("last_success_at"))
    if (
        last_success_at
        and last_success_at.date() == now.date()
        and cached_as_of is not None
        and cached_as_of >= latest_expected_date
    ):
        return False

    last_attempt_at = parse_iso_datetime(cache.get("last_attempt_at"))
    if last_attempt_at and now - last_attempt_at < dt.timedelta(hours=SLV_RETRY_HOURS):
        return False

    return True


def fetch_macromicro_slv_snapshot() -> dict[str, object] | None:
    cache = load_slv_cache()
    cached_snapshot = cache.get("snapshot")

    if not should_fetch_slv_snapshot(cache):
        return cached_snapshot if isinstance(cached_snapshot, dict) else None

    cache["last_attempt_at"] = dt.datetime.now().isoformat(timespec="seconds")
    save_slv_cache(cache)

    if cloudscraper is None:
        return cached_snapshot if isinstance(cached_snapshot, dict) else None

    try:
        scraper = cloudscraper.create_scraper(
            browser={"browser": "chrome", "platform": "windows", "mobile": False}
        )
        response = scraper.get(MM_SLV_URL, timeout=DEFAULT_TIMEOUT + 8)
        response.raise_for_status()

        page = re.sub(r"<(script|style)\b[^>]*>.*?</\1>", " ", response.text, flags=re.I | re.S)
        text = html.unescape(re.sub(r"<[^>]+>", "\n", page))
        text = re.sub(r"[ \t\r\f\v]+", " ", text)
        text = re.sub(r"\n+", "\n", text)

        patterns = [
            re.compile(
                r"最新数据\s+iShares-白银ETF\[SLV\]-持仓量\(吨\)\s+"
                r"(\d{4}-\d{2}-\d{2})\s+([0-9,]+\.\d+)\s+([0-9,]+\.\d+)",
                re.S,
            ),
            re.compile(
                r"Latest Data\s+iShares- Silver ETF \[SLV\] - Holdings \(Tonnes\)\s+"
                r"(\d{4}-\d{2}-\d{2})\s+([0-9,]+\.\d+)\s+([0-9,]+\.\d+)",
                re.S | re.I,
            ),
        ]

        match = None
        for pattern in patterns:
            match = pattern.search(text)
            if match:
                break

        if not match:
            raise ValueError("无法从 MacroMicro 页面解析 SLV 持仓数据")

        as_of_date, current_raw, previous_raw = match.groups()
        current_value = float(current_raw.replace(",", ""))
        previous_value = float(previous_raw.replace(",", ""))
        change_value = round(current_value - previous_value, 2)
        change_pct = round((change_value / previous_value) * 100.0, 4) if previous_value else 0.0

        if change_value > 0:
            direction = "up"
        elif change_value < 0:
            direction = "down"
        else:
            direction = "flat"

        snapshot = {
            "as_of_date": as_of_date,
            "current_value": current_value,
            "previous_value": previous_value,
            "change_value": change_value,
            "change_pct": change_pct,
            "direction": direction,
            "source_url": MM_SLV_URL,
        }
        cache["last_success_at"] = dt.datetime.now().isoformat(timespec="seconds")
        cache["snapshot"] = snapshot
        save_slv_cache(cache)
        return snapshot
    except Exception:
        if isinstance(cached_snapshot, dict):
            return cached_snapshot
        raise


def mentions_slv_inventory(text: str) -> bool:
    lower = text.lower()
    has_entity = any(keyword in lower for keyword in SLV_ENTITY_KEYWORDS)
    has_inventory_context = any(keyword in lower for keyword in ("holding", "holdings", "inventory", "inflow", "outflow", "持仓", "库存", "增持", "减持", "净流入", "净流出"))
    return has_entity and has_inventory_context


def score_slv_inventory_text(text: str) -> tuple[float, list[str]]:
    lower = text.lower()
    score = 0.0
    reasons: list[str] = []

    for keyword, weight in SLV_POSITIVE_KEYWORDS.items():
        if keyword.lower() in lower:
            score += weight
            reasons.append(f"SLV利多:{keyword}")

    for keyword, weight in SLV_NEGATIVE_KEYWORDS.items():
        if keyword.lower() in lower:
            score -= weight
            reasons.append(f"SLV利空:{keyword}")

    return score, reasons


def compute_slv_inventory_factor(items: list[NewsItem]) -> MacroFactor:
    matched: list[tuple[float, str]] = []
    news_score = 0.0

    for item in items:
        if not mentions_slv_inventory(item.text):
            continue
        raw_score, reasons = score_slv_inventory_text(item.text)
        if raw_score == 0:
            continue
        weighted_score = raw_score * min(recency_weight(item), 1.35)
        news_score += weighted_score
        reason_text = "、".join(reasons[:3]) if reasons else "SLV持仓相关新闻"
        matched.append((weighted_score, f"{item.title}（{reason_text}）"))

    live_snapshot = None
    live_score = 0.0
    try:
        live_snapshot = fetch_macromicro_slv_snapshot()
    except Exception:
        live_snapshot = None

    if live_snapshot:
        change_pct = abs(float(live_snapshot["change_pct"]))
        score_unit = 0.8
        if change_pct >= 0.5:
            score_unit = 2.4
        elif change_pct >= 0.2:
            score_unit = 1.6
        elif change_pct >= 0.05:
            score_unit = 1.0

        direction = str(live_snapshot["direction"])
        live_score = score_unit if direction == "up" else -score_unit if direction == "down" else 0.0

    capped_score = round(max(min(news_score + live_score, 6.0), -6.0), 3)
    matched_titles = [title for _, title in sorted(matched, key=lambda pair: abs(pair[0]), reverse=True)[:3]]

    if capped_score >= 1.5:
        bias = "偏多"
    elif capped_score <= -1.5:
        bias = "偏空"
    else:
        bias = "中性"

    live_text = ""
    if live_snapshot:
        direction_text = {"up": "上升", "down": "下降", "flat": "持平"}[str(live_snapshot["direction"])]
        live_text = (
            f"MacroMicro {live_snapshot['as_of_date']} 持仓 {live_snapshot['current_value']:,.2f} 吨，"
            f"前值 {live_snapshot['previous_value']:,.2f} 吨，"
            f"日变动 {live_snapshot['change_value']:+,.2f} 吨 ({live_snapshot['change_pct']:+.3f}%)，"
            f"方向{direction_text}。"
        )

    if matched_titles:
        summary = f"SLV持仓因子 {capped_score:+.2f}，当前判断{bias}。{live_text}参考线索：" + "；".join(matched_titles) + "。"
    elif live_text:
        summary = f"SLV持仓因子 {capped_score:+.2f}，当前判断{bias}。{live_text}"
    else:
        summary = "最近新闻里没有足够明确的SLV持仓增减线索，SLV持仓因子暂按中性处理。"

    return MacroFactor(
        name="SLV持仓因子",
        score=capped_score,
        bias=bias,
        summary=summary,
        matched_titles=matched_titles,
        current_value=None if not live_snapshot else float(live_snapshot["current_value"]),
        previous_value=None if not live_snapshot else float(live_snapshot["previous_value"]),
        change_value=None if not live_snapshot else float(live_snapshot["change_value"]),
        change_pct=None if not live_snapshot else float(live_snapshot["change_pct"]),
        as_of_date=None if not live_snapshot else str(live_snapshot["as_of_date"]),
        direction="flat" if not live_snapshot else str(live_snapshot["direction"]),
        source_url=MM_SLV_URL,
    )


def overall_view(items: list[NewsItem]) -> dict[str, object]:
    slv_factor = compute_slv_inventory_factor(items)

    if not items:
        return {
            "bias": "中性",
            "score": 0.0,
            "news_score": 0.0,
            "slv_inventory_score": slv_factor.score,
            "slv_inventory_bias": slv_factor.bias,
            "slv_inventory_summary": slv_factor.summary,
            "slv_inventory_current": slv_factor.current_value,
            "slv_inventory_previous": slv_factor.previous_value,
            "slv_inventory_change": slv_factor.change_value,
            "slv_inventory_change_pct": slv_factor.change_pct,
            "slv_inventory_date": slv_factor.as_of_date,
            "slv_inventory_direction": slv_factor.direction,
            "slv_inventory_source_url": slv_factor.source_url,
            "confidence": "低",
            "summary": "没有抓到可用新闻，无法生成有效判断。",
        }

    total_news_score = sum(item.score for item in items)
    total_score = total_news_score + slv_factor.score
    abs_score = sum(abs(item.score) for item in items) + abs(slv_factor.score)
    bullish = [item for item in items if item.score > 0]
    bearish = [item for item in items if item.score < 0]

    if total_score >= 8:
        bias = "偏多"
    elif total_score >= 2:
        bias = "轻微偏多"
    elif total_score <= -8:
        bias = "偏空"
    elif total_score <= -2:
        bias = "轻微偏空"
    else:
        bias = "中性"

    if abs_score >= 18:
        confidence = "高"
    elif abs_score >= 8:
        confidence = "中"
    else:
        confidence = "低"

    dominant_drivers = build_driver_summary(bullish, bearish)
    summary = (
        f"新闻主分 {total_news_score:.2f}，SLV持仓因子 {slv_factor.score:+.2f}，合计 {total_score:.2f}，"
        f"当前结论为{bias}，置信度{confidence}。{dominant_drivers}{slv_factor.summary}"
    )
    return {
        "bias": bias,
        "score": round(total_score, 3),
        "news_score": round(total_news_score, 3),
        "slv_inventory_score": slv_factor.score,
        "slv_inventory_bias": slv_factor.bias,
        "slv_inventory_summary": slv_factor.summary,
        "slv_inventory_titles": slv_factor.matched_titles,
        "slv_inventory_current": slv_factor.current_value,
        "slv_inventory_previous": slv_factor.previous_value,
        "slv_inventory_change": slv_factor.change_value,
        "slv_inventory_change_pct": slv_factor.change_pct,
        "slv_inventory_date": slv_factor.as_of_date,
        "slv_inventory_direction": slv_factor.direction,
        "slv_inventory_source_url": slv_factor.source_url,
        "confidence": confidence,
        "summary": summary,
    }


def build_driver_summary(bullish: list[NewsItem], bearish: list[NewsItem]) -> str:
    top_bullish = sorted(bullish, key=lambda x: x.score, reverse=True)[:2]
    top_bearish = sorted(bearish, key=lambda x: x.score)[:2]

    bull_text = "；".join(item.title for item in top_bullish) if top_bullish else "暂无明显利多驱动"
    bear_text = "；".join(item.title for item in top_bearish) if top_bearish else "暂无明显利空驱动"
    return f"主要利多：{bull_text}。主要利空：{bear_text}。"


def render_markdown(items: list[NewsItem], view: dict[str, object]) -> str:
    local_time = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    bullish = sorted([item for item in items if item.score > 0], key=lambda x: x.score, reverse=True)
    bearish = sorted([item for item in items if item.score < 0], key=lambda x: x.score)
    neutral = sorted([item for item in items if item.score == 0], key=lambda x: hours_since(x.published_at))

    lines = [
        "# 沪银新闻信号报告",
        "",
        f"- 生成时间: {local_time}",
        f"- 观点: **{view['bias']}**",
        f"- 综合得分: **{view['score']}**",
        f"- 新闻主分: **{view.get('news_score', view['score'])}**",
        f"- SLV持仓因子: **{view.get('slv_inventory_score', 0.0):+.3f}**",
        f"- 置信度: **{view['confidence']}**",
        f"- 说明: {view['summary']}",
        "",
        "## 结论解读",
        "",
        explain_bias(str(view["bias"])),
        "",
        "## SLV持仓因子",
        "",
        str(view.get("slv_inventory_summary", "最近没有足够明确的SLV持仓线索。")),
        "",
        "## 重点利多新闻",
        "",
    ]

    if bullish:
        lines.extend(render_item_block(bullish[:8]))
    else:
        lines.append("- 暂无高置信利多新闻")

    lines.extend(["", "## 重点利空新闻", ""])
    if bearish:
        lines.extend(render_item_block(bearish[:8]))
    else:
        lines.append("- 暂无高置信利空新闻")

    lines.extend(["", "## 中性或待观察", ""])
    if neutral:
        lines.extend(render_item_block(neutral[:6]))
    else:
        lines.append("- 暂无")

    lines.extend(
        [
            "",
            "## 方法说明",
            "",
            "- 国内与国际新闻分别搜索，再合并去重。",
            "- 根据利率、美元、收益率、工业需求、ETF资金流等关键词打分。",
            "- 单独提取SLV/iShares Silver Trust持仓增减相关新闻，作为额外宏观因子并入总分。",
            "- 越新的新闻权重越高，和白银直接相关的主题权重更高。",
            "- 这是规则引擎，不代替你的盘面、库存、持仓和技术面判断。",
        ]
    )
    return "\n".join(lines).strip() + "\n"


def explain_bias(bias: str) -> str:
    mapping = {
        "偏多": "新闻流整体更支持沪银上涨，适合把它当作多头背景信息，但不能单独替代入场信号。",
        "轻微偏多": "利多略占优，说明新闻面支持上涨，但优势还不够强，最好结合盘中强弱确认。",
        "中性": "新闻面没有形成清晰方向，价格更可能受技术面、资金面和突发事件驱动。",
        "轻微偏空": "利空略占优，说明新闻面对沪银有压制，但力度一般，仍需观察后续增量信息。",
        "偏空": "新闻流整体更支持沪银下跌或承压，适合把它当作空头背景信息。",
    }
    return mapping.get(bias, "新闻流没有形成明确方向。")


def render_item_block(items: list[NewsItem]) -> list[str]:
    lines: list[str] = []
    for item in items:
        published_text = (
            item.published_at.astimezone().strftime("%Y-%m-%d %H:%M")
            if item.published_at
            else "未知时间"
        )
        reasons = "、".join(item.reasons) if item.reasons else "未命中明确关键词"
        lines.append(f"- 分数 `{item.score:+.2f}` | {item.region} | {item.source} | {published_text}")
        lines.append(f"  [{item.title}]({item.link})")
        if item.summary:
            lines.append(f"  摘要: {item.summary}")
        lines.append(f"  理由: {reasons}")
    return lines


def fetch_all_news(limit: int) -> list[NewsItem]:
    items: list[NewsItem] = []
    failures: list[str] = []

    for query in DOMESTIC_QUERIES:
        try:
            items.extend(fetch_google_news_rss(query, market="国内", language="zh-CN", geo="CN", ceid="CN:zh-Hans"))
        except Exception as exc:
            failures.append(f"国内查询失败: {query} -> {exc}")

    for query in GLOBAL_QUERIES:
        try:
            items.extend(fetch_google_news_rss(query, market="国际", language="en-US", geo="US", ceid="US:en"))
        except Exception as exc:
            failures.append(f"国际查询失败: {query} -> {exc}")

    items = deduplicate(items)
    items = evaluate_items(items)
    items = sorted(items, key=lambda x: (abs(x.score), -hours_since(x.published_at)), reverse=True)

    if failures:
        print(console_safe("以下新闻源请求失败，但程序会继续输出结果："))
        for failure in failures:
            print(console_safe(f"- {failure}"))

    return items[:limit]


def save_json_snapshot(items: list[NewsItem], output_path: Path) -> Path:
    json_path = output_path.with_suffix(".json")
    payload = []
    for item in items:
        payload.append(
            {
                "title": item.title,
                "summary": item.summary,
                "link": item.link,
                "source": item.source,
                "published_at": item.published_at.isoformat() if item.published_at else None,
                "region": item.region,
                "query": item.query,
                "score": item.score,
                "reasons": item.reasons,
            }
        )
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return json_path


def sample_items() -> list[NewsItem]:
    now = dt.datetime.now(dt.timezone.utc)
    items = [
        NewsItem(
            title="美债收益率回落，美元走弱，贵金属整体反弹",
            summary="市场预期美联储降息窗口临近，白银受到提振。",
            link="https://example.com/bullish-1",
            source="Sample",
            published_at=now - dt.timedelta(hours=3),
            region="国际",
            query="sample",
        ),
        NewsItem(
            title="光伏需求回暖带动工业金属预期，白银工业属性受关注",
            summary="分析师认为白银需求结构改善。",
            link="https://example.com/bullish-2",
            source="Sample",
            published_at=now - dt.timedelta(hours=10),
            region="国内",
            query="sample",
        ),
        NewsItem(
            title="美元短线反弹，市场担忧贵金属承压",
            summary="风险偏好回升，部分资金流出白银ETF。",
            link="https://example.com/bearish-1",
            source="Sample",
            published_at=now - dt.timedelta(hours=5),
            region="国际",
            query="sample",
        ),
    ]
    return evaluate_items(items)


def compute_content_hash(item: NewsItem, asset: str) -> str:
    published = item.published_at.isoformat() if item.published_at else ""
    key = "||".join([
        asset,
        item.title.strip().lower(),
        item.link.strip().lower(),
        published,
    ])
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def build_db_payload(item: NewsItem, fetched_at: dt.datetime) -> dict[str, object]:
    return {
        "title": item.title,
        "summary": item.summary,
        "url": item.link,
        "source": item.source,
        "region": item.region,
        "language_code": "zh" if item.region == "国内" else "en",
        "query_text": item.query,
        "published_at": to_naive_utc(item.published_at),
        "fetched_at": to_naive_utc(fetched_at),
        "raw_payload": json.dumps(
            {
                "title": item.title,
                "summary": item.summary,
                "link": item.link,
                "source": item.source,
                "region": item.region,
                "query": item.query,
                "published_at": item.published_at.isoformat() if item.published_at else None,
                "score": item.score,
                "reasons": item.reasons,
            },
            ensure_ascii=False,
        ),
    }


def to_naive_utc(value: dt.datetime | None) -> dt.datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(dt.timezone.utc).replace(tzinfo=None)


def connect_mysql(host: str, port: int, user: str, password: str, database: str | None = None):
    if pymysql is None:
        raise RuntimeError("未安装 PyMySQL，请先执行: python -m pip install PyMySQL")
    return pymysql.connect(
        host=host,
        port=port,
        user=user,
        password=password,
        database=database,
        charset="utf8mb4",
        autocommit=False,
        cursorclass=DictCursor,
    )


def init_mysql_schema(host: str, port: int, user: str, password: str, database: str) -> None:
    sql = SCHEMA_SQL.format(db_name=database)
    conn = connect_mysql(host, port, user, password)
    try:
        with conn.cursor() as cur:
            for statement in [s.strip() for s in sql.split(";") if s.strip()]:
                cur.execute(statement)
        conn.commit()
    finally:
        conn.close()


def upsert_news_item(cur, asset: str, item: NewsItem, fetched_at: dt.datetime) -> int:
    content_hash = compute_content_hash(item, asset)
    payload = build_db_payload(item, fetched_at)
    cur.execute(
        """
        INSERT INTO news_items (
            content_hash, related_asset, title, summary, url, source, region,
            language_code, query_text, published_at, fetched_at, raw_payload
        ) VALUES (
            %(content_hash)s, %(related_asset)s, %(title)s, %(summary)s, %(url)s, %(source)s, %(region)s,
            %(language_code)s, %(query_text)s, %(published_at)s, %(fetched_at)s, %(raw_payload)s
        )
        ON DUPLICATE KEY UPDATE
            title = VALUES(title),
            summary = VALUES(summary),
            source = VALUES(source),
            region = VALUES(region),
            language_code = VALUES(language_code),
            query_text = VALUES(query_text),
            published_at = VALUES(published_at),
            fetched_at = VALUES(fetched_at),
            raw_payload = VALUES(raw_payload)
        """,
        {
            "content_hash": content_hash,
            "related_asset": asset,
            **payload,
        },
    )
    cur.execute("SELECT id FROM news_items WHERE content_hash=%s", (content_hash,))
    row = cur.fetchone()
    return int(row["id"])


def insert_news_score(cur, news_id: int, item: NewsItem, scored_at: dt.datetime) -> None:
    cur.execute(
        """
        INSERT INTO news_scores (
            news_id, scored_at, model_version, score, bias, confidence,
            recency_weight, theme_weight, keyword_hits, reason_text
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            news_id,
            to_naive_utc(scored_at),
            MODEL_VERSION,
            item.score,
            item_bias(item),
            item_confidence(item),
            round(recency_weight(item), 4),
            round(theme_weight(item.text), 4),
            json.dumps(item.reasons, ensure_ascii=False),
            "；".join(item.reasons) if item.reasons else "未命中明确关键词",
        ),
    )


def insert_macro_snapshot(cur, asset: str, view: dict[str, object], items: list[NewsItem], news_id_map: dict[str, int], snapshot_time: dt.datetime) -> None:
    bullish = [item for item in items if item.score > 0]
    bearish = [item for item in items if item.score < 0]
    neutral = [item for item in items if item.score == 0]
    top_bullish_ids = [news_id_map[compute_content_hash(item, asset)] for item in sorted(bullish, key=lambda x: x.score, reverse=True)[:5] if compute_content_hash(item, asset) in news_id_map]
    top_bearish_ids = [news_id_map[compute_content_hash(item, asset)] for item in sorted(bearish, key=lambda x: x.score)[:5] if compute_content_hash(item, asset) in news_id_map]

    cur.execute(
        """
        INSERT INTO macro_snapshots (
            snapshot_time, asset, model_version, macro_score, macro_bias, confidence,
            bullish_count, bearish_count, neutral_count, total_news_count,
            top_bullish_news_ids, top_bearish_news_ids, summary_text
        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            to_naive_utc(snapshot_time),
            asset,
            MODEL_VERSION,
            view["score"],
            view["bias"],
            view["confidence"],
            len(bullish),
            len(bearish),
            len(neutral),
            len(items),
            json.dumps(top_bullish_ids, ensure_ascii=False),
            json.dumps(top_bearish_ids, ensure_ascii=False),
            view["summary"],
        ),
    )


def persist_to_mysql(items: list[NewsItem], view: dict[str, object], args: argparse.Namespace) -> None:
    init_mysql_schema(args.mysql_host, args.mysql_port, args.mysql_user, args.mysql_password, args.mysql_db)
    fetched_at = dt.datetime.now(dt.timezone.utc)
    scored_at = fetched_at
    snapshot_time = fetched_at
    news_id_map: dict[str, int] = {}

    conn = connect_mysql(args.mysql_host, args.mysql_port, args.mysql_user, args.mysql_password, args.mysql_db)
    try:
        with conn.cursor() as cur:
            for item in items:
                news_id = upsert_news_item(cur, args.asset, item, fetched_at)
                news_id_map[compute_content_hash(item, args.asset)] = news_id
                insert_news_score(cur, news_id, item, scored_at)
            insert_macro_snapshot(cur, args.asset, view, items, news_id_map, snapshot_time)
        conn.commit()
        print(console_safe(f"MySQL 已写入: database={args.mysql_db}, news={len(items)}, snapshot=1"))
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def dump_schema_sql(path: Path, database: str) -> Path:
    target = path.resolve()
    target.write_text(SCHEMA_SQL.format(db_name=database).strip() + "\n", encoding="utf-8")
    return target


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="搜索沪银相关国内外新闻，并输出对涨跌的新闻面判断。"
    )
    parser.add_argument("--limit", type=int, default=24, help="最多保留多少条新闻参与汇总，默认 24。")
    parser.add_argument("--output", default=DEFAULT_OUTPUT, help=f"Markdown 报告输出路径，默认 {DEFAULT_OUTPUT}。")
    parser.add_argument("--sample", action="store_true", help="使用内置样例数据，不发起网络请求。")
    parser.add_argument("--save-mysql", action="store_true", help="将新闻、打分和宏观快照写入 MySQL。")
    parser.add_argument("--mysql-host", default="127.0.0.1", help="MySQL 主机，默认 127.0.0.1。")
    parser.add_argument("--mysql-port", type=int, default=3306, help="MySQL 端口，默认 3306。")
    parser.add_argument("--mysql-user", default="root", help="MySQL 用户名，默认 root。")
    parser.add_argument("--mysql-password", default="", help="MySQL 密码。")
    parser.add_argument("--mysql-db", default=DEFAULT_DB_NAME, help=f"MySQL 数据库名，默认 {DEFAULT_DB_NAME}。")
    parser.add_argument("--asset", default=DEFAULT_ASSET, help=f"关联资产代码，默认 {DEFAULT_ASSET}。")
    parser.add_argument("--dump-schema", default="silver_news_schema.sql", help="导出建表 SQL 文件路径。")
    return parser


def print_console_summary(view: dict[str, object], report_path: Path, json_path: Path) -> None:
    print(console_safe("=" * 72))
    print(console_safe("沪银新闻信号"))
    print(console_safe("=" * 72))
    print(console_safe(f"观点      : {view['bias']}"))
    print(console_safe(f"综合得分  : {view['score']}"))
    print(console_safe(f"新闻主分  : {view.get('news_score', view['score'])}"))
    print(console_safe(f"SLV因子   : {view.get('slv_inventory_score', 0.0):+.3f} ({view.get('slv_inventory_bias', '中性')})"))
    print(console_safe(f"置信度    : {view['confidence']}"))
    print(console_safe(textwrap.fill(f"说明      : {view['summary']}", width=72)))
    print(console_safe(f"Markdown  : {report_path}"))
    print(console_safe(f"JSON      : {json_path}"))


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    items = sample_items() if args.sample else fetch_all_news(limit=max(args.limit, 1))
    view = overall_view(items)
    markdown = render_markdown(items, view)

    output_path = Path(args.output).resolve()
    output_path.write_text(markdown, encoding="utf-8")
    json_path = save_json_snapshot(items, output_path)
    schema_path = dump_schema_sql(Path(args.dump_schema), args.mysql_db)
    print_console_summary(view, output_path, json_path)
    print(console_safe(f"Schema    : {schema_path}"))

    if args.save_mysql:
        if not args.mysql_password:
            raise ValueError("启用 --save-mysql 时必须提供 --mysql-password")
        persist_to_mysql(items, view, args)


if __name__ == "__main__":
    main()
