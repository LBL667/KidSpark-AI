# -*- coding: utf-8 -*-
"""知天下当日新闻生成工作流（核心）。

Step1 RSS 抓取聚合 -> Step2 LLM 粗筛(深思考) -> Step3 LLM 摘要改写(批量)
-> Step4 数量补齐 -> Step5 生图(8 张并行, 信号量 4) -> Step6 组装入库

任务状态存 Redis hash `news:task:{taskId}`（TTL 1h）；
当日成品缓存 `news:feed:{yyyyMMdd}:{grade}`（TTL 至当日 24:00）。

卡片超简短介绍（如「一句话结论：……」「三大亮点：……」，20 字左右）由 AI 生成，
随 feed 一并下发（articles[].summary / summaryIcon）。
"""
import asyncio
import difflib
import hashlib
import json
import logging
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from ..config import settings
from ..deps import ApiError, rds
from . import rss as rss_service
from .image_gen import render_story_image
from .llm import chat_json

logger = logging.getLogger("kidspark.news_pipeline")

TASK_KEY = "news:task:{tid}"
FEED_KEY = "news:feed:{date}:{grade}"
NEWS_COUNT = 8
CAROUSEL_COUNT = 3

TAG_SET = ("科技", "自然", "艺术", "体育")


# ---------------- 任务状态 ----------------
async def set_task(task_id: str, **fields) -> None:
    r = rds()
    await r.hset(TASK_KEY.format(tid=task_id), mapping={
        k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v)
        for k, v in fields.items()})
    await r.expire(TASK_KEY.format(tid=task_id), 3600)


async def get_task(task_id: str) -> Optional[dict]:
    raw = await rds().hgetall(TASK_KEY.format(tid=task_id))
    return raw or None


def _feed_ttl_seconds() -> int:
    now = datetime.now()
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0,
                                                 microsecond=0)
    return max(60, int((midnight - now).total_seconds()))


def _story_id(title: str) -> str:
    return "n" + hashlib.md5(title.encode("utf-8")).hexdigest()[:10]


# ---------------- LLM 各步 ----------------
FILTER_SYSTEM = (
    "你是面向 1~3 年级小学生的儿童新闻编辑。请从候选新闻里挑选适合儿童的内容。\n"
    "剔除：暴力血腥、灾难伤亡细节、社会负面、成人内容。\n"
    "保留：有意义、有价值、能提升认知（科学发现、艺术文化、自然保护、体育精神、生活中的科技）。\n"
    "只输出 JSON 对象：{\"items\":[{\"title\":\"原标题\",\"source\":\"来源\","
    "\"summary\":\"原文摘要(≤120字)\",\"tags\":[\"科技|自然|艺术|体育 中选1~2个\"]}]}，"
    "按价值排序，至少保留 12 条，不足则全部保留。"
)

DIGEST_SYSTEM = (
    "你是儿童新闻编辑，为 1~3 年级小学生改写新闻。对给出的每条新闻逐条输出：\n"
    "1. digest：不超过 300 字，用 1~3 年级小学生能听懂的话把这条新闻讲清楚，"
    "但必须保留新闻中原有的专有名词（赛事名、机构名、地名、技术名、作品名等原词，"
    "不要替换成泛称，这样才能帮孩子扩展知识），并用一句话解释最难的那个词；"
    "结尾加一句引发思考的话（比如「想一想，如果…会怎么样？」）；\n"
    "2. brief：卡片上的超简短介绍，总长 20 个汉字以内，儿童口吻，"
    "可用「一句话结论：」「三大亮点：」「你知道吗？」这类开头（开头算在 20 字内）；\n"
    "3. icon：一个贴合内容的 emoji；\n"
    "4. terms：专有名词解释数组（2~3 条），把 digest 里出现的专有名词逐个解释，"
    "每条 {\"term\":\"名词\",\"explain\":\"≤40字、儿童能懂的解释\"}。\n"
    "只输出 JSON：{\"items\":[{\"title\":原标题,\"brief\":\"…\",\"icon\":\"🚀\","
    "\"digest\":\"…\",\"terms\":[…]}]}，items 顺序与输入一致。"
)

FILL_SYSTEM = (
    "你是面向 1~3 年级小学生的儿童新闻编辑。已入选的新闻标题清单如下，"
    "请围绕近期新闻热点补齐指定数量的新条目，主题不得与已入选条目重复或高度相关"
    "（同一事件的不同角度也算相关），且适合儿童（无暴力灾难负面细节）。\n"
    "对每条输出：title（标题）、source（来源，写「AI 整理」）、summary（≤120字内容概述）、"
    "brief（≤20字卡片简介）、icon（emoji）、digest（≤300字儿童口吻正文，"
    "保留新闻中的专有名词原词，结尾加一句引发思考的话）、"
    "terms（2~3条 {\"term\",\"explain≤40字\"}）、tags（数组，从 科技|自然|艺术|体育 选1~2个）。\n"
    "只输出 JSON：{\"items\":[…]}。"
)


async def _step_filter(items: List[dict]) -> List[dict]:
    if not items:
        return []
    listing = "\n".join(
        f"{i + 1}. 【{it['source']}】{it['title']}：{it['summary'][:150]}"
        for i, it in enumerate(items))
    data = await chat_json(
        [{"role": "system", "content": FILTER_SYSTEM},
         {"role": "user", "content": f"候选新闻 {len(items)} 条：\n{listing}"}],
        deep_think=True)
    out = []
    for it in data.get("items", []):
        title = str(it.get("title") or "").strip()
        if not title:
            continue
        tags = [t for t in (it.get("tags") or []) if t in TAG_SET]
        out.append({"title": title,
                    "source": str(it.get("source") or "网络")[:40],
                    "summary": str(it.get("summary") or "")[:200],
                    "tags": tags or ["科技"]})
    return out


async def _step_digest(candidates: List[dict]) -> List[dict]:
    payload = [{"title": c["title"], "summary": c["summary"], "tags": c["tags"],
                "source": c["source"]} for c in candidates]
    data = await chat_json(
        [{"role": "system", "content": DIGEST_SYSTEM},
         {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}])
    by_title = {str(it.get("title") or "").strip(): it for it in
                data.get("items", [])}
    out = []
    for c in candidates:
        hit = by_title.get(c["title"]) or {}
        terms = []
        for t in (hit.get("terms") or [])[:3]:
            if isinstance(t, dict) and t.get("term"):
                terms.append({"term": str(t["term"])[:20],
                              "explain": str(t.get("explain") or "")[:40]})
        out.append({
            "title": c["title"], "source": c["source"], "tags": c["tags"],
            "brief": str(hit.get("brief") or c["summary"])[:20],
            "icon": str(hit.get("icon") or "🌟")[:4],
            "digest": str(hit.get("digest") or c["summary"])[:300],
            "terms": terms,
            "generated": False,
        })
    return out


def _too_similar(title: str, titles: List[str], threshold: float = 0.6) -> bool:
    return any(difflib.SequenceMatcher(None, title, t).ratio() > threshold
               for t in titles)


async def _fill_tag_items(existing_titles: List[str], count: int,
                          focus_tag: str) -> List[dict]:
    """为指定标签补生成 count 条新新闻（不占用 8 条总数上限，用于按类目追加）。"""
    new_items: List[dict] = []
    for _ in range(3):
        if len(new_items) >= count:
            break
        missing = count - len(new_items)
        existing = "\n".join(f"- {t}" for t in existing_titles)
        data = await chat_json(
            [{"role": "system", "content": FILL_SYSTEM +
              f"\n本次补齐的所有条目必须属于「{focus_tag}」标签，"
              f"内容必须是真实的{focus_tag}主题新闻/资讯。"},
             {"role": "user", "content":
              f"已入选标题清单（不得重复或高度相关）：\n{existing}\n\n请补齐 {missing} 条。"}],
            deep_think=True)
        for it in data.get("items", []):
            title = str(it.get("title") or "").strip()
            if not title or len(new_items) >= count:
                continue
            if _too_similar(title, existing_titles):
                continue
            terms = []
            for t in (it.get("terms") or [])[:3]:
                if isinstance(t, dict) and t.get("term"):
                    terms.append({"term": str(t["term"])[:20],
                                  "explain": str(t.get("explain") or "")[:40]})
            new_items.append({
                "title": title,
                "source": str(it.get("source") or "AI 整理")[:40],
                "tags": [focus_tag],
                "brief": str(it.get("brief") or title)[:20],
                "icon": str(it.get("icon") or "🌟")[:4],
                "digest": str(it.get("digest") or it.get("summary") or title)[:300],
                "terms": terms,
                "generated": True,
            })
    return new_items


def _image_prompt(title: str) -> str:
    """生图提示词：16:9 横版、极少文字、超高清 Q 版卡通。"""
    return (f"根据（{title}）帮我生成一张16:9比例的图片，"
            f"图片里的文字极少，不超过5个字。超高清画质，Q版卡通风格。")


async def _step_fill(selected: List[dict], need: int,
                     candidates: List[dict],
                     focus_tag: str = "") -> List[dict]:
    """数量补齐：列已入选标题，LLM 生成新条目；标题相似度 >0.6 丢弃重试，最多 3 轮。

    focus_tag 非空时（用户选择了兴趣标签），补齐条目必须属于该标签、内容紧扣该主题。
    """
    extra_rule = ""
    if focus_tag:
        extra_rule = (f"\n本次补齐的所有条目必须属于「{focus_tag}」标签，"
                      f"内容必须是真实的{focus_tag}主题新闻/资讯。")
    filled = list(selected)
    for _ in range(3):
        if len(filled) >= NEWS_COUNT:
            break
        missing = NEWS_COUNT - len(filled)
        existing = "\n".join(f"- {it['title']}" for it in filled)
        pool = "\n".join(f"- {c['title']}：{c['summary'][:80]}" for c in candidates) \
            or "（无候选，请围绕近期热点自由生成）"
        data = await chat_json(
            [{"role": "system", "content": FILL_SYSTEM + extra_rule},
             {"role": "user", "content":
              f"已入选标题清单：\n{existing}\n\n当天候选参考：\n{pool}\n\n请补齐 {missing} 条。"}],
            deep_think=True)
        for it in data.get("items", []):
            title = str(it.get("title") or "").strip()
            if not title or len(filled) >= NEWS_COUNT:
                continue
            if _too_similar(title, [x["title"] for x in filled]):
                continue
            tags = [t for t in (it.get("tags") or []) if t in TAG_SET] or ["科技"]
            if focus_tag and focus_tag not in tags:
                tags = [focus_tag] + [t for t in tags if t != focus_tag]
            terms = []
            for t in (it.get("terms") or [])[:3]:
                if isinstance(t, dict) and t.get("term"):
                    terms.append({"term": str(t["term"])[:20],
                                  "explain": str(t.get("explain") or "")[:40]})
            filled.append({
                "title": title,
                "source": str(it.get("source") or "AI 整理")[:40],
                "tags": tags,
                "brief": str(it.get("brief") or title)[:20],
                "icon": str(it.get("icon") or "🌟")[:4],
                "digest": str(it.get("digest") or it.get("summary") or title)[:300],
                "terms": terms,
                "generated": True,
            })
    return filled[:NEWS_COUNT]


# ---------------- 组装 ----------------
def _build_feed(articles: List[dict], grade: str, category: str = "推荐") -> dict:
    date_str = date.today().isoformat()
    # 选了兴趣标签：轮播取该标签前 3 条；推荐：取全部池前 3 条
    slide_pool = [a for a in articles if category in (a.get("tags") or [])] \
        if category != "推荐" else articles
    slides = []
    for art in slide_pool[:CAROUSEL_COUNT]:
        slides.append({
            "id": f"slide-{art['storyId']}", "type": "story",
            "storyId": art["storyId"], "title": art["title"],
            "imageUrl": art["imageUrl"], "alt": art.get("alt") or art["title"],
        })
    while len(slides) < CAROUSEL_COUNT:
        slides.append({"id": f"slide-coming-{len(slides) + 1}",
                       "type": "placeholder", "text": "敬请期待"})
    visible = ["推荐"] + list(dict.fromkeys(
        t for art in slide_pool[:CAROUSEL_COUNT] for t in art.get("tags", [])))
    return {
        "date": date_str,
        "grade": grade,
        "category": category if category != "推荐" else "推荐",
        "categories": ["推荐", "科技", "自然", "艺术", "体育"],
        "carouselVisibleCategories": visible[:4],
        "carouselSlides": slides,
        "articles": articles,
        "relationBanner": {
            "storyId": "relation",
            "title": "这与你有什么关系？",
            "subtitle": "爱护地球，可以从今天的小事开始哦！",
            "iconUrl": "/static/placeholder.png",
        },
        "emptyState": None,
        "hasMore": False,
    }


# ---------------- 主流程 ----------------
async def run_generate_task(task_id: str, grade: str,
                            category: str = "推荐") -> None:
    """后台执行完整 pipeline；所有异常都落到任务状态，不抛出。

    category 为用户选择的兴趣标签（推荐=混合）：
    - 粗筛阶段优先保留该标签新闻；
    - 补齐阶段确保该标签条目 >= 5 条。
    """
    started = asyncio.get_event_loop().time()
    try:
        await set_task(task_id, status="run", step="fetch", progress=2,
                       grade=grade, cached="false", error="")

        # Step1 RSS 抓取聚合
        items = await rss_service.fetch_today_items(settings.rss_list)
        await set_task(task_id, progress=15)
        logger.info("[%s] Step1 RSS 完成，候选 %d 条，耗时 %.1fs",
                    task_id, len(items),
                    asyncio.get_event_loop().time() - started)

        # Step2 LLM 粗筛（深思考）
        await set_task(task_id, step="filter", progress=18)
        candidates = await _step_filter(items)
        await set_task(task_id, progress=40)
        logger.info("[%s] Step2 粗筛完成 %d 条，耗时 %.1fs", task_id, len(candidates),
                    asyncio.get_event_loop().time() - started)

        # Step3 LLM 摘要改写（批量，轻量不思考）
        await set_task(task_id, step="digest", progress=45)
        selected = await _step_digest(candidates[:NEWS_COUNT])
        await set_task(task_id, progress=60)
        logger.info("[%s] Step3 摘要完成 %d 条，耗时 %.1fs", task_id, len(selected),
                    asyncio.get_event_loop().time() - started)

        # Step4 数量补齐（选了兴趣标签时保证核心 8 条中该标签 >= 5 条）
        if len(selected) < NEWS_COUNT:
            await set_task(task_id, step="fill", progress=62)
            selected = await _step_fill(selected, NEWS_COUNT - len(selected),
                                        candidates, focus_tag=category)
        if category != "推荐":
            matching = [a for a in selected if category in (a.get("tags") or [])]
            if len(matching) < 5:
                non_matching = [a for a in selected
                                if category not in (a.get("tags") or [])]
                selected = matching + non_matching[:max(0, NEWS_COUNT - 5)]
                await set_task(task_id, step="fill", progress=62)
                selected = await _step_fill(selected, NEWS_COUNT - len(selected),
                                            candidates, focus_tag=category)
            # 追加到该标签共 8 条（轮播 3 + 卡片 5）
            tagged = [a for a in selected if category in (a.get("tags") or [])]
            if len(tagged) < NEWS_COUNT:
                extra = await _fill_tag_items([a["title"] for a in selected],
                                              NEWS_COUNT - len(tagged), category)
                selected = selected + extra
        await set_task(task_id, progress=66)
        logger.info("[%s] Step4 补齐完成 %d 条，耗时 %.1fs", task_id, len(selected),
                    asyncio.get_event_loop().time() - started)

        # Step5 生图（prompt = 标题原文 + 16:9 Q版卡通；并行，信号量 4）
        await set_task(task_id, step="image", progress=68)
        date_str = date.today().isoformat()
        news_dir = settings.static_path / "news" / date_str
        news_dir.mkdir(parents=True, exist_ok=True)

        async def gen_one(idx_art):
            idx, art = idx_art
            sid = _story_id(art["title"])
            path = news_dir / f"{sid}.png"
            if not path.exists():
                png = await render_story_image(_image_prompt(art["title"]),
                                               f"{task_id}-{idx}")
                if png:
                    path.write_bytes(png)
            art["imageUrl"] = f"/static/news/{date_str}/{sid}.png"
            return idx

        done_count = 0

        async def track(idx_art):
            nonlocal done_count
            await gen_one(idx_art)
            done_count += 1
            await set_task(task_id,
                           progress=68 + int(26 * done_count / len(selected)))

        await asyncio.gather(*[track(pair)
                               for pair in enumerate(selected)])
        logger.info("[%s] Step5 生图完成，耗时 %.1fs", task_id,
                    asyncio.get_event_loop().time() - started)

        # Step6 组装入库
        for art in selected:
            art["storyId"] = _story_id(art["title"])
            art["id"] = art["storyId"]
            art["summaryIconType"] = "emoji"
            art["alt"] = art["brief"]
            art["summary"] = art["brief"]  # 卡片超简短介绍（AI 生成 ≤20 字）
        articles = selected  # 保留完整池（选标签时可能 > 8 条）
        feed = _build_feed(articles, grade, category)
        await set_task(task_id, step="pack", progress=96)
        await rds().set(FEED_KEY.format(date=date_str, grade=grade),
                        json.dumps(feed, ensure_ascii=False),
                        ex=_feed_ttl_seconds())
        await set_task(task_id, status="done", step="pack", progress=100,
                       feed=json.dumps(feed, ensure_ascii=False))
        logger.info("[%s] Step6 完成，总耗时 %.1fs", task_id,
                    asyncio.get_event_loop().time() - started)
    except Exception as exc:  # noqa: BLE001
        logger.exception("[%s] pipeline 失败", task_id)
        await set_task(task_id, status="error",
                       error=str(exc)[:300])


async def supplement_category_task(task_id: str, grade: str,
                                   category: str) -> None:
    """当日缓存已存在但缺少所选标签内容：为该标签追加生成若干条并并入缓存。"""
    started = asyncio.get_event_loop().time()
    try:
        await set_task(task_id, status="run", step="filter", progress=10,
                       grade=grade, cached="false", error="")
        date_str = date.today().isoformat()
        raw = await rds().get(FEED_KEY.format(date=date_str, grade=grade))
        feed = json.loads(raw) if raw else None
        if not feed:
            # 缓存恰好过期：退化为全量生成
            await run_generate_task(task_id, grade, category)
            return
        existing = feed.get("articles") or []
        titles = [a["title"] for a in existing]
        matching = sum(1 for a in existing if category in (a.get("tags") or []))
        # 补足到该标签共 8 条（轮播 3 + 卡片 5）
        need = max(3, min(NEWS_COUNT, NEWS_COUNT - matching))
        await set_task(task_id, step="digest", progress=30)
        new_items = await _fill_tag_items(titles, need, category)
        await set_task(task_id, step="image", progress=55)
        news_dir = settings.static_path / "news" / date_str
        news_dir.mkdir(parents=True, exist_ok=True)

        async def gen_one(idx, art):
            sid = _story_id(art["title"])
            path = news_dir / f"{sid}.png"
            if not path.exists():
                png = await render_story_image(_image_prompt(art["title"]),
                                               f"{task_id}-{idx}")
                if png:
                    path.write_bytes(png)
            art["imageUrl"] = f"/static/news/{date_str}/{sid}.png"

        for idx, art in enumerate(new_items):
            await gen_one(idx, art)
            art["storyId"] = _story_id(art["title"])
            art["id"] = art["storyId"]
            art["summaryIconType"] = "emoji"
            art["alt"] = art["brief"]
            art["summary"] = art["brief"]
        await set_task(task_id, step="pack", progress=90)
        merged = existing + new_items
        feed["articles"] = merged
        # 轮播取该标签前 3 条，方便用户马上看到所选类目内容
        tagged = [a for a in merged if category in (a.get("tags") or [])]
        slides = []
        for art in tagged[:CAROUSEL_COUNT]:
            slides.append({
                "id": f"slide-{art['storyId']}", "type": "story",
                "storyId": art["storyId"], "title": art["title"],
                "imageUrl": art["imageUrl"],
                "alt": art.get("alt") or art["title"],
            })
        if slides:
            feed["carouselSlides"] = slides
            feed["carouselVisibleCategories"] = (["推荐", category] +
                                                 list(dict.fromkeys(
                                                     t for a in tagged[:3]
                                                     for t in a.get("tags", []))))[:4]
        await rds().set(FEED_KEY.format(date=date_str, grade=grade),
                        json.dumps(feed, ensure_ascii=False),
                        ex=_feed_ttl_seconds())
        await set_task(task_id, status="done", step="pack", progress=100)
        logger.info("[%s] 类目追加完成 +%d 条（%s），耗时 %.1fs",
                    task_id, len(new_items), category,
                    asyncio.get_event_loop().time() - started)
    except Exception as exc:  # noqa: BLE001
        logger.exception("[%s] 类目追加失败", task_id)
        await set_task(task_id, status="error", error=str(exc)[:300])
