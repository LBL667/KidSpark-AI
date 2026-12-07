# -*- coding: utf-8 -*-
"""RSS 抓取与去重：并发拉取、当天过滤、标题 hash + 相似度去重，取最新 40 条。"""
import difflib
import hashlib
import logging
import time
from datetime import date, datetime
from typing import List, Optional
from zoneinfo import ZoneInfo

import feedparser
import httpx

from ..config import settings

logger = logging.getLogger("kidspark.rss")


def _today_str() -> str:
    try:
        return datetime.now(ZoneInfo(settings.news_timezone)).date().isoformat()
    except Exception:  # noqa: BLE001
        return date.today().isoformat()

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")


def _entry_date(entry) -> str | None:
    for attr in ("published_parsed", "updated_parsed"):
        st = getattr(entry, attr, None)
        if st:
            try:
                return time.strftime("%Y-%m-%d", st)
            except Exception:  # noqa: BLE001
                return None
    return None


def _pick_summary(entry) -> str:
    text = ""
    for attr in ("summary", "description"):
        raw = getattr(entry, attr, "") or ""
        if raw:
            text = raw
            break
    # 去 HTML 标签
    import re
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:220]


def _title_hash(title: str) -> str:
    return hashlib.md5(title.strip().lower().encode("utf-8")).hexdigest()


def dedupe(items: List[dict], threshold: float = 0.85) -> List[dict]:
    out: List[dict] = []
    titles: List[str] = []
    seen_hash = set()
    for it in items:
        h = _title_hash(it["title"])
        if h in seen_hash:
            continue
        dup = False
        for t in titles:
            if difflib.SequenceMatcher(None, it["title"], t).ratio() > threshold:
                dup = True
                break
        if dup:
            continue
        seen_hash.add(h)
        titles.append(it["title"])
        out.append(it)
    return out


async def fetch_source(client: httpx.AsyncClient, url: str) -> List[dict]:
    resp = await client.get(url, headers={"User-Agent": UA}, timeout=15,
                            follow_redirects=True)
    resp.raise_for_status()
    feed = feedparser.parse(resp.text)
    items: List[dict] = []
    for entry in feed.entries[:30]:
        title = (entry.get("title") or "").strip()
        if not title:
            continue
        items.append({
            "title": title,
            "source": (feed.feed.get("title") or url).strip()[:40],
            "summary": _pick_summary(entry),
            "published": _entry_date(entry),
            "link": (entry.get("link") or "").strip(),
        })
    return items


async def fetch_today_items(
    sources: List[str],
    *,
    exclude_links: Optional[set[str]] = None,
    exclude_titles: Optional[List[str]] = None,
    similarity_threshold: float = 0.65,
) -> List[dict]:
    """并发抓取全部源，取当天的条目并剔除历史已发内容；全部源失败时返回空列表。"""
    if not sources:
        return []
    today_str = _today_str()
    all_items: List[dict] = []
    async with httpx.AsyncClient() as client:
        results = await __import__("asyncio").gather(
            *[fetch_source(client, u) for u in sources], return_exceptions=True)
    for url, result in zip(sources, results):
        if isinstance(result, Exception):
            logger.warning("RSS 源失败 %s: %s", url, result)
            continue
        all_items.extend(result)
    today_items = [it for it in all_items if it.get("published") == today_str]
    # 当天条目不足 10 条时放宽为全部条目（很多源更新慢）
    pool = today_items if len(today_items) >= 10 else all_items
    pool = dedupe(pool)
    if exclude_links or exclude_titles:
        blocked_links = exclude_links or set()
        blocked_titles = exclude_titles or []
        filtered: List[dict] = []
        for it in pool:
            link = (it.get("link") or "").strip()
            title = it.get("title") or ""
            if link and link in blocked_links:
                continue
            if blocked_titles and any(
                difflib.SequenceMatcher(None, title, h_title).ratio() > similarity_threshold
                for h_title in blocked_titles
            ):
                continue
            filtered.append(it)
        pool = filtered
    pool.sort(key=lambda it: it.get("published") or "", reverse=True)
    return pool[:40]
