# -*- coding: utf-8 -*-
"""知天下当日新闻生成工作流（核心）。

支持两条链路：
1. 凌晨 04:00 独立 Cron 容器全量任务 `run_daily_news_job`：
   - 三个年级（一年级 / 二年级 / 三年级）共用一套每日新闻，按 4 个分类（科技 / 自然 / 艺术 / 体育）生成；
   - 每个分类固定 8 条互不重复新闻：轮播 3 条 + 底部卡片 5 条（每日共 32 条与 32 张配图）；
   - 结合 Redis 30 天历史标题/链接黑名单 + Prompt 语义避重 + 主题轮换种子，确保每日与类目间不重样；
   - 全部落盘成功后原子写入 `news:feed:{date}:shared`、切换 `news:feed:latest:shared` 并向 Redis Pub/Sub `news:updated` 广播。
2. 交互式单次任务 `run_generate_task` / `supplement_category_task`（兼容原有接口）。
"""
import asyncio
import difflib
import hashlib
import json
import logging
import shutil
import time
from datetime import date, datetime, timedelta
from typing import Awaitable, Callable, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from ..config import GRADES, NEWS_CATEGORIES, settings
from ..deps import rds
from . import rss as rss_service
from .image_gen import render_story_image
from .llm import chat_json

logger = logging.getLogger("kidspark.news_pipeline")

TASK_KEY = "news:task:{tid}"
FEED_KEY = "news:feed:{date}:{grade}"
LATEST_FEED_KEY = "news:feed:latest:{grade}"
HISTORY_TITLES_KEY = "news:history:{grade}:titles"
HISTORY_LINKS_KEY = "news:history:{grade}:links"
CRON_LOCK_KEY = "news:cron:lock:{date}"
CRON_STATUS_KEY = "news:cron:status:{date}"
NEWS_UPDATED_CHANNEL = "news:updated"

NEWS_COUNT = 8
CAROUSEL_COUNT = 3
TAG_SET = NEWS_CATEGORIES
SHARED_GRADE = "shared"

SHARED_STYLE: dict = {
    "audience": "1~3 年级小学生（6~9 岁）",
    "tone": "浅显活泼、生动清晰，适度保留专有名词并用童趣语言解释原理，激发好奇心与探究欲",
    "max_digest": 260,
}

GRADE_STYLE: Dict[str, dict] = {
    SHARED_GRADE: SHARED_STYLE,
    "一年级": SHARED_STYLE,
    "二年级": SHARED_STYLE,
    "三年级": SHARED_STYLE,
}

CATEGORY_TOPIC_SEEDS: Dict[str, List[str]] = {
    "科技": [
        "航天火箭与探测器", "空间站科学实验", "人工智能小助手", "深海潜水器探索",
        "高速列车新变化", "太阳能与清洁能源", "智慧农业机器人", "量子与芯片小常识",
        "卫星气象预报", "无人机物流与救援", "新型环保材料", "天文望远镜新发现",
        "脑机接口与仿生机械", "3D 打印建造技术", "新能源汽车电池", "虚拟现实博物馆",
        "极地科考破冰船", "北斗导航生活应用",
    ],
    "自然": [
        "大熊猫与竹林保护", "候鸟迁徙新路线", "珊瑚礁海底家园", "北极冰川与气候",
        "热带雨林新物种", "湿地公园生态修复", "蜜蜂与植物授粉", "火山与地震科普",
        "海洋鲸鱼声波交流", "沙漠绿化防沙治沙", "昆虫伪装的秘密", "雪山雪豹栖息地",
        "萤火虫栖息环境", "红树林海岸卫士", "古树名木保护故事", "流星雨与四季星空",
        "极光形成的奥秘", "淡水湖泊生态治理",
    ],
    "艺术": [
        "博物馆儿童互动展", "非遗剪纸与皮影戏", "交响乐团亲子音乐会", "壁画修复小故事",
        "传统水墨画新创意", "青少年雕塑与陶艺", "动画电影幕后配音", "世界名画里的色彩",
        "京剧脸谱与传统戏曲", "竹笛与古筝民乐", "城市公共彩绘涂鸦", "木偶戏与传统手艺",
        "建筑里的几何之美", "儿童戏剧节精彩剧目", "古籍修复与印刷术", "传统扎染与刺绣",
        "儿童合唱团巡演", "光影艺术沉浸体验",
    ],
    "体育": [
        "校园足球快乐联赛", "青少年乒乓球赛", "游泳小将破纪录", "冰雪运动滑雪启蒙",
        "羽毛球趣味双打", "马拉松亲子欢乐跑", "篮球团队配合精神", "体操平衡木小故事",
        "田径短跑接力赛", "国际象棋与围棋少年", "帆船与水上运动", "攀岩挑战勇敢精神",
        "跳水梦之队训练", "自行车户外骑行赛", "武术太极强身健体", "滑板街头新风采",
        "网球大满贯少年组", "跳绳吉尼斯趣味挑战",
    ],
}


# ---------------- 时间与基础工具 ----------------
def _tz() -> Optional[ZoneInfo]:
    try:
        return ZoneInfo(settings.news_timezone)
    except Exception:  # noqa: BLE001
        return None


def _now_dt() -> datetime:
    tz = _tz()
    return datetime.now(tz) if tz else datetime.now()


def _today_str() -> str:
    return _now_dt().date().isoformat()


def _now_iso() -> str:
    return _now_dt().isoformat(timespec="seconds")


def _feed_ttl_seconds() -> int:
    return max(3600, int(settings.news_feed_ttl_hours * 3600))


def _story_id(title: str) -> str:
    return "n" + hashlib.md5(title.encode("utf-8")).hexdigest()[:10]


def _unique_story_id(title: str, used_ids: set[str]) -> str:
    base = _story_id(title)
    sid = base
    suffix = 1
    while sid in used_ids:
        sid = f"{base}-{suffix}"
        suffix += 1
    used_ids.add(sid)
    return sid


def _too_similar(title: str, titles: List[str], threshold: float = 0.6) -> bool:
    clean = title.strip()
    if not clean:
        return True
    return any(
        difflib.SequenceMatcher(None, clean, str(t).strip()).ratio() > threshold
        for t in titles if t
    )


def _pick_rotating_seeds(category: str, target_date: str, grade_idx: int,
                         count: int = 5) -> List[str]:
    pool = CATEGORY_TOPIC_SEEDS.get(category) or CATEGORY_TOPIC_SEEDS["科技"]
    try:
        day_num = date.fromisoformat(target_date).timetuple().tm_yday
    except ValueError:
        day_num = _now_dt().timetuple().tm_yday
    start = (day_num * 3 + grade_idx * 5) % len(pool)
    return [pool[(start + i) % len(pool)] for i in range(min(count, len(pool)))]


def _bucket(grade: Optional[str] = None) -> str:
    """统一存储桶：全年级共用 `shared`。"""
    return SHARED_GRADE


def _candidate_buckets(grade: Optional[str] = None) -> List[str]:
    """读取兜底顺序：优先 `shared`，兼容历史分年级缓存。"""
    order: List[str] = [SHARED_GRADE]
    for g in (grade, GRADES[2], GRADES[0], GRADES[1]):
        if g and g not in order:
            order.append(g)
    return order


def _grade_style(grade: Optional[str] = None) -> dict:
    return SHARED_STYLE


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


# ---------------- 跨天历史去重 & 原子发布 ----------------
async def load_history(grade: str = SHARED_GRADE) -> Tuple[List[str], set[str]]:
    """读取并清理近 N 天（默认 30 天）已发布标题与链接，返回 (最新标题列表, 链接集合)。"""
    r = rds()
    bucket = _bucket(grade)
    cutoff = time.time() - max(1, settings.news_history_days) * 86400
    t_key = HISTORY_TITLES_KEY.format(grade=bucket)
    l_key = HISTORY_LINKS_KEY.format(grade=bucket)
    await r.zremrangebyscore(t_key, "-inf", cutoff)
    await r.zremrangebyscore(l_key, "-inf", cutoff)
    titles = await r.zrevrange(t_key, 0, 999)
    links = await r.zrange(l_key, 0, -1)
    return list(titles or []), {str(lk) for lk in (links or []) if lk}


async def record_history(grade: str, articles: List[dict]) -> None:
    """将本次发布的文章标题与链接记入历史 ZSET，并顺手淘汰超期数据。"""
    if not articles:
        return
    r = rds()
    bucket = _bucket(grade)
    now_ts = time.time()
    retention_sec = max(1, settings.news_history_days) * 86400
    cutoff = now_ts - retention_sec
    t_key = HISTORY_TITLES_KEY.format(grade=bucket)
    l_key = HISTORY_LINKS_KEY.format(grade=bucket)

    title_map = {
        str(art["title"]).strip(): now_ts
        for art in articles if str(art.get("title") or "").strip()
    }
    link_map = {
        str(art["link"]).strip(): now_ts
        for art in articles if str(art.get("link") or "").strip()
    }
    if title_map:
        await r.zadd(t_key, title_map)
        await r.zremrangebyscore(t_key, "-inf", cutoff)
        await r.expire(t_key, retention_sec + 86400)
    if link_map:
        await r.zadd(l_key, link_map)
        await r.zremrangebyscore(l_key, "-inf", cutoff)
        await r.expire(l_key, retention_sec + 86400)


async def get_latest_meta(grade: Optional[str] = None) -> Optional[dict]:
    for bucket in _candidate_buckets(grade):
        raw = await rds().get(LATEST_FEED_KEY.format(grade=bucket))
        if not raw:
            continue
        try:
            data = json.loads(raw)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            continue
    return None


async def _load_feed_by_date(date_str: str, grade: str) -> Optional[dict]:
    raw = await rds().get(FEED_KEY.format(date=date_str, grade=grade))
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except json.JSONDecodeError:
        return None


async def load_active_feed(grade: Optional[str] = None) -> Optional[dict]:
    """优先读 `news:feed:latest:shared` 指向的生效期次，消除 00:00~04:00 空窗期。"""
    today_str = _today_str()
    yesterday_str = (_now_dt().date() - timedelta(days=1)).isoformat()
    for bucket in _candidate_buckets(grade):
        raw_meta = await rds().get(LATEST_FEED_KEY.format(grade=bucket))
        if raw_meta:
            try:
                meta = json.loads(raw_meta)
                if isinstance(meta, dict) and meta.get("date"):
                    feed = await _load_feed_by_date(str(meta["date"]), bucket)
                    if feed is not None:
                        return feed
            except json.JSONDecodeError:
                pass
        for day_str in (today_str, yesterday_str):
            feed = await _load_feed_by_date(day_str, bucket)
            if feed is not None:
                return feed
    return None


def _find_article_in_feed(feed: Optional[dict], story_id: str) -> Optional[dict]:
    if not feed:
        return None
    for art in feed.get("articles") or []:
        if art.get("storyId") == story_id:
            return art
    by_cat = feed.get("byCategory") or {}
    if isinstance(by_cat, dict):
        for cat_data in by_cat.values():
            if not isinstance(cat_data, dict):
                continue
            for art in cat_data.get("articles") or []:
                if art.get("storyId") == story_id:
                    return art
    return None


async def load_story_by_id(grade: Optional[str], story_id: str) -> Optional[dict]:
    """按 storyId 查询详情：先查当前生效期次，再兜底今/昨两日缓存以平滑跨 4 点切换。"""
    active = await load_active_feed(grade)
    hit = _find_article_in_feed(active, story_id)
    if hit is not None:
        return hit
    today_dt = _now_dt().date()
    for bucket in _candidate_buckets(grade):
        for delta in (0, 1):
            day_str = (today_dt - timedelta(days=delta)).isoformat()
            feed = await _load_feed_by_date(day_str, bucket)
            hit = _find_article_in_feed(feed, story_id)
            if hit is not None:
                return hit
    return None


async def publish_grade_feed(grade: str, date_str: str, feed: dict,
                             articles: List[dict]) -> None:
    """原子落库：写共享期次 -> 切换 latest 指针 -> 记录历史去重 -> 全端广播 SSE。"""
    r = rds()
    bucket = _bucket(grade)
    ttl = _feed_ttl_seconds()
    version = feed.get("version") or _now_iso()
    feed["version"] = version
    feed["grade"] = bucket

    await r.set(
        FEED_KEY.format(date=date_str, grade=bucket),
        json.dumps(feed, ensure_ascii=False),
        ex=ttl,
    )
    meta = {
        "date": date_str,
        "version": version,
        "updatedAt": int(time.time()),
        "categories": list(feed.get("categories") or NEWS_CATEGORIES),
    }
    await r.set(
        LATEST_FEED_KEY.format(grade=bucket),
        json.dumps(meta, ensure_ascii=False),
        ex=ttl,
    )
    await record_history(bucket, articles)
    await r.publish(
        NEWS_UPDATED_CHANNEL,
        json.dumps({
            "event": "news_updated",
            "grade": "all",
            "date": date_str,
            "version": version,
            "categories": meta["categories"],
        }, ensure_ascii=False),
    )


# ---------------- LLM 各步 ----------------
FILTER_SYSTEM = (
    "你是面向 1~3 年级小学生的儿童新闻编辑。请从候选新闻里挑选适合儿童的内容。\n"
    "剔除：暴力血腥、灾难伤亡细节、社会负面、成人内容，以及与近期已发清单重复或同一事件的新闻。\n"
    "保留：有意义、有价值、能提升认知（科学发现、艺术文化、自然保护、体育精神、生活中的科技）。\n"
    "只输出 JSON 对象：{\"items\":[{\"title\":\"原标题\",\"source\":\"来源\","
    "\"summary\":\"原文摘要(≤120字)\",\"tags\":[\"科技|自然|艺术|体育 中选1~2个\"]}]}，"
    "按价值排序，至少保留 12 条，不足则全部保留。"
)

DIGEST_SYSTEM = (
    "你是儿童新闻编辑，为小学生改写新闻。对给出的每条新闻逐条输出：\n"
    "1. digest：用适龄孩子能听懂的话把这条新闻讲清楚，"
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
    "你是面向 1~3 年级小学生的儿童新闻编辑。已入选和近期已发的新闻标题清单如下，"
    "请围绕近期新热点或参考主题生成指定数量的新条目，主题不得与禁止清单重复或高度相关"
    "（同一事件的不同角度也算相关），且适合儿童（无暴力灾难负面细节）。\n"
    "对每条输出：title（标题）、source（来源，写「AI 整理」）、summary（≤120字内容概述）、"
    "brief（≤20字卡片简介）、icon（emoji）、digest（适龄儿童口吻正文，"
    "保留新闻中的专有名词原词，结尾加一句引发思考的话）、"
    "terms（2~3条 {\"term\",\"explain≤40字\"}）、tags（数组，从 科技|自然|艺术|体育 选1~2个）。\n"
    "只输出 JSON：{\"items\":[…]}。"
)


def _parse_terms(raw_terms: object) -> List[dict]:
    terms: List[dict] = []
    if not isinstance(raw_terms, list):
        return terms
    for t in raw_terms[:3]:
        if isinstance(t, dict) and t.get("term"):
            terms.append({
                "term": str(t["term"])[:20],
                "explain": str(t.get("explain") or "")[:40],
            })
    return terms


def _normalize_article(
    art: dict,
    *,
    story_id: str,
    primary_tag: Optional[str] = None,
    grade: str = "",
) -> dict:
    tags = [t for t in (art.get("tags") or []) if t in TAG_SET]
    if primary_tag and primary_tag in TAG_SET:
        tags = [primary_tag] + [t for t in tags if t != primary_tag]
    if not tags:
        tags = [primary_tag if primary_tag in TAG_SET else "科技"]

    icon = str(art.get("icon") or art.get("summaryIcon") or "🌟")[:4]
    brief = str(art.get("brief") or art.get("summary") or art["title"])[:20]
    out = dict(art)
    out["storyId"] = story_id
    out["id"] = story_id
    out["tags"] = tags
    out["brief"] = brief
    out["summary"] = brief
    out["icon"] = icon
    out["summaryIcon"] = icon
    out["summaryIconType"] = "emoji"
    out["alt"] = brief
    if grade:
        out["grade"] = grade
    return out


def _image_prompt(title: str) -> str:
    """生图提示词：16:9 横版、极少文字、超高清 Q 版卡通。"""
    return (f"根据（{title}）帮我生成一张16:9比例的图片，"
            f"图片里的文字极少，不超过5个字。超高清画质，Q版卡通风格。")


async def _generate_images_for_articles(
    articles: List[dict],
    date_str: str,
    task_tag: str,
    progress_cb: Optional[Callable[[int, int], Awaitable[None]]] = None,
) -> None:
    """并行生成 16:9 故事配图并落盘；生图失败时明确降级为 `/static/placeholder.png`。"""
    if not articles:
        return
    news_dir = settings.static_path / "news" / date_str
    news_dir.mkdir(parents=True, exist_ok=True)
    total = len(articles)
    done_count = 0

    async def run_one(idx: int, art: dict) -> None:
        nonlocal done_count
        sid = art.get("storyId") or _story_id(art["title"])
        path = news_dir / f"{sid}.png"
        if not path.exists():
            png = await render_story_image(_image_prompt(art["title"]), f"{task_tag}-{idx}")
            if png:
                path.write_bytes(png)
        art["imageUrl"] = f"/static/news/{date_str}/{sid}.png" if path.exists() else "/static/placeholder.png"
        done_count += 1
        if progress_cb:
            await progress_cb(done_count, total)

    await asyncio.gather(*[run_one(idx, art) for idx, art in enumerate(articles)])


async def _step_filter(
    items: List[dict],
    *,
    grade: str = GRADES[2],
    focus_category: str = "",
    forbidden_titles: Optional[List[str]] = None,
) -> List[dict]:
    if not items:
        return []
    style = _grade_style(grade)
    grade_label = "1~3 年级" if _bucket(grade) == SHARED_GRADE and grade == SHARED_GRADE else grade
    listing = "\n".join(
        f"{i + 1}. 【{it['source']}】{it['title']}：{it['summary'][:150]}"
        for i, it in enumerate(items))
    link_by_title = {it["title"]: it.get("link", "") for it in items}

    extra_lines = [f"当前目标读者为「{grade_label}」（{style['audience']}）。"]
    if focus_category and focus_category in TAG_SET:
        extra_lines.append(
            f"本次重点筛选「{focus_category}」主题新闻，仅保留确实与「{focus_category}」相关的条目。"
        )
    if forbidden_titles:
        sample = "\n".join(f"- {t}" for t in forbidden_titles[:80])
        extra_lines.append(
            f"以下为近期已发布或今日已入选标题，请勿选择重复或同一事件的不同角度报道：\n{sample}"
        )

    data = await chat_json(
        [{"role": "system", "content": FILTER_SYSTEM + "\n" + "\n".join(extra_lines)},
         {"role": "user", "content": f"候选新闻 {len(items)} 条：\n{listing}"}],
        deep_think=True)
    out = []
    for it in data.get("items", []):
        title = str(it.get("title") or "").strip()
        if not title:
            continue
        tags = [t for t in (it.get("tags") or []) if t in TAG_SET]
        if focus_category and focus_category in TAG_SET and focus_category not in tags:
            tags = [focus_category] + tags
        out.append({
            "title": title,
            "source": str(it.get("source") or "网络")[:40],
            "summary": str(it.get("summary") or "")[:200],
            "tags": tags or ([focus_category] if focus_category in TAG_SET else ["科技"]),
            "link": link_by_title.get(title, ""),
        })
    return out


async def _step_digest(
    candidates: List[dict],
    *,
    grade: str = GRADES[2],
    category: str = "",
) -> List[dict]:
    if not candidates:
        return []
    style = _grade_style(grade)
    grade_label = "1~3 年级" if _bucket(grade) == SHARED_GRADE and grade == SHARED_GRADE else grade
    max_digest = style["max_digest"]
    payload = [{
        "title": c["title"],
        "summary": c["summary"],
        "tags": c["tags"],
        "source": c["source"],
    } for c in candidates]
    grade_hint = (
        f"\n当前面向「{grade_label}」（{style['audience']}）：{style['tone']}。"
        f"digest 严格控制在 {max_digest} 字以内。"
    )
    if category and category in TAG_SET:
        grade_hint += f" 所属主分类为「{category}」。"

    data = await chat_json(
        [{"role": "system", "content": DIGEST_SYSTEM + grade_hint},
         {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}])
    by_title = {
        str(it.get("title") or "").strip(): it
        for it in data.get("items", []) if isinstance(it, dict)
    }
    out = []
    for c in candidates:
        hit = by_title.get(c["title"]) or {}
        out.append({
            "title": c["title"],
            "source": c["source"],
            "tags": c["tags"],
            "link": c.get("link", ""),
            "brief": str(hit.get("brief") or c["summary"])[:20],
            "icon": str(hit.get("icon") or "🌟")[:4],
            "digest": str(hit.get("digest") or c["summary"])[:max_digest],
            "terms": _parse_terms(hit.get("terms")),
            "generated": False,
        })
    return out


async def _fill_category_items(
    grade: str,
    category: str,
    count: int,
    *,
    forbidden_titles: List[str],
    candidates: Optional[List[dict]] = None,
    seed_topics: Optional[List[str]] = None,
) -> List[dict]:
    """为指定 (年级, 分类) 补齐 count 条互不重样的儿童新闻。"""
    if count <= 0:
        return []
    style = _grade_style(grade)
    grade_label = "1~3 年级" if _bucket(grade) == SHARED_GRADE and grade == SHARED_GRADE else grade
    max_digest = style["max_digest"]
    new_items: List[dict] = []
    blocked = list(forbidden_titles)

    for _ in range(4):
        if len(new_items) >= count:
            break
        missing = count - len(new_items)
        existing_block = "\n".join(f"- {t}" for t in blocked[:120]) or "（暂无）"
        pool_block = ""
        if candidates:
            pool_block = "\n\n当天候选参考：\n" + "\n".join(
                f"- {c['title']}：{c['summary'][:80]}" for c in candidates[:12]
            )
        seed_block = ""
        if seed_topics:
            seed_block = "\n可优先围绕以下多样化子主题展开，避免撞题：" + "、".join(seed_topics)

        sys_prompt = (
            FILL_SYSTEM
            + f"\n当前面向「{grade_label}」（{style['audience']}）：{style['tone']}。"
            + f"digest 严格控制在 {max_digest} 字以内。"
            + f"\n本次生成的所有条目必须属于「{category}」标签，内容紧扣{category}领域且各条题材互不相同。"
            + seed_block
        )
        user_prompt = (
            f"禁止重复或高度相关的标题清单（含历史 30 天及今日其他条目）：\n{existing_block}"
            f"{pool_block}\n\n请精准生成 {missing} 条全新「{category}」儿童新闻。"
        )
        data = await chat_json(
            [{"role": "system", "content": sys_prompt},
             {"role": "user", "content": user_prompt}],
            deep_think=True,
        )
        for it in data.get("items", []):
            if not isinstance(it, dict):
                continue
            title = str(it.get("title") or "").strip()
            if not title or len(new_items) >= count:
                continue
            if _too_similar(title, blocked, threshold=0.6):
                continue
            tags = [t for t in (it.get("tags") or []) if t in TAG_SET]
            tags = [category] + [t for t in tags if t != category]
            new_items.append({
                "title": title,
                "source": str(it.get("source") or "AI 整理")[:40],
                "tags": tags,
                "link": "",
                "brief": str(it.get("brief") or title)[:20],
                "icon": str(it.get("icon") or "🌟")[:4],
                "digest": str(it.get("digest") or it.get("summary") or title)[:max_digest],
                "terms": _parse_terms(it.get("terms")),
                "generated": True,
            })
            blocked.append(title)
    return new_items


# ---------------- 组装 ----------------
def _make_slides(articles: List[dict]) -> List[dict]:
    slides = []
    for art in articles[:CAROUSEL_COUNT]:
        slides.append({
            "id": f"slide-{art['storyId']}",
            "type": "story",
            "storyId": art["storyId"],
            "title": art["title"],
            "imageUrl": art["imageUrl"],
            "alt": art.get("alt") or art["title"],
        })
    while len(slides) < CAROUSEL_COUNT:
        slides.append({
            "id": f"slide-coming-{len(slides) + 1}",
            "type": "placeholder",
            "text": "敬请期待",
        })
    return slides


def _build_feed(
    articles: List[dict],
    grade: str,
    category: str = "推荐",
    *,
    date_str: Optional[str] = None,
    by_category: Optional[Dict[str, dict]] = None,
) -> dict:
    effective_date = date_str or _today_str()
    if by_category:
        default_cat = category if category in by_category else NEWS_CATEGORIES[0]
        slides = list(by_category[default_cat]["carouselSlides"])
    else:
        slide_pool = [a for a in articles if category in (a.get("tags") or [])] \
            if category != "推荐" else articles
        slides = _make_slides(slide_pool)

    visible = (
        list(NEWS_CATEGORIES)
        if by_category
        else (["推荐"] + list(dict.fromkeys(
            t for art in articles[:CAROUSEL_COUNT] for t in art.get("tags", [])
        )))[:4]
    )
    feed = {
        "date": effective_date,
        "version": _now_iso(),
        "grade": grade,
        "category": category if category in NEWS_CATEGORIES else (NEWS_CATEGORIES[0] if by_category else "推荐"),
        "categories": list(NEWS_CATEGORIES),
        "carouselVisibleCategories": visible,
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
    if by_category:
        feed["byCategory"] = by_category
    return feed


# ---------------- 每日凌晨定时生成核心 ----------------
async def generate_daily_shared_feed(
    date_str: str,
    raw_rss_items: List[dict],
) -> dict:
    """生成全年级共用的 4 个分类 × 8 条（轮播 3 + 卡片 5，共 32 条互不重样）并原子发布。"""
    history_titles, history_links = await load_history(SHARED_GRADE)
    # 先用历史黑名单过滤公共 RSS 池
    available_rss = [
        it for it in raw_rss_items
        if (not (it.get("link") or "").strip() or (it.get("link") or "").strip() not in history_links)
        and not _too_similar(it.get("title") or "", history_titles, threshold=0.65)
    ]

    today_titles: List[str] = []
    used_ids: set[str] = set()
    by_category: Dict[str, dict] = {}
    all_articles: List[dict] = []

    for cat_idx, category in enumerate(NEWS_CATEGORIES):
        forbidden = history_titles + today_titles
        cat_rss = [it for it in available_rss if not _too_similar(it.get("title") or "", today_titles, threshold=0.6)]

        candidates: List[dict] = []
        if cat_rss:
            filtered = await _step_filter(
                cat_rss,
                grade=SHARED_GRADE,
                focus_category=category,
                forbidden_titles=forbidden,
            )
            kept_titles: List[str] = []
            for cand in filtered:
                if _too_similar(cand["title"], forbidden + kept_titles, threshold=0.6):
                    continue
                kept_titles.append(cand["title"])
                candidates.append(cand)
                if len(candidates) >= NEWS_COUNT:
                    break

        selected = await _step_digest(candidates[:NEWS_COUNT], grade=SHARED_GRADE, category=category)
        if len(selected) < NEWS_COUNT:
            seeds = _pick_rotating_seeds(category, date_str, cat_idx)
            extra = await _fill_category_items(
                SHARED_GRADE,
                category,
                NEWS_COUNT - len(selected),
                forbidden_titles=forbidden + [a["title"] for a in selected],
                candidates=candidates,
                seed_topics=seeds,
            )
            selected.extend(extra)

        cat_articles: List[dict] = []
        for raw_art in selected[:NEWS_COUNT]:
            sid = _unique_story_id(raw_art["title"], used_ids)
            cat_articles.append(
                _normalize_article(raw_art, story_id=sid, primary_tag=category, grade=SHARED_GRADE)
            )

        await _generate_images_for_articles(
            cat_articles, date_str, f"daily-{date_str}-shared-{cat_idx}"
        )

        slides = _make_slides(cat_articles)
        by_category[category] = {
            "carouselSlides": slides,
            "articles": cat_articles,
        }
        today_titles.extend(a["title"] for a in cat_articles)
        all_articles.extend(cat_articles)
        logger.info("[%s][shared][%s] 分类生成完成：%d 条（轮播 %d + 卡片 %d）",
                    date_str, category, len(cat_articles),
                    min(CAROUSEL_COUNT, len(cat_articles)),
                    max(0, len(cat_articles) - CAROUSEL_COUNT))

    feed = _build_feed(
        all_articles,
        SHARED_GRADE,
        NEWS_CATEGORIES[0],
        date_str=date_str,
        by_category=by_category,
    )
    await publish_grade_feed(SHARED_GRADE, date_str, feed, all_articles)
    return feed


def cleanup_old_news_images(today_date_str: str, retention_days: int) -> int:
    """清理早于保留天数的 `static/news/YYYY-MM-DD` 目录，返回删除目录数。"""
    news_root = settings.static_path / "news"
    if not news_root.is_dir():
        return 0
    try:
        base_day = date.fromisoformat(today_date_str)
    except ValueError:
        base_day = _now_dt().date()
    cutoff_day = base_day - timedelta(days=max(1, retention_days))

    removed = 0
    for child in news_root.iterdir():
        if not child.is_dir():
            continue
        try:
            folder_day = date.fromisoformat(child.name)
        except ValueError:
            continue
        if folder_day < cutoff_day:
            shutil.rmtree(child, ignore_errors=True)
            removed += 1
            logger.info("已清理过期新闻图片目录：%s", child)
    return removed


async def run_daily_news_job(
    grades: Optional[List[str]] = None,
    force: bool = False,
    target_date: Optional[str] = None,
) -> dict:
    """凌晨 04:00 批处理入口：加锁 -> 抓取公共 RSS -> 生成一套全年级共用新闻 -> 清理旧图。"""
    date_str = target_date or _today_str()
    r = rds()
    lock_key = CRON_LOCK_KEY.format(date=date_str)
    if not force:
        acquired = await r.set(lock_key, _now_iso(), nx=True, ex=7200)
        if not acquired:
            logger.info("[%s] 已有定时任务锁，跳过重复执行", date_str)
            return {
                "date": date_str,
                "status": "skipped",
                "reason": "already_locked",
                "shared": True,
                "gradesDone": [],
                "errors": {},
            }

    started_at = _now_iso()
    status_key = CRON_STATUS_KEY.format(date=date_str)

    async def save_status(status: str, grades_done: List[str], errors: Dict[str, str],
                          finished_at: str = "") -> None:
        payload = {
            "date": date_str,
            "status": status,
            "shared": True,
            "startedAt": started_at,
            "finishedAt": finished_at,
            "gradesDone": grades_done,
            "errors": errors,
        }
        await r.set(status_key, json.dumps(payload, ensure_ascii=False), ex=_feed_ttl_seconds())

    grades_done: List[str] = []
    errors: Dict[str, str] = {}
    await save_status("running", grades_done, errors)

    raw_rss_items: List[dict] = []
    if settings.rss_list:
        try:
            raw_rss_items = await rss_service.fetch_today_items(settings.rss_list)
            logger.info("[%s] 公共 RSS 抓取完成，候选 %d 条", date_str, len(raw_rss_items))
        except Exception as exc:  # noqa: BLE001
            logger.warning("[%s] 公共 RSS 抓取异常，将由 AI 主题轮换补齐: %s", date_str, exc)

    max_attempts = max(1, settings.news_cron_retry_count)
    retry_delay = max(0, settings.news_cron_retry_delay)

    last_exc: Optional[Exception] = None
    succeeded = False
    for attempt in range(max_attempts):
        try:
            await generate_daily_shared_feed(date_str, raw_rss_items)
            grades_done = list(GRADES)
            succeeded = True
            break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            logger.exception(
                "[%s][shared] 每日生成失败 (attempt %d/%d)",
                date_str, attempt + 1, max_attempts,
            )
            if attempt < max_attempts - 1 and retry_delay > 0:
                await asyncio.sleep(retry_delay)
    if not succeeded:
        errors[SHARED_GRADE] = str(last_exc or "unknown error")[:300]

    removed_dirs = cleanup_old_news_images(date_str, settings.news_image_retention_days)
    final_status = "done" if not errors else "error"
    finished_at = _now_iso()
    await save_status(final_status, grades_done, errors, finished_at=finished_at)

    if errors and not force:
        await r.delete(lock_key)

    summary = {
        "date": date_str,
        "status": final_status,
        "shared": True,
        "startedAt": started_at,
        "finishedAt": finished_at,
        "gradesDone": grades_done,
        "errors": errors,
        "cleanedImageDirs": removed_dirs,
    }
    logger.info("[%s] 每日新闻任务结束：%s", date_str, json.dumps(summary, ensure_ascii=False))
    return summary


async def seed_default_news_if_empty() -> bool:
    """当 Redis 尚未存在生效新闻期次时，载入内置样例新闻与配图。"""
    if await load_active_feed(SHARED_GRADE) is not None:
        return False

    seed_file = settings.data_path / "news_seed" / "feed.json"
    if not seed_file.is_file():
        return False

    try:
        feed = json.loads(seed_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("读取内置新闻种子失败: %s", exc)
        return False

    if not isinstance(feed, dict) or not (feed.get("articles") or feed.get("byCategory")):
        return False

    date_str = str(feed.get("date") or _today_str())
    version = str(feed.get("version") or date_str)
    feed["date"] = date_str
    feed["version"] = version
    feed["grade"] = SHARED_GRADE

    ttl = _feed_ttl_seconds()
    r = rds()
    await r.set(
        FEED_KEY.format(date=date_str, grade=SHARED_GRADE),
        json.dumps(feed, ensure_ascii=False),
        ex=ttl,
    )
    meta = {
        "date": date_str,
        "version": version,
        "updatedAt": int(time.time()),
        "categories": list(feed.get("categories") or NEWS_CATEGORIES),
    }
    await r.set(
        LATEST_FEED_KEY.format(grade=SHARED_GRADE),
        json.dumps(meta, ensure_ascii=False),
        ex=ttl,
    )
    articles = list(feed.get("articles") or [])
    if articles:
        await record_history(SHARED_GRADE, articles)
    logger.info("已载入内置默认新闻（date=%s, articles=%d）", date_str, len(articles))
    return True


def seconds_until_next_publish(
    now_dt: Optional[datetime] = None,
    publish_hour: Optional[int] = None,
) -> float:
    """计算距离下一次每日发布时刻（默认 Asia/Shanghai 04:00）的剩余秒数。"""
    current = now_dt or _now_dt()
    hour = settings.news_publish_hour if publish_hour is None else publish_hour
    hour = max(0, min(23, int(hour)))
    target = current.replace(hour=hour, minute=0, second=0, microsecond=0)
    if current >= target:
        target = target + timedelta(days=1)
    return max(1.0, (target - current).total_seconds())


async def daily_news_scheduler_loop(stop_event: asyncio.Event) -> None:
    """单进程运行时的凌晨定时调度循环；到点执行当日新闻生成并推送更新。"""
    while not stop_event.is_set():
        wait_sec = seconds_until_next_publish()
        logger.info(
            "每日新闻内置调度器已就绪：约 %.1f 小时后（%02d:00 %s）执行下一轮生成",
            wait_sec / 3600,
            max(0, min(23, int(settings.news_publish_hour))),
            settings.news_timezone,
        )
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=wait_sec)
            break
        except asyncio.TimeoutError:
            pass
        try:
            await run_daily_news_job()
        except Exception:  # noqa: BLE001
            logger.exception("内置凌晨新闻调度执行失败，将在下一周期重试")


# ---------------- 兼容原有手动触发 / 补齐任务 ----------------
async def run_generate_task(task_id: str, grade: str,
                            category: str = "推荐") -> None:
    """交互式后台执行完整 pipeline；全年级共用同一套新闻内容。"""
    started = asyncio.get_event_loop().time()
    try:
        date_str = _today_str()
        history_titles, history_links = await load_history(SHARED_GRADE)
        await set_task(task_id, status="run", step="fetch", progress=2,
                       grade=grade, cached="false", error="")

        # Step1 RSS 抓取聚合（附带跨天避重）
        items = await rss_service.fetch_today_items(
            settings.rss_list,
            exclude_links=history_links,
            exclude_titles=history_titles,
        )
        await set_task(task_id, progress=15)
        logger.info("[%s] Step1 RSS 完成，候选 %d 条，耗时 %.1fs",
                    task_id, len(items),
                    asyncio.get_event_loop().time() - started)

        # Step2 LLM 粗筛（深思考）
        await set_task(task_id, step="filter", progress=18)
        candidates = await _step_filter(
            items,
            grade=SHARED_GRADE,
            focus_category=category if category in TAG_SET else "",
            forbidden_titles=history_titles,
        )
        await set_task(task_id, progress=40)
        logger.info("[%s] Step2 粗筛完成 %d 条，耗时 %.1fs", task_id, len(candidates),
                    asyncio.get_event_loop().time() - started)

        # Step3 LLM 摘要改写
        await set_task(task_id, step="digest", progress=45)
        selected = await _step_digest(
            candidates[:NEWS_COUNT],
            grade=SHARED_GRADE,
            category=category if category in TAG_SET else "",
        )
        await set_task(task_id, progress=60)
        logger.info("[%s] Step3 摘要完成 %d 条，耗时 %.1fs", task_id, len(selected),
                    asyncio.get_event_loop().time() - started)

        # Step4 数量补齐
        focus_tag = category if category in TAG_SET else ""
        if len(selected) < NEWS_COUNT:
            await set_task(task_id, step="fill", progress=62)
            extra = await _fill_category_items(
                SHARED_GRADE,
                focus_tag or NEWS_CATEGORIES[0],
                NEWS_COUNT - len(selected),
                forbidden_titles=history_titles + [a["title"] for a in selected],
                candidates=candidates,
                seed_topics=_pick_rotating_seeds(focus_tag or NEWS_CATEGORIES[0], date_str, 0),
            )
            selected.extend(extra)
        if focus_tag:
            tagged = [a for a in selected if focus_tag in (a.get("tags") or [])]
            if len(tagged) < NEWS_COUNT:
                extra = await _fill_category_items(
                    SHARED_GRADE,
                    focus_tag,
                    NEWS_COUNT - len(tagged),
                    forbidden_titles=history_titles + [a["title"] for a in selected],
                    seed_topics=_pick_rotating_seeds(focus_tag, date_str, 1),
                )
                selected.extend(extra)
        await set_task(task_id, progress=66)

        used_ids: set[str] = set()
        normalized = [
            _normalize_article(
                art,
                story_id=_unique_story_id(art["title"], used_ids),
                primary_tag=focus_tag or None,
                grade=SHARED_GRADE,
            )
            for art in selected
        ]

        # Step5 生图
        await set_task(task_id, step="image", progress=68)

        async def on_img_progress(done_cnt: int, total_cnt: int) -> None:
            await set_task(task_id, progress=68 + int(26 * done_cnt / max(1, total_cnt)))

        await _generate_images_for_articles(normalized, date_str, task_id, progress_cb=on_img_progress)
        logger.info("[%s] Step5 生图完成，耗时 %.1fs", task_id,
                    asyncio.get_event_loop().time() - started)

        # Step6 组装并原子发布
        feed = _build_feed(normalized, SHARED_GRADE, category, date_str=date_str)
        await set_task(task_id, step="pack", progress=96)
        await publish_grade_feed(SHARED_GRADE, date_str, feed, normalized)
        await set_task(task_id, status="done", step="pack", progress=100,
                       feed=json.dumps(feed, ensure_ascii=False))
        logger.info("[%s] Step6 完成，总耗时 %.1fs", task_id,
                    asyncio.get_event_loop().time() - started)
    except Exception as exc:  # noqa: BLE001
        logger.exception("[%s] pipeline 失败", task_id)
        await set_task(task_id, status="error", error=str(exc)[:300])


async def supplement_category_task(task_id: str, grade: str,
                                   category: str) -> None:
    """当日缓存已存在但缺少所选标签内容：为该标签追加生成若干条并原子发布。"""
    started = asyncio.get_event_loop().time()
    try:
        await set_task(task_id, status="run", step="filter", progress=10,
                       grade=grade, cached="false", error="")
        feed = await load_active_feed(SHARED_GRADE)
        if not feed:
            await run_generate_task(task_id, grade, category)
            return
        date_str = str(feed.get("date") or _today_str())
        existing = list(feed.get("articles") or [])
        history_titles, _ = await load_history(SHARED_GRADE)
        existing_titles = [a["title"] for a in existing if a.get("title")]
        used_ids = {str(a.get("storyId")) for a in existing if a.get("storyId")}

        matching = [a for a in existing if category in (a.get("tags") or [])]
        need = max(3, min(NEWS_COUNT, NEWS_COUNT - len(matching)))

        await set_task(task_id, step="digest", progress=30)
        new_raw = await _fill_category_items(
            SHARED_GRADE,
            category,
            need,
            forbidden_titles=history_titles + existing_titles,
            seed_topics=_pick_rotating_seeds(category, date_str, 2),
        )
        new_items = [
            _normalize_article(
                art,
                story_id=_unique_story_id(art["title"], used_ids),
                primary_tag=category,
                grade=SHARED_GRADE,
            )
            for art in new_raw
        ]

        await set_task(task_id, step="image", progress=55)

        async def on_img_progress(done_cnt: int, total_cnt: int) -> None:
            await set_task(task_id, progress=55 + int(35 * done_cnt / max(1, total_cnt)))

        await _generate_images_for_articles(new_items, date_str, task_id, progress_cb=on_img_progress)
        await set_task(task_id, step="pack", progress=92)

        merged = existing + new_items
        feed["articles"] = merged
        feed["version"] = _now_iso()
        tagged = [a for a in merged if category in (a.get("tags") or [])]
        slides = _make_slides(tagged)
        by_cat = feed.get("byCategory")
        if isinstance(by_cat, dict):
            by_cat[category] = {
                "carouselSlides": slides,
                "articles": tagged[:NEWS_COUNT],
            }
        if slides:
            feed["carouselSlides"] = slides
            feed["carouselVisibleCategories"] = (
                ["推荐", category] + list(dict.fromkeys(
                    t for a in tagged[:3] for t in a.get("tags", [])
                ))
            )[:4]

        await publish_grade_feed(SHARED_GRADE, date_str, feed, new_items)
        await set_task(task_id, status="done", step="pack", progress=100)
        logger.info("[%s] 类目追加完成 +%d 条（%s），耗时 %.1fs",
                    task_id, len(new_items), category,
                    asyncio.get_event_loop().time() - started)
    except Exception as exc:  # noqa: BLE001
        logger.exception("[%s] 类目追加失败", task_id)
        await set_task(task_id, status="error", error=str(exc)[:300])
