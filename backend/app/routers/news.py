# -*- coding: utf-8 -*-
"""知天下路由：feed / stories / version / SSE 实时推送 / 异步生成任务。"""
import asyncio
import json
import logging
import time
import uuid
from typing import Optional

import redis.asyncio as aioredis
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from ..config import NEWS_CATEGORIES, settings
from ..deps import ApiError, client_id, grade_of, ok, rds
from ..schemas import NewsGenerateBody
from ..services.news_pipeline import (
    CAROUSEL_COUNT,
    NEWS_UPDATED_CHANNEL,
    SHARED_GRADE,
    _today_str,
    get_latest_meta,
    get_task,
    load_active_feed,
    load_story_by_id,
    run_generate_task,
    supplement_category_task,
)

logger = logging.getLogger("kidspark.routers.news")

router = APIRouter(prefix="/api/v1", tags=["news"])

ALLOWED_FEED_CATEGORIES = ("推荐",) + NEWS_CATEGORIES


async def _load_feed(grade: str) -> Optional[dict]:
    return await load_active_feed(grade)


def _select_category_view(feed: dict, category: str) -> tuple[list[dict], list[dict], list[str]]:
    """按类目拆分轮播 3 条与底部卡片池，保证轮播与卡片严格不重复。"""
    by_cat = feed.get("byCategory")
    if isinstance(by_cat, dict) and by_cat:
        if category in by_cat:
            cat_bucket = by_cat[category] or {}
            slides = list(cat_bucket.get("carouselSlides") or [])[:CAROUSEL_COUNT]
            slide_ids = {
                s.get("storyId") for s in slides
                if s.get("type") == "story" and s.get("storyId")
            }
            cards = [
                a for a in (cat_bucket.get("articles") or [])
                if a.get("storyId") not in slide_ids
            ]
            return slides, cards, list(NEWS_CATEGORIES)

        # 推荐视图：从四个分类各挑首条凑 3 张焦点轮播，其余放入卡片池
        slides = []
        for cat in NEWS_CATEGORIES:
            cat_articles = (by_cat.get(cat) or {}).get("articles") or []
            if cat_articles and len(slides) < CAROUSEL_COUNT:
                art = cat_articles[0]
                slides.append({
                    "id": f"slide-{art['storyId']}",
                    "type": "story",
                    "storyId": art["storyId"],
                    "title": art["title"],
                    "imageUrl": art.get("imageUrl"),
                    "alt": art.get("alt") or art["title"],
                })
        while len(slides) < CAROUSEL_COUNT:
            slides.append({
                "id": f"slide-coming-{len(slides) + 1}",
                "type": "placeholder",
                "text": "敬请期待",
            })
        slide_ids = {
            s.get("storyId") for s in slides
            if s.get("type") == "story" and s.get("storyId")
        }
        cards = [
            a for a in (feed.get("articles") or [])
            if a.get("storyId") not in slide_ids
        ]
        return slides, cards, list(NEWS_CATEGORIES)

    # 兼容旧版单池 feed 结构
    articles_all = list(feed.get("articles") or [])
    if category != "推荐":
        articles_all = [a for a in articles_all if category in (a.get("tags") or [])]
        slides = []
        for art in articles_all[:CAROUSEL_COUNT]:
            slides.append({
                "id": f"slide-{art['storyId']}",
                "type": "story",
                "storyId": art["storyId"],
                "title": art["title"],
                "imageUrl": art.get("imageUrl"),
                "alt": art.get("alt") or art["title"],
            })
        while len(slides) < CAROUSEL_COUNT:
            slides.append({
                "id": f"slide-coming-{len(slides) + 1}",
                "type": "placeholder",
                "text": "敬请期待",
            })
        visible_cats = ["推荐", category]
    else:
        slides = list(feed.get("carouselSlides") or [])
        visible_cats = list(feed.get("carouselVisibleCategories") or NEWS_CATEGORIES)

    slide_ids = {
        s.get("storyId") for s in slides
        if s.get("type") == "story" and s.get("storyId")
    }
    cards = [a for a in articles_all if a.get("storyId") not in slide_ids]
    return slides, cards, visible_cats


@router.get("/news/feed")
async def news_feed(
    request: Request,
    category: str = "推荐",
    grade: Optional[str] = None,
    page: int = 1,
    pageSize: int = 10,
):
    grade = grade_of(request, grade)
    if category not in ALLOWED_FEED_CATEGORIES:
        raise ApiError(40001, f"分类参数非法：{category}")
    if page < 1 or not (1 <= pageSize <= 50):
        raise ApiError(40001, "分页参数非法")

    feed = await _load_feed(grade)
    if feed is None:
        return ok(request, {
            "date": _today_str(),
            "version": None,
            "grade": grade,
            "category": category,
            "categories": list(NEWS_CATEGORIES),
            "carouselVisibleCategories": list(NEWS_CATEGORIES),
            "carouselSlides": [],
            "articles": [],
            "relationBanner": None,
            "emptyState": {
                "icon": "🛰️",
                "title": "今日新闻正在准备中",
                "description": "AI 小编辑每天早上 9 点准时整理，请稍后再来看看！",
            },
            "hasMore": False,
            "ready": False,
        }, message="今日新闻尚未生成")

    slides, articles_all, visible_cats = _select_category_view(feed, category)
    total = len(articles_all)
    start = (page - 1) * pageSize
    page_articles = articles_all[start:start + pageSize]

    data = dict(feed)
    data.pop("byCategory", None)
    data["grade"] = grade
    data["category"] = category
    data["categories"] = list(NEWS_CATEGORIES)
    data["carouselVisibleCategories"] = visible_cats
    data["articles"] = page_articles
    data["carouselSlides"] = slides
    data["ready"] = True
    data["hasMore"] = start + pageSize < total
    data["version"] = feed.get("version") or feed.get("date")
    if not page_articles:
        data["emptyState"] = {
            "icon": "⚽",
            "title": f"{category}新闻正在准备中",
            "description": "先去其他分类，看看世界的新鲜事吧！",
        }
    else:
        data["emptyState"] = None
    return ok(request, data)


@router.get("/news/version")
async def news_version(request: Request, grade: Optional[str] = None):
    grade = grade_of(request, grade)
    meta = await get_latest_meta(grade)
    if meta:
        return ok(request, {
            "grade": grade,
            "date": meta.get("date"),
            "version": meta.get("version"),
            "ready": True,
            "categories": meta.get("categories") or list(NEWS_CATEGORIES),
            "publishHour": settings.news_publish_hour,
            "timezone": settings.news_timezone,
        })
    feed = await _load_feed(grade)
    return ok(request, {
        "grade": grade,
        "date": feed.get("date") if feed else None,
        "version": (feed.get("version") or feed.get("date")) if feed else None,
        "ready": feed is not None,
        "categories": list(NEWS_CATEGORIES),
        "publishHour": settings.news_publish_hour,
        "timezone": settings.news_timezone,
    })


@router.get("/news/stream")
async def news_stream(request: Request, grade: Optional[str] = None):
    """SSE 实时推送：连接建立即发 hello；后台更新时实时推送 news_updated。"""
    target_grade = grade_of(request, grade)

    async def event_generator():
        meta = await get_latest_meta(target_grade)
        if not meta:
            feed = await _load_feed(target_grade)
            if feed:
                meta = {
                    "date": feed.get("date"),
                    "version": feed.get("version") or feed.get("date"),
                }
        hello_payload = {
            "grade": target_grade,
            "date": meta.get("date") if meta else None,
            "version": meta.get("version") if meta else None,
            "ready": meta is not None,
        }
        yield f"event: hello\ndata: {json.dumps(hello_payload, ensure_ascii=False)}\n\n"

        sub_client = aioredis.from_url(
            settings.redis_url,
            decode_responses=True,
            socket_connect_timeout=5,
            socket_timeout=30,
        )
        pubsub = sub_client.pubsub()
        last_ping = time.monotonic()
        try:
            await pubsub.subscribe(NEWS_UPDATED_CHANNEL)
            while True:
                if await request.is_disconnected():
                    break
                msg = await pubsub.get_message(
                    ignore_subscribe_messages=True, timeout=1.0
                )
                if msg and msg.get("type") == "message":
                    raw = msg.get("data")
                    try:
                        payload = json.loads(raw) if isinstance(raw, str) else raw
                    except json.JSONDecodeError:
                        payload = None
                    if isinstance(payload, dict):
                        msg_grade = payload.get("grade")
                        if msg_grade in (None, "", "all", SHARED_GRADE, target_grade):
                            yield (
                                "event: news_updated\n"
                                f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                            )
                            last_ping = time.monotonic()
                elif time.monotonic() - last_ping >= 25.0:
                    yield ": ping\n\n"
                    last_ping = time.monotonic()
        except asyncio.CancelledError:
            pass
        finally:
            for cleanup in (
                lambda: pubsub.unsubscribe(NEWS_UPDATED_CHANNEL),
                pubsub.aclose,
                sub_client.aclose,
            ):
                try:
                    await cleanup()
                except Exception:  # noqa: BLE001
                    pass

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/news/stories/{story_id}")
async def news_story(request: Request, story_id: str,
                     grade: Optional[str] = None):
    if not story_id or len(story_id) > 64:
        raise ApiError(40001, "storyId 非法")
    grade = grade_of(request, grade)
    article = await load_story_by_id(grade, story_id)
    if article is None:
        raise ApiError(40401, "新闻故事不存在或已过期")
    return ok(request, {
        "storyId": article["storyId"],
        "eyebrow": "知天下 · 小小世界观察员",
        "title": article["title"],
        "text": article.get("digest") or article.get("summary") or "",
        "imageUrl": article.get("imageUrl"),
        "audioUrl": None,
        "terms": article.get("terms") or [],
        "tags": article.get("tags") or [],
    })


@router.post("/news/generate")
async def news_generate(request: Request, body: NewsGenerateBody):
    grade = grade_of(request, body.grade)
    client = client_id(request)
    r = rds()

    category = (body.category or (body.categories[0] if body.categories
                                  else "") or "推荐").strip()
    if category not in ALLOWED_FEED_CATEGORIES:
        category = "推荐"

    today_str = _today_str()
    rate_key = f"rate:{client}:news:{grade}:{today_str}"
    count = await r.incr(rate_key)
    if count == 1:
        await r.expire(rate_key, 86400)
    if count > 20:
        raise ApiError(42901, "今天的生成次数用完啦，明天再来试试吧！")

    cached_feed = await _load_feed(grade)
    if cached_feed is not None and cached_feed.get("date") == today_str:
        by_cat = cached_feed.get("byCategory")
        if isinstance(by_cat, dict) and category in by_cat:
            matching = len((by_cat.get(category) or {}).get("articles") or [])
        else:
            matching = sum(
                1 for a in (cached_feed.get("articles") or [])
                if category in (a.get("tags") or [])
            )
        if category == "推荐" or matching >= 8:
            task_id = uuid.uuid4().hex[:16]
            await r.hset(f"news:task:{task_id}", mapping={
                "status": "done", "step": "pack", "progress": 100,
                "grade": grade, "cached": "true", "error": ""})
            await r.expire(f"news:task:{task_id}", 3600)
            return ok(request, {"taskId": task_id, "cached": True},
                      message="今日新闻已经准备好啦！")
        task_id = uuid.uuid4().hex[:16]
        await r.hset(f"news:task:{task_id}", mapping={
            "status": "run", "step": "filter", "progress": 5,
            "grade": grade, "cached": "false", "error": ""})
        await r.expire(f"news:task:{task_id}", 3600)
        asyncio.create_task(supplement_category_task(task_id, grade, category))
        return ok(request, {"taskId": task_id, "cached": False},
                  message=f"收到！AI 小编辑马上去整理「{category}」新闻")

    task_id = uuid.uuid4().hex[:16]
    await r.hset(f"news:task:{task_id}", mapping={
        "status": "run", "step": "fetch", "progress": 1,
        "grade": grade, "cached": "false", "error": ""})
    await r.expire(f"news:task:{task_id}", 3600)
    asyncio.create_task(run_generate_task(task_id, grade, category))
    return ok(request, {"taskId": task_id, "cached": False},
              message="收到！AI 小编辑开始整理今天的新闻啦")


@router.get("/news/generate/{task_id}")
async def news_generate_status(request: Request, task_id: str):
    task = await get_task(task_id)
    if not task:
        raise ApiError(40401, "任务不存在或已过期")
    data = {
        "taskId": task_id,
        "status": task.get("status", "run"),
        "step": task.get("step", "fetch"),
        "progress": int(task.get("progress") or 0),
        "cached": task.get("cached") == "true",
    }
    if task.get("status") == "error":
        data["error"] = task.get("error") or "生成失败，请稍后再试"
    return ok(request, data)
