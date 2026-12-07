# -*- coding: utf-8 -*-
"""Wonder ABC 路由：分年级情景口语 + ASR 容错两层判定 + 旧契约 words/audio。"""
import difflib
import json
import re
import string
import uuid
from typing import List, Optional

from fastapi import APIRouter, Request

from ..deps import (ApiError, client_id, grade_of, ok, rds)
from ..schemas import AbcProgressBody, AbcReplyBody, AbcStartBody
from ..services import poetry_bank, sessions
from ..services.llm import chat_json

router = APIRouter(prefix="/api/v1", tags=["abc"])

GRADE_KEY = {"一年级": "grade1", "二年级": "grade2", "三年级": "grade3"}

JUDGE_SYSTEM = (
    "你是小学 1~3 年级英语口语助教。学生朗读/回答后，语音识别(ASR)可能把说对的词"
    "转写成同音/近音字或奇怪拼写（如 beautiful → baeaful），只要发音接近就算说对，"
    "不要纠正转写误差；只有漏读、错词、明显语法错误才纠正。\n"
    "判断学生的话是否达成了期望表达，只输出 JSON："
    "{\"verdict\":\"correct|wrong|uncertain\",\"feedbackZh\":\"中文反馈\"}。\n"
    "verdict=correct：温和鼓励（一年级多鼓励）；wrong：用中文温和指出错在哪、"
    "示范正确说法；uncertain：提示「没听清，再大声说一遍试试？」"
)


def _normalize(text: str) -> str:
    text = text.lower().strip()
    text = text.translate(str.maketrans("", "", string.punctuation))
    return re.sub(r"\s+", " ", text)


def _precheck(text: str, expect: List[str], variants: List[str],
              threshold: float = 0.7) -> bool:
    """代码层预检：相似度 ≥0.7 或包含期望短语 → 判定发音正确（转写误差放行）。"""
    norm = _normalize(text)
    if not norm:
        return False
    targets = [t for t in [*expect, *variants] if t]
    for t in targets:
        nt = _normalize(t)
        if not nt:
            continue
        if nt in norm or norm in nt:
            return True
        if difflib.SequenceMatcher(None, norm, nt).ratio() >= threshold:
            return True
        # 英文逐词比对：识别词与期望词重合度高也算过
        if nt.split() and set(norm.split()) & set(nt.split()):
            overlap = len(set(norm.split()) & set(nt.split())) / len(nt.split())
            if overlap >= 0.7:
                return True
    return False


async def _judge(text: str, expect: List[str], variants: List[str],
                 ai_en: str, grade: str) -> dict:
    target = "；期望表达参考（含可接受变体）：" + "、".join(
        [*expect, *variants])
    data = await chat_json(
        [{"role": "system", "content": JUDGE_SYSTEM},
         {"role": "user",
          "content": f"年级：{grade}\nAI 说的英文：{ai_en}{target}\n"
                     f"学生说的（ASR 转写）：{text}"}],
        deep_think=True)
    verdict = data.get("verdict")
    if verdict not in ("correct", "wrong", "uncertain"):
        verdict = "uncertain"
    return {"verdict": verdict,
            "feedbackZh": str(data.get("feedbackZh") or "没听清，再大声说一遍试试？")}


def _scene(scene_id: str) -> Optional[dict]:
    for key in ("grade1", "grade2", "grade3"):
        for scene in poetry_bank.abc_scenes().get(key) or []:
            if scene.get("sceneId") == scene_id:
                return scene
    return None


# ---------------- 新契约 ----------------
@router.get("/abc/scenes")
async def abc_scenes(request: Request, grade: Optional[str] = None):
    grade = grade_of(request, grade)
    scenes = poetry_bank.abc_scenes().get(GRADE_KEY.get(grade, "grade3")) or []
    out = [{"sceneId": s["sceneId"], "name": s["name"], "bg": s.get("bg"),
            "image": s.get("image"),
            "chars": s.get("chars") or [], "zhDesc": s["zhDesc"],
            "totalSteps": len(s.get("steps") or s.get("turns") or [])}
           for s in scenes]
    return ok(request, {"grade": grade, "scenes": out})


@router.post("/abc/dialogue/start")
async def abc_start(request: Request, body: AbcStartBody):
    grade = grade_of(request, body.grade)
    scene = _scene(body.sceneId)
    if not scene:
        raise ApiError(40401, "场景不存在")
    mode = "steps" if scene.get("steps") else "turns"
    units = scene.get("steps") or scene.get("turns") or []
    if not units:
        raise ApiError(40001, "该场景还没有对话脚本")
    session_id = "abc-" + uuid.uuid4().hex[:12]
    await sessions.set_meta(session_id, {
        "sceneId": scene["sceneId"], "grade": grade, "mode": mode, "index": 0,
        "total": len(units)})
    first = units[0]
    return ok(request, {
        "sessionId": session_id,
        "step": 0,
        "total": len(units),
        "en": first.get("aiEn") or first.get("expect", [""])[0],
        "aiZh": first.get("aiZh") or "",
        "tip": first.get("tip") or "",
        "zhDesc": scene["zhDesc"],
        "sceneName": scene["name"],
    })


@router.post("/abc/dialogue/reply")
async def abc_reply(request: Request, body: AbcReplyBody):
    text = (body.text or "").strip()
    if not text:
        raise ApiError(40001, "没有听到你说的话，再试一次吧")
    meta = await sessions.get_meta(body.sessionId)
    if not meta:
        raise ApiError(40401, "会话不存在或已过期")
    scene = _scene(meta["sceneId"])
    if not scene:
        raise ApiError(40401, "场景不存在")
    units = scene.get("steps") or scene.get("turns") or []
    index = int(meta.get("index") or 0)
    if index >= len(units):
        raise ApiError(40001, "本场景已完成")
    current = units[index]
    expect = current.get("expect") or []
    if isinstance(expect, str):
        expect = [expect]
    variants = current.get("variants") or []

    client = client_id(request)
    grade = meta.get("grade", "三年级")

    # 第一层：代码预检（快、免费）
    if _precheck(text, expect, variants):
        verdict = {"verdict": "correct", "feedbackZh": "听起来很棒！"}
    else:
        # 第二层：LLM 精判（深思考）
        verdict = await _judge(text, expect, variants,
                               current.get("aiEn", ""), grade)

    stars_awarded = 0
    if verdict["verdict"] == "correct":
        stars_awarded = 10
        await rds().incrby(f"abc:{client}:stars", 10)
        await rds().expire(f"abc:{client}:stars", 30 * 86400)
        index += 1
        finished = index >= len(units)
        await sessions.set_meta(body.sessionId, {**meta, "index": index})
        data = {"verdict": "correct", "feedbackZh": verdict["feedbackZh"],
                "stars": stars_awarded, "finished": finished,
                "step": index, "total": len(units)}
        if not finished:
            nxt = units[index]
            data["nextEn"] = nxt.get("aiEn") or ""
            data["nextZh"] = nxt.get("aiZh") or ""
            data["tip"] = nxt.get("tip") or ""
            # 三年级对话：AI 在学生答对后接 followUp 再抛下一问
            follow = nxt.get("followUp")
            if follow and meta.get("mode") == "turns":
                data["nextEn"] = f"{follow} {nxt.get('aiEn') or ''}".strip()
        return ok(request, data)

    # wrong / uncertain：留在当前轮次，可重说
    return ok(request, {
        "verdict": verdict["verdict"],
        "feedbackZh": verdict["feedbackZh"],
        "stars": 0,
        "finished": False,
        "step": index,
        "total": len(units),
    })


@router.post("/abc/progress")
async def abc_progress(request: Request, body: AbcProgressBody):
    client = client_id(request)
    delta = max(0, min(50, body.stars or 10))
    stars = await rds().incrby(f"abc:{client}:stars", delta)
    await rds().expire(f"abc:{client}:stars", 30 * 86400)
    return ok(request, {"stars": int(stars), "pointsAwarded": delta})


# ---------------- 旧契约（API_DOC）兼容 ----------------
@router.get("/abc/words")
async def abc_words(request: Request, grade: Optional[str] = None,
                    unit: Optional[str] = None):
    grade = grade_of(request, grade)
    scenes = poetry_bank.abc_scenes().get(GRADE_KEY.get(grade, "grade3")) or []
    words = []
    for scene in scenes:
        emoji = (scene.get("chars") or ["🌟"])[0]
        for unit_item in scene.get("steps") or []:
            words.append({
                "wordId": f"word-{unit_item.get('expect', '').strip().split()[0] if unit_item.get('expect') else uuid.uuid4().hex[:6]}",
                "word": unit_item.get("aiEn") or "",
                "phonetic": "",
                "emoji": emoji,
                "tip": unit_item.get("tip") or unit_item.get("aiZh") or "",
            })
    # 去重
    seen = set()
    out = []
    for w in words:
        if w["word"] and w["word"] not in seen:
            seen.add(w["word"])
            out.append(w)
    return ok(request, {"tts": {"lang": "en-US", "rate": 0.8}, "words": out})


@router.get("/abc/words/{word_id}/audio")
async def abc_word_audio(request: Request, word_id: str,
                         accent: str = "en-US"):
    if accent not in ("en-US", "en-GB"):
        raise ApiError(40001, "accent 仅支持 en-US / en-GB")
    word = word_id.replace("word-", "")
    return ok(request, {"wordId": word_id, "audioUrl": None,
                        "phonetic": "", "fallback": "speechSynthesis",
                        "word": word})
