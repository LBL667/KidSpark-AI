# -*- coding: utf-8 -*-
"""诗意园路由：声图并茂 plan/narration、诗词创作、诗词闯关 + 旧契约 current/tts。"""
import json
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Request

from ..deps import (ApiError, client_id, grade_of, header_grade, ok, rds)
from ..schemas import PoetryCreateBody, PoetryQuizSubmitBody
from ..services import poetry_bank
from ..services.llm import chat, chat_json

router = APIRouter(prefix="/api/v1", tags=["poetry"])
logger = logging.getLogger("kidspark.poetry")

# 各年级闯关题量
QUIZ_COUNT = {"一年级": 10, "二年级": 20, "三年级": 30}
_QUIZ_DIFF = {
    "一年级": "题目简单，围绕诗句字面意思、看图选词即可。",
    "二年级": "难度适中、略高于一年级：可考诗句理解、关键词含义、作者与朝代、简单常识。",
    "三年级": "有一定难度：可考诗句深层含义、写作手法/修辞、意象理解、易混字词辨析、诗句先后顺序等，"
            "但需适合小学三年级学生。",
}
QUIZ_GEN_SYSTEM = (
    "你是小学古诗词出题官。根据给定的古诗出三选一的选择题（题干与选项都用中文），"
    "每题 3 个选项、只有一个正确答案；题目不要重复，不要涉及这首诗以外的内容。"
    "只输出 JSON：{\"questions\":[{\"q\":\"题干\",\"opts\":[\"A选项\",\"B选项\",\"C选项\"],"
    "\"answer\":0,\"explain\":\"≤20字解析\"}]}，answer 为正确选项下标(0/1/2)。"
)


def _quiz_count(grade: str) -> int:
    return QUIZ_COUNT.get(grade, 10)


async def _gen_questions(poem: dict, grade: str, need: int) -> list:
    """用 LLM 生成 need 道额外选择题（每批≤10，防截断）。"""
    out = []
    poem_text = ("《%s》 %s·%s\n" % (poem.get("title", ""), poem.get("dynasty", ""), poem.get("author", ""))
                 + "\n".join(poem.get("lines") or []))
    diff = _QUIZ_DIFF.get(grade, _QUIZ_DIFF["三年级"])
    while len(out) < need:
        batch = min(10, need - len(out))
        try:
            data = await chat_json([
                {"role": "system", "content": QUIZ_GEN_SYSTEM + "\n年级：%s。%s" % (grade, diff)},
                {"role": "user", "content": "%s\n请再出 %d 道不重复的选择题。" % (poem_text, batch)},
            ])
        except Exception as exc:  # noqa: BLE001
            logger.warning("闯关出题失败: %s", exc)
            break
        got = (data or {}).get("questions") or []
        valid = []
        for it in got:
            if not isinstance(it, dict):
                continue
            q = str(it.get("q") or "").strip()
            opts = [str(x).strip() for x in (it.get("opts") or []) if str(x).strip()]
            try:
                ans = int(it.get("answer"))
            except (TypeError, ValueError):
                continue
            if not q or len(opts) < 2 or not (0 <= ans < len(opts)):
                continue
            opts = opts[:3]
            if ans >= len(opts):
                continue
            valid.append({"q": q, "opts": opts, "answer": ans,
                          "explain": str(it.get("explain") or "").strip()})
        if not valid:
            break
        for v in valid:
            out.append(v)
            if len(out) >= need:
                break
    return out[:need]


async def _full_quiz(poem_id: str) -> list:
    """某诗按年级题量的完整题库：基础题取自 quiz_bank，不足部分用 LLM 生成（高年级更难）；Redis 缓存。"""
    poem = poetry_bank.poem_by_id(poem_id)
    if not poem:
        return []
    grade = poem.get("grade", "三年级")
    target = _quiz_count(grade)
    cache_key = "quizfull:%s:%d" % (poem_id, target)
    try:
        raw = await rds().get(cache_key)
        if raw:
            cached = json.loads(raw)
            if isinstance(cached, list) and len(cached) >= target:
                return cached[:target]
    except Exception:  # noqa: BLE001
        pass
    levels = poetry_bank.quiz_bank().get(poem_id) or []
    verses = {v.get("level"): v.get("verse", "") for v in poetry_bank.quiz_verses().get(poem_id, [])}
    full = [{"q": q["q"], "opts": list(q["opts"]), "answer": int(q["answer"]),
             "explain": q.get("explain", ""), "verse": verses.get(q["level"], "")} for q in levels]
    if len(full) < target:
        try:
            full.extend(await _gen_questions(poem, grade, target - len(full)))
        except Exception as exc:  # noqa: BLE001
            logger.warning("闯关补充出题失败: %s", exc)
    for i, q in enumerate(full):
        q["level"] = i + 1
    full = full[:target]
    try:
        await rds().set(cache_key, json.dumps(full, ensure_ascii=False), ex=7 * 86400)
    except Exception:  # noqa: BLE001
        pass
    return full

GENRES = {
    "童谣": "四句，叠词多、口语化，朗朗上口",
    "五言绝句": "4 句，每句 5 个字",
    "七言绝句": "4 句，每句 7 个字",
    "五言律诗": "8 句，每句 5 个字",
    "七言律诗": "8 句，每句 7 个字",
    "词·如梦令": "按《如梦令》句式：6/6/5/6/2/2/6 字",
}


def _poem_public(p: dict) -> dict:
    return {
        "poemId": p["poemId"],
        "title": p["title"],
        "displayTitle": p.get("displayTitle") or p["title"],
        "author": p["author"],
        "dynasty": p["dynasty"],
        "grade": p["grade"],
        "lines": p["lines"],
    }


# ---------------- 声图并茂 ----------------
@router.get("/poetry/plan")
async def poetry_plan(request: Request, grade: Optional[str] = None):
    grade = grade_of(request, grade)
    plan = []
    for p in poetry_bank.poems_of_grade(grade):
        narr = poetry_bank.narrations().get(p["poemId"], {})
        plan.append({
            **_poem_public(p),
            "sceneImages": poetry_bank.scene_images(p["poemId"]),
            "narrationLines": narr.get("scenes") or [],
            "script": narr.get("script") or "",
            "quizCount": _quiz_count(p["grade"]),
        })
    return ok(request, {"grade": grade, "poems": plan})


@router.get("/poetry/{poem_id}/narration")
async def poetry_narration(request: Request, poem_id: str):
    poem = poetry_bank.poem_by_id(poem_id)
    narr = poetry_bank.narrations().get(poem_id)
    if not poem or not narr:
        raise ApiError(40401, "古诗不存在")
    return ok(request, {
        **_poem_public(poem),
        "scenes": narr.get("scenes") or [],
        "script": narr.get("script") or "",
        "sceneImages": poetry_bank.scene_images(poem_id),
        "audioUrl": None,  # 前端用 speechSynthesis 朗读
    })


# ---------------- 诗词创作 ----------------
CREATE_INTENT_SYSTEM = (
    "你是儿童诗词创作助教的审核员。判断用户输入的语音转写文本是否可以作为"
    "诗歌创作素材（日常见闻、景物、心情、小事件都可以）。"
    "问作业、纯聊天、无意义文本、空内容都算无关内容。"
    "只输出 JSON：{\"relevant\": true/false, \"reason\": \"≤20字原因\"}。"
)

CREATE_CLEAN_SYSTEM = (
    "你是儿童语言整理助手。把语音转写的口语素材整理成通顺的白话描述："
    "去掉语气词（嗯、啊、然后、就是说…）、修正明显转写错别字，保留孩子的原意。"
    "只输出 JSON：{\"text\":\"整理后的白话素材\"}，不要改写成诗句。"
)

CREATE_POEM_SYSTEM = (
    "你是给 1~3 年级小学生写诗的诗人。根据白话素材按要求体裁写诗。\n"
    "词汇只用小学低年级常用字词；内容积极、有画面感、贴近孩子生活。\n"
    "只输出 JSON：{\"title\":\"从素材提炼的短标题(≤8字)\","
    "\"lines\":[\"第一行\",\"第二行\",…]}，lines 只含干净的诗行，"
    "不要标点以外的解释、不要序号、不要书名号。"
)


async def _poetry_create(request: Request, body: PoetryCreateBody):
    grade = grade_of(request, body.grade)
    text = (body.text or body.idea or "").strip()
    if not text:
        raise ApiError(40001, "请说或输入一句话灵感，再来写诗吧")
    if len(text) > 80:
        raise ApiError(40001, "灵感太长啦，请控制在 80 字以内")

    # 1. 意图校验（深思考）
    intent = await chat_json(
        [{"role": "system", "content": CREATE_INTENT_SYSTEM},
         {"role": "user", "content": text}], deep_think=True)
    if intent.get("relevant") is False:
        raise ApiError(40001, "请说一些身边的见闻或美景，再来写诗吧")

    # 2. 清洗整理（轻量）
    cleaned = await chat_json(
        [{"role": "system", "content": CREATE_CLEAN_SYSTEM},
         {"role": "user", "content": text}])
    material = str(cleaned.get("text") or text)[:200]

    # 3. 按体裁生成（轻量提速）
    genre = body.genre if body.genre in GENRES else "童谣"
    data = await chat_json(
        [{"role": "system", "content": CREATE_POEM_SYSTEM +
          f"\n体裁要求：{genre}——{GENRES[genre]}。"},
         {"role": "user", "content": f"年级：{grade}\n素材：{material}"}])
    lines = [str(x).strip() for x in (data.get("lines") or []) if str(x).strip()]
    title = str(data.get("title") or "").strip() or "我的小诗"
    if not lines:
        raise ApiError(50001, "诗句生成失败，请再试一次")

    # 可选落库「我的诗集」
    if body.saveToCollection:
        client = client_id(request)
        await rds().rpush(f"user:{client}:poems", json.dumps(
            {"poemId": f"user-{uuid.uuid4().hex[:8]}", "title": title,
             "content": "\n".join(lines), "createdAt": _now()},
            ensure_ascii=False))
        await rds().ltrim(f"user:{client}:poems", -50, -1)
        await rds().expire(f"user:{client}:poems", 30 * 86400)

    return {"title": title, "lines": lines, "genre": genre,
            "material": material}


def _now() -> str:
    from datetime import datetime
    return datetime.now().isoformat(timespec="seconds")


@router.post("/poetry/create")
async def poetry_create(request: Request, body: PoetryCreateBody):
    data = await _poetry_create(request, body)
    return ok(request, data, message="小诗写好啦！")


# ---------------- 诗词闯关 ----------------
@router.get("/poetry/{poem_id}/quiz")
async def poetry_quiz(request: Request, poem_id: str):
    poem = poetry_bank.poem_by_id(poem_id)
    if not poem:
        raise ApiError(40401, "古诗不存在")
    full = await _full_quiz(poem_id)
    if not full:
        raise ApiError(40401, "该诗的题库不存在")
    out = [{"level": q["level"],
            "quizId": "quiz-%s-%02d" % (poem_id, q["level"]),
            "question": q["q"],
            "verse": q.get("verse", ""),
            "options": [{"id": "ABC"[i], "label": "%s. %s" % ("ABC"[i], opt)}
                        for i, opt in enumerate(q["opts"])]}
           for q in full]
    return ok(request, {"poemId": poem_id,
                        "title": poem.get("title", poem_id),
                        "levels": out, "quizSessionId": poem_id})


@router.post("/poetry/quiz/submit")
async def poetry_quiz_submit(request: Request, body: PoetryQuizSubmitBody):
    # 兼容两种入参：{poemId, level, choice} 与 {quizId, optionId}
    poem_id = body.poemId
    level = body.level
    choice = (body.choice or body.optionId or "").strip().upper()
    if (not poem_id or not level) and body.quizId:
        parts = body.quizId.split("-")
        if len(parts) >= 3:
            level = int(parts[-1])
            poem_id = "-".join(parts[1:-1])
    if not poem_id or not level or choice not in ("A", "B", "C"):
        raise ApiError(40001, "答题参数非法")

    full = await _full_quiz(poem_id)
    hit = next((q for q in (full or []) if q["level"] == level), None)
    if not hit:
        raise ApiError(40401, "题目不存在或已过期，请重新进入闯关")

    answer_idx = int(hit["answer"])
    is_correct = ("ABC".index(choice) == answer_idx)
    if is_correct:
        # 幂等：重复答对不重复给分
        client = client_id(request)
        key = f"quiz:{client}:{poem_id}"
        first = not await rds().hget(key, str(level))
        await rds().hset(key, str(level), "1")
        await rds().expire(key, 7 * 86400)
        points = 5 if first else 0
    else:
        points = 0
    return ok(request, {
        "isCorrect": is_correct,
        "correctOption": "ABC"[answer_idx],
        "answer": hit["opts"][answer_idx],
        "feedback": hit["explain"],
        "pointsAwarded": points,
    })


# ---------------- 旧契约（API_DOC）兼容 ----------------
@router.get("/poetry/current")
async def poetry_current(request: Request, grade: Optional[str] = None,
                         poemId: Optional[str] = None):
    grade = grade_of(request, grade)
    if poemId:
        poem = poetry_bank.poem_by_id(poemId)
        if not poem:
            raise ApiError(40401, "古诗不存在")
    else:
        pool = poetry_bank.poems_of_grade(grade)
        poem = pool[0] if pool else poetry_bank.poems()[0]
    levels = poetry_bank.quiz_bank().get(poem["poemId"]) or []
    first = levels[0] if levels else None
    narr = poetry_bank.narrations().get(poem["poemId"], {})
    scenes = narr.get("scenes") or []
    return ok(request, {
        **_poem_public(poem),
        "shortSummary": scenes[0] if scenes else narr.get("script", "")[:60],
        "explanation": {
            "eyebrow": "一起读懂古诗",
            "heading": f"{poem['title']} · {poem['author']}",
            "text": narr.get("script") or "",
            "questionPrompt": "小朋友，你最喜欢诗里的哪一句呀？",
        },
        "sceneImages": poetry_bank.scene_images(poem["poemId"]),
        "quiz": {
            "quizId": f"quiz-{poem['poemId']}-01",
            "eyebrow": "出题官 · 第一关",
            "question": (first or {}).get("q", ""),
            "options": [{"id": "ABC"[i], "label": f"{'ABC'[i]}. {opt}"}
                        for i, opt in enumerate((first or {}).get("opts", []))],
        },
    })


@router.post("/poetry/tts")
async def poetry_tts(request: Request, body: dict):
    poem_id = str(body.get("poemId") or "").strip()
    mode = body.get("mode") or "poem_and_explain"
    if mode not in ("poem_only", "explain_only", "poem_and_explain"):
        raise ApiError(40001, "mode 参数非法")
    poem = poetry_bank.poem_by_id(poem_id)
    narr = poetry_bank.narrations().get(poem_id, {})
    if not poem:
        raise ApiError(40401, "古诗不存在")
    parts = []
    if mode in ("poem_only", "poem_and_explain"):
        parts.append(f"{poem['title']}，{poem['author']}。" + "".join(poem["lines"]))
    if mode in ("explain_only", "poem_and_explain"):
        parts.append(narr.get("script") or "")
    return ok(request, {"audioUrl": None,
                        "fallbackText": "".join(parts),
                        "fallback": "speechSynthesis"})


@router.get("/poetry/quiz/{poem_id}/progress")
async def poetry_quiz_progress(request: Request, poem_id: str):
    client = client_id(request)
    done = await rds().hgetall(f"quiz:{client}:{poem_id}")
    _poem = poetry_bank.poem_by_id(poem_id)
    _total = _quiz_count((_poem or {}).get("grade", "三年级"))
    return ok(request, {"poemId": poem_id,
                        "clearedLevels": sorted(int(k) for k in done),
                        "total": _total})
