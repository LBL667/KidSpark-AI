# -*- coding: utf-8 -*-
"""Wonder ABC 路由：AI 多轮情景对话 + AI 生成提示 + 旧契约 words/audio。

对话设计（BACKEND_DEV_DOC.md 七的演进版）：
- dialogue/start 用场景脚本给 AI 第一句（快速、离线友好），并写入会话记忆；
- dialogue/reply 每轮都由 LLM 生成：中文反馈 feedbackZh + AI 下一句英文 nextEn；
  会话历史存 Redis（有记忆），至少支持 10 轮，第 10 轮自动收尾；
- dialogue/hint 的提示文字由 LLM 实时生成，不是固定文案。
"""
import json
import uuid
from typing import List, Optional

from fastapi import APIRouter, Request

from ..deps import (ApiError, client_id, grade_of, ok, rds)
from ..schemas import AbcHintBody, AbcProgressBody, AbcReplyBody, AbcStartBody
from ..services import poetry_bank, sessions
from ..services.llm import chat_json

router = APIRouter(prefix="/api/v1", tags=["abc"])

GRADE_KEY = {"一年级": "grade1", "二年级": "grade2", "三年级": "grade3"}

DIALOGUE_TURNS = 10  # 每个场景至少支持的对话轮数，第 10 轮自动收尾


def _dialogue_system(scene_name: str, zh_desc: str, grade: str,
                     total_rounds: int) -> str:
    if grade == "一年级":
        style = (
            "本轮练习采用「单词跟读」方式：你的每一句 nextEn 都要引导孩子跟读一个与本场景相关的简单单词，"
            "用 Look and listen. Say: XX. 的句式带读；孩子读对后，再自然地教一个本场景的新单词帮他扩展词汇，"
            "一次只教一个词。\n"
        )
    elif grade == "二年级":
        style = (
            "本轮练习采用「单词+短句跟读」方式：nextEn 引导孩子跟读本场景相关的简单单词或两三个词的短句，"
            "孩子读对后，再扩展一个新的单词或短句，帮他一点点积累词汇。\n"
        )
    else:
        style = (
            "本轮练习是自由情景对话：要有乐趣，可以加入夸张的语气、小游戏（猜一猜、比一比、数一数）"
            "或有趣的小知识，像孩子的好朋友一样聊下去，问题要具体、好玩、容易接话。\n"
        )
    return (
        "你是小学 1~3 年级学生的英语情景口语陪练老师，正在和孩子一对一练习英语。\n"
        f"当前场景：{scene_name}。场景描述（即场景图片的实际内容，"
        f"对话和引导都要围绕场景描述里出现的具体事物展开）：{zh_desc}\n"
        f"孩子年级：{grade}。\n"
        + style +
        "规则：\n"
        "1. 每一轮都必须回应孩子：即使孩子说 I don't know / 不知道 / 无关内容，"
        "也要温柔鼓励、降低难度，再给出引导，绝不能沉默。\n"
        "2. nextEn 是你下一句要说的话：简单英语，一到两句、总共不超过 20 个单词，符合该年级水平。\n"
        "3. nextEn 尽量带一个适合该年级的小问题或跟读指令结尾，引导孩子继续开口，不要只做陈述。\n"
        "4. 禁止无中生有的指代：不要用 this / that / these / those 指代场景描述里没有明确提到的"
        "具体物件，也不要假设孩子手里正拿着什么东西；提问要通用，让孩子能结合自己的生活回答"
        "（如 What books do you like? / How many books do you read every week?）。\n"
        "5. 如果孩子说的内容与本场景无关，先在 feedbackZh 里简短友好地回应他，"
        "再用 nextEn 把话题拉回本场景相关的内容（不要生硬否定，要顺势引导）。\n"
        "6. nextZh 是 nextEn 的中文意思，帮孩子听懂。\n"
        "7. feedbackZh 是对孩子刚才发言的中文反馈：说对了就具体表扬；说错了温和指出"
        "并示范正确说法；不确定就鼓励再试一次。\n"
        "8. verdict 判断孩子刚才的发言：correct（意思或发音基本达成）、"
        "wrong（明显说错）、uncertain（没听清或无法判断）。\n"
        "9. 语音识别(ASR)可能把说对的词转写成同音/近音字（如 beautiful → baeaful），"
        "只要发音接近就判 correct，不要纠正转写误差。\n"
        f"10. 本次练习共 {total_rounds} 轮；continue 只有在需要收尾时才是 false，"
        "其余一律 true；收尾时 nextEn 用一句英文夸奖并道别。\n"
        '只输出 JSON：{"verdict":"correct|wrong|uncertain","feedbackZh":"中文反馈",'
        '"nextEn":"AI下一句英文","nextZh":"中文意思","continue":true}'
    )


def _hint_system(scene_name: str, zh_desc: str, grade: str) -> str:
    return (
        "你是小学 1~3 年级学生的英语口语陪练助手。孩子在情景对话练习中卡住了，"
        "点了「提示」按钮求助。\n"
        f"当前场景：{scene_name}。场景描述：{zh_desc}\n"
        f"孩子年级：{grade}。\n"
        "要求：用中文写一段温柔鼓励的提示（15~40 字），告诉孩子现在可以试着说什么，"
        "可以给出一两个简单的英文单词或短句模板，但不要直接替孩子说出完整回答。\n"
        '只输出 JSON：{"hintZh":"提示文字"}'
    )


def _scene(scene_id: str) -> Optional[dict]:
    for key in ("grade1", "grade2", "grade3"):
        for scene in poetry_bank.abc_scenes().get(key) or []:
            if scene.get("sceneId") == scene_id:
                return scene
    return None


def _first_line_en(scene: dict) -> str:
    """场景脚本的 AI 第一句（开局兜底）。"""
    units = scene.get("steps") or scene.get("turns") or []
    if not units:
        return ""
    first = units[0]
    return str(first.get("aiEn") or first.get("expect", [""])[0] or "")


async def _last_assistant_en(session_id: str) -> str:
    """从会话记忆里取 AI 最近一句英文（供提示上下文）。"""
    history = await sessions.get_history(session_id)
    for item in reversed(history):
        content = item.get("content")
        if item.get("role") == "assistant" and isinstance(content, str) and content:
            return content
    return ""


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
        "total": len(units), "rounds": 0, "totalRounds": DIALOGUE_TURNS})
    first = units[0]
    first_en = first.get("aiEn") or first.get("expect", [""])[0] or ""
    first_zh = first.get("aiZh") or ""
    # 一年级单词跟读：开场白包装成完整引导句，避免 AI 一上来就蹦一个孤零零的单词
    if mode == "steps":
        opener_en = f"Welcome! Look and listen. Say: {first_en}"
        opener_zh = (f"欢迎来到「{scene['name']}」！认真听，跟我读：{first_zh}"
                     if first_zh else f"跟我读：{first_en}")
    else:
        opener_en, opener_zh = first_en, first_zh
    # AI 第一句写入会话记忆，后续轮次 LLM 能看到完整上下文
    await sessions.append_message(
        session_id, "assistant",
        f"{opener_en}（中文：{opener_zh}）")
    return ok(request, {
        "sessionId": session_id,
        "step": 0,
        "total": len(units),
        "round": 0,
        "totalRounds": DIALOGUE_TURNS,
        "en": opener_en,
        "aiZh": opener_zh,
        "tip": first.get("tip") or "",
        "zhDesc": scene["zhDesc"],
        "sceneName": scene["name"],
    })


@router.post("/abc/dialogue/reply")
async def abc_reply(request: Request, body: AbcReplyBody):
    """AI 多轮对话：每轮由 LLM 生成中文反馈 + AI 下一句英文；会话记忆存 Redis。"""
    text = (body.text or "").strip()
    if not text:
        raise ApiError(40001, "没有听到你说的话，再试一次吧")
    meta = await sessions.get_meta(body.sessionId)
    if not meta:
        raise ApiError(40401, "会话不存在或已过期")
    scene = _scene(meta["sceneId"])
    if not scene:
        raise ApiError(40401, "场景不存在")

    grade = meta.get("grade", "三年级")
    total_rounds = max(1, min(20, int(meta.get("totalRounds") or DIALOGUE_TURNS)))
    rounds = int(meta.get("rounds") or 0)  # 已完成的学生发言轮数

    if rounds >= total_rounds:
        return ok(request, {
            "verdict": "correct", "feedbackZh": "这一轮练完啦，你真棒！",
            "stars": 0, "finished": True, "step": rounds,
            "total": total_rounds, "round": rounds,
            "totalRounds": total_rounds,
            "nextEn": "", "nextZh": "", "tip": "",
        })

    is_last = rounds + 1 >= total_rounds

    # 组装 LLM 上下文：system（场景+规则）+ 会话记忆（最近若干条）+ 本轮发言
    history = await sessions.get_history(body.sessionId)
    msgs: List[dict] = [{
        "role": "system",
        "content": _dialogue_system(scene["name"], scene["zhDesc"], grade,
                                    total_rounds),
    }]
    for item in history[-12:]:
        content = item.get("content")
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False)
        msgs.append({"role": item.get("role") or "user", "content": content})
    user_content = f"（学生第 {rounds + 1}/{total_rounds} 轮发言，ASR 转写）：{text}"
    if is_last:
        user_content += ("\n这是最后一轮：请先在 feedbackZh 里收尾夸奖，"
                         "nextEn 给一句英文道别，continue=false。")
    msgs.append({"role": "user", "content": user_content})

    data = await chat_json(msgs, deep_think=True)

    verdict = data.get("verdict")
    if verdict not in ("correct", "wrong", "uncertain"):
        verdict = "uncertain"
    feedback_zh = str(data.get("feedbackZh") or "").strip() or "说得不错，继续加油！"
    next_en = str(data.get("nextEn") or "").strip()
    next_zh = str(data.get("nextZh") or "").strip()
    if not next_en:  # AI 漏给下一句时兜底，保证对话不断流
        next_en = "Nice try! Let's talk more, okay?"
        next_zh = "说得棒！我们继续聊，好吗？"

    finished = is_last or data.get("continue") is False
    rounds += 1
    await sessions.append_message(body.sessionId, "user", text)
    await sessions.append_message(
        body.sessionId, "assistant", f"{next_en}（中文：{next_zh}）")
    await sessions.set_meta(body.sessionId, {**meta, "rounds": rounds})

    stars_awarded = 0
    if verdict == "correct":
        stars_awarded = 10
        client = client_id(request)
        await rds().incrby(f"abc:{client}:stars", 10)
        await rds().expire(f"abc:{client}:stars", 30 * 86400)

    return ok(request, {
        "verdict": verdict,
        "feedbackZh": feedback_zh,
        "stars": stars_awarded,
        "finished": finished,
        "step": rounds,            # 兼容旧契约：当前完成轮数
        "total": total_rounds,     # 兼容旧契约
        "round": rounds,
        "totalRounds": total_rounds,
        "nextEn": next_en,         # 收尾时为 AI 的道别夸奖句
        "nextZh": next_zh,
        "tip": "",
    })


@router.post("/abc/dialogue/hint")
async def abc_hint(request: Request, body: AbcHintBody):
    """提示文字由 AI 实时生成（不再使用固定文案）。"""
    meta = await sessions.get_meta(body.sessionId) if body.sessionId else None
    scene_id = (meta or {}).get("sceneId") or (body.sceneId or "")
    if not scene_id:
        raise ApiError(40001, "缺少场景信息，请先选择场景")
    scene = _scene(scene_id)
    if not scene:
        raise ApiError(40401, "场景不存在")
    grade = (meta or {}).get("grade") or grade_of(request, body.grade)

    current_en = ""
    if body.sessionId and meta:
        current_en = await _last_assistant_en(body.sessionId)
    if not current_en:
        current_en = _first_line_en(scene)

    data = await chat_json(
        [{"role": "system",
          "content": _hint_system(scene["name"], scene["zhDesc"], grade)},
         {"role": "user",
          "content": f"AI 刚说的英文：{current_en or '（对话还没开始）'}"}],
        deep_think=False)
    hint = str(data.get("hintZh") or "").strip()
    if not hint:
        hint = "先听 AI 的句子，再大声跟读一遍吧！"
    return ok(request, {"hintZh": hint, "sceneId": scene_id})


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
