# -*- coding: utf-8 -*-
"""知天下每日凌晨 04:00 定时生成、跨天去重、3+5 不重复与 SSE 实时推送测试。"""
import asyncio
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import httpx

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import deps  # noqa: E402
from app.config import GRADES, NEWS_CATEGORIES, settings  # noqa: E402
from app.main import _ensure_static, app  # noqa: E402
from app.routers import news as news_router  # noqa: E402
from app.services import news_pipeline, rss as rss_service  # noqa: E402


class _FakePubSub:
    def __init__(self, broker: dict[str, list[asyncio.Queue]]) -> None:
        self._broker = broker
        self._channels: list[str] = []
        self._queue: asyncio.Queue = asyncio.Queue()

    async def subscribe(self, channel: str) -> None:
        self._channels.append(channel)
        self._broker.setdefault(channel, []).append(self._queue)

    async def unsubscribe(self, channel: str) -> None:
        queues = self._broker.get(channel, [])
        if self._queue in queues:
            queues.remove(self._queue)
        if channel in self._channels:
            self._channels.remove(channel)

    async def get_message(self, ignore_subscribe_messages: bool = True, timeout: float = 1.0):
        try:
            return await asyncio.wait_for(self._queue.get(), timeout=min(timeout, 0.05))
        except asyncio.TimeoutError:
            return None

    async def aclose(self) -> None:
        for ch in list(self._channels):
            await self.unsubscribe(ch)


class _FakeAsyncRedis:
    """内存版异步 Redis，支持字符串、Hash、ZSET 与 Pub/Sub。"""

    def __init__(self) -> None:
        self.kv: dict[str, str] = {}
        self.hashes: dict[str, dict[str, str]] = {}
        self.zsets: dict[str, dict[str, float]] = {}
        self.broker: dict[str, list[asyncio.Queue]] = {}

    async def ping(self) -> bool:
        return True

    async def get(self, key: str):
        return self.kv.get(key)

    async def set(self, key: str, value: str, nx: bool = False, ex: int | None = None):
        if nx and key in self.kv:
            return False
        self.kv[key] = value
        return True

    async def delete(self, key: str) -> int:
        existed = 1 if key in self.kv else 0
        self.kv.pop(key, None)
        return existed

    async def expire(self, key: str, ttl: int) -> bool:
        return True

    async def incr(self, key: str) -> int:
        val = int(self.kv.get(key) or 0) + 1
        self.kv[key] = str(val)
        return val

    async def hset(self, key: str, mapping: dict) -> int:
        bucket = self.hashes.setdefault(key, {})
        for k, v in mapping.items():
            bucket[str(k)] = str(v)
        return len(mapping)

    async def hgetall(self, key: str) -> dict:
        return dict(self.hashes.get(key) or {})

    async def zadd(self, key: str, mapping: dict) -> int:
        bucket = self.zsets.setdefault(key, {})
        for member, score in mapping.items():
            bucket[str(member)] = float(score)
        return len(mapping)

    async def zremrangebyscore(self, key: str, min_score, max_score) -> int:
        bucket = self.zsets.get(key)
        if not bucket:
            return 0
        hi = float(max_score)
        to_del = [m for m, s in bucket.items() if s <= hi]
        for m in to_del:
            del bucket[m]
        return len(to_del)

    async def zrevrange(self, key: str, start: int, stop: int) -> list[str]:
        bucket = self.zsets.get(key) or {}
        ordered = [m for m, _ in sorted(bucket.items(), key=lambda kv: kv[1], reverse=True)]
        end = None if stop == -1 else stop + 1
        return ordered[start:end]

    async def zrange(self, key: str, start: int, stop: int) -> list[str]:
        bucket = self.zsets.get(key) or {}
        ordered = [m for m, _ in sorted(bucket.items(), key=lambda kv: kv[1])]
        end = None if stop == -1 else stop + 1
        return ordered[start:end]

    async def publish(self, channel: str, message: str) -> int:
        queues = self.broker.get(channel) or []
        for q in queues:
            await q.put({"type": "message", "channel": channel, "data": message})
        return len(queues)

    def pubsub(self) -> _FakePubSub:
        return _FakePubSub(self.broker)

    async def aclose(self) -> None:
        return None


_MOCK_THEMES = {
    "科技": [
        "火星探测车钻探岩石样本", "深海机器鱼观测珊瑚礁", "北斗卫星精准指引农机",
        "太阳能滑翔机绕地球飞行", "超导磁悬浮列车高速试跑", "智能垃圾分类机器人上岗",
        "天文望远镜拍到星云宝宝", "柔性电子皮肤助假肢感知", "无人机群点亮城市夜空",
        "量子通信实验突破百公里", "海上风电巨型叶片投产", "太空菜园收获新鲜生菜",
        "极地科考破冰船顺利起航", "虚拟博物馆还原恐龙时代", "全息投影课堂走进乡村",
        "新型海水淡化膜高效净水",
    ],
    "自然": [
        "青藏高原藏羚羊顺利迁徙", "长江江豚种群数量稳步回升", "红树林湿地吸引珍稀白鹭",
        "蜜蜂团队合作建造六角蜂巢", "热带雨林发现发光小蘑菇", "东北雪乡迎来越冬丹顶鹤",
        "沙漠固沙灌木织出绿色屏障", "海洋科学家记录蓝鲸歌声", "洞穴萤火虫点亮地下长河",
        "千年银杏古树抽出了新芽", "海龟宝宝月夜奔向大海", "雪山红外相机拍到雪豹",
        "火山温泉附近发现耐热微生物", "蝴蝶翅膀鳞片折射彩虹光", "北极狐换上雪白冬装",
        "淡水湖泊水草恢复清澈",
    ],
    "艺术": [
        "儿童皮影戏演绎神笔马良", "敦煌壁画数字修复开放参观", "亲子交响音乐会奏响森林曲",
        "非遗剪纸传承人走进小学", "少年陶艺展捏出奇幻城堡", "古筝与钢琴跨界合奏童谣",
        "传统蓝印花布扎染体验营", "城市高架桥变身童话彩绘墙", "动画配音大师揭秘小动物声线",
        "木偶戏大师操控飞天仙女", "故宫文物修复师讲述钟表故事", "少儿合唱团唱响二十四节气",
        "光影沉浸展让水墨画动起来", "竹编手艺人编织萌趣小熊猫", "古籍雕版印刷体验课开讲",
        "建筑师用几何积木建图书馆",
    ],
    "体育": [
        "校园足球小将绿茵场夺冠", "青少年花样滑冰旋转飞跃", "小学乒乓球团体赛逆转获胜",
        "少儿游泳小将刷新百米纪录", "亲子马拉松欢乐起跑迎朝阳", "校园花样跳绳挑战极限速度",
        "青少年攀岩比赛勇攀高峰", "小骑手山地自行车穿越林间", "围棋少年擂台赛妙手解围",
        "帆船训练营乘风破浪扬帆", "校园武术队展示刚劲太极拳", "羽毛球双打少年默契配合",
        "体操小花平衡木稳稳落地", "越野滑雪小队员挑战雪道", "接力短跑传棒瞬间点燃全场",
        "街头滑板少年腾空翻转",
    ],
}


_DAY2_TITLES = [
    "机器狗学跳机械舞", "太阳能车穿越沙漠", "极地浮标传回冰温", "全息黑板演示星系",
    "风力风车点亮海岛", "海洋滑翔机探深沟", "磁力积木拼出大桥", "星空雷达捕捉流星",
    "绿洲树苗防风固沙", "雪豹幼崽学会攀岩", "白鲸家族合唱新歌", "候鸟驿站迎来大雁",
    "珊瑚保育员种海底花", "松鼠储粮库藏满松果", "萤火虫谷夜空闪烁", "竹海熊猫开心啃竹",
    "皮影艺人演西游记", "扎染坊染出云朵布", "陶泥工坊烧制小杯", "交响乐团演奏春曲",
    "古筝教室传出流水声", "彩色壁画扮靓旧墙", "雕版印刷印出福字", "木偶剧场演活童话",
    "绿茵小将射入制胜球", "跳水新星压住水花", "花滑少年冰面旋转", "乒乓小将连续扣杀",
    "登山小队登顶晨峰", "骑行社团穿过花道", "围棋擂台妙手赢棋", "帆船营地乘风起航",
    "太空实验室培育水稻", "量子计算机解开难题", "无人农场自动收割麦", "海底隧道连通两座城",
    "激光雷达测绘古城", "电子导盲犬帮人出行", "微藻材料净化湖水", "声波灭火器扑灭小火",
    "东北湿地现东方白鹳", "海南雨林长出野生兰", "青海湖畔天鹅翩跹飞", "热带珊瑚产卵如雪飘",
    "高山草甸开满野花", "红树根系保护小鱼苗", "火山湖面升起五彩雾", "沙漠下雨开出紫花海",
    "敦煌飞天壁画重现光彩", "少儿京剧团唱响花木兰", "折纸大师叠出千纸鹤", "竹笛演奏家吹出鸟鸣",
    "沙画表演讲述丝绸路", "剪纸展呈现十二生肖", "儿童话剧演森林奇遇", "弦乐四重奏奏响森林",
    "校园排球联赛激烈扣球", "越野滑雪冲过雪坡", "少儿攀冰勇攀水晶壁", "武术少年挥拳虎虎生风",
    "花样游泳水中绽莲花", "轮滑小将绕桩如飞燕", "短跑接力冲刺破风行", "体操小将双杠稳稳停",
    "智能显微镜看清细胞", "仿生蜂鸟扑翼飞高原", "地热电站送来暖气", "柔性屏幕卷进笔袋",
    "南极科考队建新气象站", "云端气象台预报彩虹", "数字博物馆逛遍兵马俑", "语音翻译机听懂方言",
    "金丝猴家族荡过树梢", "中华鲟游回长江故乡", "帝企鹅宝宝挤在一起暖", "蝴蝶谷现百种彩蝶",
    "荒漠狐狸大耳朵散热", "河狸兄弟筑起小水坝", "白鱀豚保护宣传周启动", "陨石坑里发现矿石",
    "糖画艺人在街角作画", "青花瓷瓶画上航天梦", "民族铜鼓敲出丰收调", "光影雕塑随风变形状",
    "水彩画册记录四季景", "木版年画刻出小福娃", "少儿打击乐团敲响锅碗", "手工艺人编出稻草龙",
    "青少年冰球赛激烈对抗", "校园跳高选手飞跃横杆", "水上皮划艇穿过急流", "羽毛球赛打出绝妙网前",
    "射箭小将正中十环靶", "健美操队展现活力舞步", "定向越野森林找路标", "趣味障碍跑欢笑满场",
]
_DAY2_TAG_WORDS = ["甲", "乙", "丙", "丁", "戊", "己", "庚", "辛", "壬", "癸", "子", "丑", "寅", "卯", "辰", "巳"]


def _make_fake_chat(day_tag: str, include_duplicate_attempt: bool = False):
    """构造确定性 LLM mock：按年级、类目生成互不重样新闻；可选在第 1 轮注入重复标题测试去重。"""
    call_counter = {"n": 0}
    first_fill_done = {"flag": False}
    theme_cursor = {cat: 0 for cat in NEWS_CATEGORIES}

    async def fake_chat_json(messages, *, deep_think: bool = False, vision: bool = False):
        sys_msg = messages[0]["content"]
        user_msg = messages[1]["content"]

        # 识别年级与当前分类
        grade = "三年级"
        for g in GRADES:
            if f"「{g}」" in sys_msg:
                grade = g
                break
        category = "科技"
        for cat in NEWS_CATEGORIES:
            if f"「{cat}」" in sys_msg:
                category = cat
                break

        if "候选新闻" in user_msg:
            # _step_filter：把候选新闻挑出适合本类目的条目
            items = []
            for line in user_msg.splitlines()[1:]:
                if "】" not in line or "：" not in line:
                    continue
                after_source = line.split("】", 1)[1]
                title, summary = after_source.split("：", 1)
                if f"[{category}]" in title or category in title:
                    items.append({
                        "title": title.strip(),
                        "source": "科普报",
                        "summary": summary.strip(),
                        "tags": [category],
                    })
            return {"items": items}

        if "禁止重复或高度相关的标题清单" in user_msg:
            # _fill_category_items
            call_counter["n"] += 1
            batch_id = call_counter["n"]
            items = []
            if include_duplicate_attempt and not first_fill_done["flag"]:
                first_fill_done["flag"] = True
                # 故意返回一条已在禁止清单中的旧标题，验证硬去重拦截
                for line in user_msg.splitlines():
                    if line.startswith("- ") and "暂无" not in line:
                        items.append({
                            "title": line[2:].strip(),
                            "source": "AI 整理",
                            "summary": "重复测试条目",
                            "brief": "测试拦截重复新闻",
                            "icon": "🛰️",
                            "digest": "这条应当被去重过滤。",
                            "terms": [{"term": "去重", "explain": "把重复的去掉"}],
                            "tags": [category],
                        })
                        break
            pool = _MOCK_THEMES[category]
            for idx in range(8):
                cur = theme_cursor[category]
                theme_cursor[category] += 1
                base_theme = pool[cur % len(pool)]
                cycle = cur // len(pool)
                grade_tag = {"一年级": "启蒙", "二年级": "成长", "三年级": "探究"}.get(grade, "全龄")
                if day_tag == "Day1":
                    if cycle == 0:
                        title = f"{base_theme}·{grade_tag}号"
                    else:
                        title = f"快讯：{grade_tag}观察员看{base_theme}（{cur}）"
                else:
                    global_idx = (list(NEWS_CATEGORIES).index(category) * 32 + cur)
                    base_d2 = _DAY2_TITLES[global_idx % len(_DAY2_TITLES)]
                    suffix_w = _DAY2_TAG_WORDS[(global_idx // len(_DAY2_TITLES)) % len(_DAY2_TAG_WORDS)]
                    grade_short = {"一年级": "小", "二年级": "中", "三年级": "大"}.get(grade, "共")
                    title = f"{base_d2}{grade_short}{suffix_w}{global_idx}"
                items.append({
                    "title": title,
                    "source": "AI 整理",
                    "summary": f"{day_tag} {grade} {category} 新鲜故事概述 {idx + 1}",
                    "brief": f"{category}速览：{base_theme[:10]}",
                    "icon": "🚀" if category == "科技" else "🌿",
                    "digest": f"这是面向{grade}小朋友的{base_theme}故事。想一想，如果让你来设计会怎么样？",
                    "terms": [{"term": f"{category}词条{cur}", "explain": "用简单的话解释科学道理"}],
                    "tags": [category],
                })
            return {"items": items}

        # _step_digest
        candidates = json.loads(user_msg)
        return {
            "items": [
                {
                    "title": c["title"],
                    "brief": f"今日速览：{c['title'][:10]}",
                    "icon": "🌟",
                    "digest": f"{grade}专属解读：{c['title']}，{c['summary']}。想一想为什么会这样呢？",
                    "terms": [{"term": "小百科", "explain": "帮小朋友认识新事物"}],
                }
                for c in candidates
            ]
        }

    return fake_chat_json


class DailyNewsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.orig_static_dir = settings.static_dir
        self.orig_rss_sources = settings.rss_sources
        self.orig_retry_delay = settings.news_cron_retry_delay
        settings.static_dir = self.tmp_dir.name
        settings.rss_sources = "https://mock.rss/feed.xml"
        settings.news_cron_retry_delay = 0

        self.fake_redis = _FakeAsyncRedis()
        self.orig_redis_client = deps.redis_client
        deps.redis_client = self.fake_redis

    async def asyncTearDown(self) -> None:
        deps.redis_client = self.orig_redis_client
        settings.static_dir = self.orig_static_dir
        settings.rss_sources = self.orig_rss_sources
        settings.news_cron_retry_delay = self.orig_retry_delay
        self.tmp_dir.cleanup()

    async def test_daily_job_shared_four_categories_3_plus_5_and_rollover(self) -> None:
        day1 = "2026-12-06"
        rss_day1 = [
            {
                "title": "[科技] 新一代深空探测卫星升空",
                "source": "科普中国",
                "summary": "探测卫星带着科学仪器出发啦",
                "published": day1,
                "link": "https://rss.example/day1-tech-1",
            },
            {
                "title": "[自然] 东北虎豹国家公园迎来小幼崽",
                "source": "自然画报",
                "summary": "森林保护区生态环境越来越好了",
                "published": day1,
                "link": "https://rss.example/day1-nature-1",
            },
        ]

        async def fake_fetch_rss(sources, **kwargs):
            return list(rss_day1)

        image_calls = {"count": 0}

        async def fake_render_image(prompt: str, session: str, retries: int = 2):
            image_calls["count"] += 1
            return b"\x89PNG\r\n\x1a\nfake-image-bytes"

        with (
            patch.object(rss_service, "fetch_today_items", side_effect=fake_fetch_rss),
            patch.object(news_pipeline, "chat_json", side_effect=_make_fake_chat("Day1")),
            patch.object(news_pipeline, "render_story_image", side_effect=fake_render_image),
            patch.object(news_pipeline, "_today_str", return_value=day1),
        ):
            summary = await news_pipeline.run_daily_news_job(target_date=day1)

        self.assertEqual(summary["status"], "done")
        self.assertTrue(summary["shared"])
        self.assertEqual(summary["errors"], {})
        self.assertEqual(set(summary["gradesDone"]), set(GRADES))
        # 全年级共用一套：每日只生成 32 张配图，而非 96 张
        self.assertEqual(image_calls["count"], 32)
        self.assertIsNotNone(await self.fake_redis.get(f"news:feed:{day1}:shared"))
        self.assertIsNotNone(await self.fake_redis.get("news:feed:latest:shared"))

        # 验证共用的 4 个分类 × 8 条 = 32 条全部不重复，且各年级读到一致内容
        shared_feed = await news_pipeline.load_active_feed(news_pipeline.SHARED_GRADE)
        self.assertIsNotNone(shared_feed)
        self.assertEqual(shared_feed["date"], day1)
        titles = [a["title"] for a in shared_feed["articles"]]
        ids = [a["storyId"] for a in shared_feed["articles"]]
        self.assertEqual(len(titles), 32)
        self.assertEqual(len(set(titles)), 32)
        self.assertEqual(len(set(ids)), 32)
        for cat in NEWS_CATEGORIES:
            bucket = shared_feed["byCategory"][cat]
            self.assertEqual(len(bucket["carouselSlides"]), 3)
            self.assertEqual(len(bucket["articles"]), 8)

        # 通过 FastAPI 路由验证 3 个年级拿到的内容完全一致且每类 3 轮播 + 5 卡片互不重叠
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            titles_by_grade_cat = {}
            for grade in GRADES:
                for cat in NEWS_CATEGORIES:
                    resp = await client.get(
                        "/api/v1/news/feed",
                        params={"category": cat, "grade": grade},
                    )
                    self.assertEqual(resp.status_code, 200)
                    body = resp.json()
                    self.assertEqual(body["code"], 0)
                    data = body["data"]
                    self.assertTrue(data["ready"])
                    self.assertEqual(data["grade"], grade)
                    slides = data["carouselSlides"]
                    cards = data["articles"]
                    self.assertEqual(len(slides), 3)
                    self.assertEqual(len(cards), 5)
                    slide_ids = {s["storyId"] for s in slides if s["type"] == "story"}
                    card_ids = {c["storyId"] for c in cards}
                    self.assertEqual(len(slide_ids), 3)
                    self.assertEqual(len(card_ids), 5)
                    self.assertTrue(slide_ids.isdisjoint(card_ids))
                    for art in cards:
                        self.assertTrue(art["imageUrl"].startswith(f"/static/news/{day1}/"))
                        self.assertTrue(art["summaryIcon"])
                    titles_by_grade_cat[(grade, cat)] = (
                        [s["title"] for s in slides],
                        [c["title"] for c in cards],
                    )

            for cat in NEWS_CATEGORIES:
                self.assertEqual(titles_by_grade_cat[("一年级", cat)], titles_by_grade_cat[("三年级", cat)])
                self.assertEqual(titles_by_grade_cat[("二年级", cat)], titles_by_grade_cat[("三年级", cat)])

            # 模拟跨午夜 00:00~04:00 空窗期：日期已变成次日，但 4 点任务尚未跑
            with (
                patch.object(news_pipeline, "_today_str", return_value="2026-12-07"),
                patch.object(news_router, "_today_str", return_value="2026-12-07"),
            ):
                rollover_resp = await client.get(
                    "/api/v1/news/feed",
                    params={"category": "科技", "grade": "一年级"},
                )
                self.assertEqual(rollover_resp.status_code, 200)
                rollover_data = rollover_resp.json()["data"]
                self.assertTrue(rollover_data["ready"])
                self.assertEqual(rollover_data["date"], day1)
                first_id = rollover_data["articles"][0]["storyId"]

                story_resp = await client.get(
                    f"/api/v1/news/stories/{first_id}",
                    params={"grade": "一年级"},
                )
                self.assertEqual(story_resp.status_code, 200)
                self.assertEqual(story_resp.json()["code"], 0)

    async def test_cross_day_deduplication_day1_vs_day2(self) -> None:
        day1 = "2026-12-06"
        day2 = "2026-12-07"
        shared_rss = [
            {
                "title": "[科技] 重复旧闻：高速悬浮列车测试",
                "source": "科技日报",
                "summary": "昨天发过的科技新闻",
                "published": day1,
                "link": "https://rss.example/shared-1",
            }
        ]
        day2_rss = shared_rss + [
            {
                "title": "[艺术] 儿童非遗剪纸作品展开幕",
                "source": "文化报",
                "summary": "孩子们剪出可爱的生肖图案",
                "published": day2,
                "link": "https://rss.example/day2-art-1",
            }
        ]

        async def fake_render_image(prompt: str, session: str, retries: int = 2):
            return b"\x89PNG\r\n\x1a\nfake"

        # Day 1
        with (
            patch.object(rss_service, "fetch_today_items", return_value=list(shared_rss)),
            patch.object(news_pipeline, "chat_json", side_effect=_make_fake_chat("Day1")),
            patch.object(news_pipeline, "render_story_image", side_effect=fake_render_image),
            patch.object(news_pipeline, "_today_str", return_value=day1),
        ):
            await news_pipeline.run_daily_news_job(target_date=day1)

        feed1 = await news_pipeline.load_active_feed(news_pipeline.SHARED_GRADE)
        day1_titles = {a["title"] for a in feed1["articles"]}
        self.assertGreater(len(await self.fake_redis.zrange("news:history:shared:titles", 0, -1)), 0)

        # Day 2：故意把 Day 1 RSS 混入，且 LLM 第 1 轮返回一条旧标题，验证全部被拦截
        with (
            patch.object(rss_service, "fetch_today_items", return_value=list(day2_rss)),
            patch.object(
                news_pipeline,
                "chat_json",
                side_effect=_make_fake_chat("Day2", include_duplicate_attempt=True),
            ),
            patch.object(news_pipeline, "render_story_image", side_effect=fake_render_image),
            patch.object(news_pipeline, "_today_str", return_value=day2),
        ):
            summary2 = await news_pipeline.run_daily_news_job(target_date=day2)

        self.assertEqual(summary2["status"], "done")
        feed2 = await news_pipeline.load_active_feed(news_pipeline.SHARED_GRADE)
        day2_titles = {a["title"] for a in feed2["articles"]}
        self.assertEqual(len(day2_titles), 32)
        self.assertTrue(day1_titles.isdisjoint(day2_titles), "第 2 天与第 1 天出现重复新闻")
        self.assertNotIn("[科技] 重复旧闻：高速悬浮列车测试", day2_titles)

    async def test_sse_stream_hello_and_live_news_updated(self) -> None:
        await self.fake_redis.set(
            news_pipeline.LATEST_FEED_KEY.format(grade=news_pipeline.SHARED_GRADE),
            json.dumps({
                "date": "2026-12-06",
                "version": "2026-12-06T04:00:05+08:00",
                "categories": list(NEWS_CATEGORIES),
            }, ensure_ascii=False),
        )

        class _DummyRequest:
            def __init__(self) -> None:
                self.headers = {}
                self.state = type("State", (), {"request_id": "test-sse"})()
                self.disconnected = False

            async def is_disconnected(self) -> bool:
                return self.disconnected

        with patch.object(news_router.aioredis, "from_url", return_value=self.fake_redis):
            req_g1 = _DummyRequest()
            req_g3 = _DummyRequest()
            resp_g1 = await news_router.news_stream(req_g1, grade="一年级")
            resp_g3 = await news_router.news_stream(req_g3, grade="三年级")
            gen_g1 = resp_g1.body_iterator
            gen_g3 = resp_g3.body_iterator

            hello_g1 = await gen_g1.__anext__()
            hello_g3 = await gen_g3.__anext__()
            self.assertIn("event: hello", hello_g1)
            self.assertIn("2026-12-06T04:00:05+08:00", hello_g1)
            self.assertIn("2026-12-06T04:00:05+08:00", hello_g3)

            async def publish_later():
                await asyncio.sleep(0.06)
                await self.fake_redis.publish(
                    news_pipeline.NEWS_UPDATED_CHANNEL,
                    json.dumps({
                        "event": "news_updated",
                        "grade": "all",
                        "date": "2026-12-07",
                        "version": "2026-12-07T04:00:12+08:00",
                    }, ensure_ascii=False),
                )

            pub_task = asyncio.create_task(publish_later())
            update_g1, update_g3 = await asyncio.wait_for(
                asyncio.gather(gen_g1.__anext__(), gen_g3.__anext__()),
                timeout=2.0,
            )
            await pub_task
            self.assertIn("event: news_updated", update_g1)
            self.assertIn("2026-12-07T04:00:12+08:00", update_g1)
            self.assertIn("event: news_updated", update_g3)
            self.assertIn("2026-12-07T04:00:12+08:00", update_g3)

            req_g1.disconnected = True
            req_g3.disconnected = True
            await gen_g1.aclose()
            await gen_g3.aclose()

    def test_cleanup_old_news_images(self) -> None:
        news_root = Path(self.tmp_dir.name) / "news"
        old_dir = news_root / "2026-11-10"
        recent_dir = news_root / "2026-12-04"
        old_dir.mkdir(parents=True, exist_ok=True)
        recent_dir.mkdir(parents=True, exist_ok=True)
        (old_dir / "a.png").write_bytes(b"old")
        (recent_dir / "b.png").write_bytes(b"new")

        removed = news_pipeline.cleanup_old_news_images("2026-12-06", 14)
        self.assertEqual(removed, 1)
        self.assertFalse(old_dir.exists())
        self.assertTrue(recent_dir.exists())

    async def test_rss_cross_day_filter(self) -> None:
        sample_rss = [
            {
                "title": "我国新一代火箭成功发射",
                "source": "科普报",
                "summary": "火箭升空",
                "published": "2026-12-06",
                "link": "https://rss.example/rocket-1",
            },
            {
                "title": "我国新一代火箭成功发射了",
                "source": "航天报",
                "summary": "标题高度相似",
                "published": "2026-12-06",
                "link": "https://rss.example/rocket-2",
            },
            {
                "title": "海龟宝宝月夜奔向大海",
                "source": "自然报",
                "summary": "全新海洋新闻",
                "published": "2026-12-06",
                "link": "https://rss.example/turtle-1",
            },
        ]

        async def fake_fetch_source(client, url):
            return list(sample_rss)

        with (
            patch.object(rss_service, "_today_str", return_value="2026-12-06"),
            patch.object(rss_service, "fetch_source", side_effect=fake_fetch_source),
        ):
            filtered = await rss_service.fetch_today_items(
                ["https://rss.example/feed.xml"],
                exclude_links={"https://rss.example/rocket-1"},
                exclude_titles=["我国新一代火箭成功发射！"],
                similarity_threshold=0.65,
            )
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["link"], "https://rss.example/turtle-1")

    async def test_seed_default_news_if_empty_populates_and_does_not_overwrite(self) -> None:
        _ensure_static()
        seed_img_dir = Path(self.tmp_dir.name) / "news" / "2026-12-06"
        self.assertEqual(len(list(seed_img_dir.glob("*.webp"))), 32)

        seeded = await news_pipeline.seed_default_news_if_empty()
        self.assertTrue(seeded)

        active = await news_pipeline.load_active_feed("三年级")
        self.assertIsNotNone(active)
        self.assertEqual(len(active.get("articles") or []), 32)
        self.assertEqual(set((active.get("byCategory") or {}).keys()), set(NEWS_CATEGORIES))

        titles, _ = await news_pipeline.load_history(news_pipeline.SHARED_GRADE)
        self.assertEqual(len(titles), 32)

        # 若已存在更新期次，启动种子不得覆盖现有内容
        await self.fake_redis.set(
            news_pipeline.FEED_KEY.format(date="2026-12-07", grade=news_pipeline.SHARED_GRADE),
            json.dumps({"date": "2026-12-07", "version": "2026-12-07T04:00:05+08:00", "articles": [{"storyId": "new1", "title": "新的一天"}]}),
        )
        await self.fake_redis.set(
            news_pipeline.LATEST_FEED_KEY.format(grade=news_pipeline.SHARED_GRADE),
            json.dumps({"date": "2026-12-07", "version": "2026-12-07T04:00:05+08:00"}),
        )
        self.assertFalse(await news_pipeline.seed_default_news_if_empty())
        after = await news_pipeline.load_active_feed("一年级")
        self.assertEqual(after.get("date"), "2026-12-07")

    def test_seconds_until_next_publish(self) -> None:
        tz = timezone(timedelta(hours=8))
        before = datetime(2026, 12, 7, 3, 30, 0, tzinfo=tz)
        after = datetime(2026, 12, 7, 4, 5, 0, tzinfo=tz)
        self.assertAlmostEqual(news_pipeline.seconds_until_next_publish(before, 4), 1800.0, places=2)
        self.assertAlmostEqual(news_pipeline.seconds_until_next_publish(after, 4), 86100.0, places=2)

    async def test_news_version_includes_publish_hour_and_timezone(self) -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r_empty = await client.get("/api/v1/news/version", params={"grade": "三年级"})
            self.assertEqual(r_empty.status_code, 200)
            d_empty = r_empty.json()["data"]
            self.assertFalse(d_empty["ready"])
            self.assertEqual(d_empty["publishHour"], 4)
            self.assertEqual(d_empty["timezone"], "Asia/Shanghai")

            await news_pipeline.seed_default_news_if_empty()
            r_ready = await client.get("/api/v1/news/version", params={"grade": "三年级"})
            self.assertEqual(r_ready.status_code, 200)
            d_ready = r_ready.json()["data"]
            self.assertTrue(d_ready["ready"])
            self.assertEqual(d_ready["publishHour"], 4)
            self.assertEqual(d_ready["timezone"], "Asia/Shanghai")


if __name__ == "__main__":
    unittest.main()
