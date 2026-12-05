# -*- coding: utf-8 -*-
"""知天下路由：feed / stories / 异步生成任务 + 轮询。"""
import asyncio
import json
import uuid
from datetime import date
from typing import Optional

from fastapi import APIRouter, Request

from ..deps import ApiError, client_id, grade_of, ok, rds
from ..schemas import NewsGenerateBody
from ..services.news_pipeline import (FEED_KEY, get_task,
                                      run_generate_task,
                                      supplement_category_task)

router = APIRouter(prefix="/api/v1", tags=["news"])


async def _load_feed(request: Request, grade: str) -> Optional[dict]:
    raw = await rds().get(FEED_KEY.format(date=date.today().isoformat(),
                                          grade=grade))
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


@router.get("/news/feed")
async def news_feed(request: Request, category: str = "推荐",
                    grade: Optional[str] = None, page: int = 1,
                    pageSize: int = 10):
    grade = grade_of(request, grade)
    if category not in ("推荐", "科技", "自然", "艺术", "体育"):
        raise ApiError(40001, f"分类参数非法：{category}")
    if page < 1 or not (1 <= pageSize <= 50):
        raise ApiError(40001, "分页参数非法")

    feed = await _load_feed(request, grade)
    if feed is None:
        # 当日无生成结果：返回占位结构，前端保留内置演示内容
        return ok(request, {
            "date": date.today().isoformat(), "grade": grade,
            "category": category,
            "categories": ["推荐", "航天", "自然", "科技", "体育"],
            "carouselVisibleCategories": ["推荐"],
            "carouselSlides": [], "articles": [], "relationBanner": None,
            "emptyState": {"icon": "🛰️", "title": "今日新闻正在准备中",
                           "description": "点击上方“生成今日新闻”，让 AI 小编辑马上整理！"},
            "hasMore": False, "ready": False,
        }, message="今日新闻尚未生成")

    articles_all = feed.get("articles") or []
    if category != "推荐":
        articles_all = [a for a in articles_all if category in (a.get("tags") or [])]
        # 选了类目：轮播同样换成该类目内容（前 3 条）
        slides = []
        for art in articles_all[:3]:
            slides.append({
                "id": f"slide-{art['storyId']}", "type": "story",
                "storyId": art["storyId"], "title": art["title"],
                "imageUrl": art.get("imageUrl"),
                "alt": art.get("alt") or art["title"],
            })
        while len(slides) < 3:
            slides.append({"id": f"slide-coming-{len(slides) + 1}",
                           "type": "placeholder", "text": "敬请期待"})
        data["carouselVisibleCategories"] = ["推荐", category]
    else:
        slides = feed.get("carouselSlides") or []
    # 轮播已占用的 3 条从卡片池中排除：8 条新闻 = 轮播 3 + 卡片 5，互不重复
    slide_ids = {s.get("storyId") for s in slides
                 if s.get("type") == "story" and s.get("storyId")}
    articles_all = [a for a in articles_all
                    if a.get("storyId") not in slide_ids]
    total = len(articles_all)
    start = (page - 1) * pageSize
    page_articles = articles_all[start:start + pageSize]

    data = dict(feed)
    data["category"] = category
    data["articles"] = page_articles
    data["carouselSlides"] = slides
    data["ready"] = True
    data["hasMore"] = start + pageSize < total
    if not page_articles:
        data["emptyState"] = {"icon": "⚽", "title": f"{category}新闻正在准备中",
                              "description": "先去其他分类，看看世界的新鲜事吧！"}
    else:
        data["emptyState"] = None
    return ok(request, data)


@router.get("/news/stories/{story_id}")
async def news_story(request: Request, story_id: str,
                     grade: Optional[str] = None):
    if not story_id or len(story_id) > 64:
        raise ApiError(40001, "storyId 非法")
    grade = grade_of(request, grade)
    feed = await _load_feed(request, grade)
    article = None
    if feed:
        article = next((a for a in feed.get("articles") or []
                        if a.get("storyId") == story_id), None)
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

    # 兴趣标签：单值兼容旧数组形态；非法值按推荐处理
    category = (body.category or (body.categories[0] if body.categories
                                  else "") or "推荐").strip()
    if category not in ("推荐", "科技", "自然", "艺术", "体育"):
        category = "推荐"

    # 限流：20 次/天/年级
    rate_key = f"rate:{client}:news:{grade}:{date.today().isoformat()}"
    count = await r.incr(rate_key)
    if count == 1:
        await r.expire(rate_key, 86400)
    if count > 20:
        raise ApiError(42901, "今天的生成次数用完啦，明天再来试试吧！")

    cached_feed = await _load_feed(request, grade)
    if cached_feed is not None:
        matching = sum(1 for a in (cached_feed.get("articles") or [])
                       if category in (a.get("tags") or []))
        # 全量缓存已够（推荐），或该标签已有 8 条 → 直接命中
        if category == "推荐" or matching >= 8:
            task_id = uuid.uuid4().hex[:16]
            await r.hset(f"news:task:{task_id}", mapping={
                "status": "done", "step": "pack", "progress": 100,
                "grade": grade, "cached": "true", "error": ""})
            await r.expire(f"news:task:{task_id}", 3600)
            return ok(request, {"taskId": task_id, "cached": True},
                      message="今日新闻已经准备好啦！")
        # 所选标签内容不足 → 追加生成该类目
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
