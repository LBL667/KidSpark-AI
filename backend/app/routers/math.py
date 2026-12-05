# -*- coding: utf-8 -*-
"""小数岛路由：上传识图 + 多轮引导对话 + 换个思路 + 新建对话。"""
import base64
import uuid
from pathlib import Path
from typing import Optional

import httpx
from fastapi import APIRouter, Request, UploadFile

from ..config import settings
from ..deps import ApiError, grade_of, ok, rds
from ..schemas import MathChatBody, MathIdeaBody, MathResetBody
from ..services import sessions
from ..services.llm import chat, chat_json

router = APIRouter(prefix="/api/v1", tags=["math"])

MAX_UPLOAD = 10 * 1024 * 1024
ALLOWED_MAGIC = {
    b"\xff\xd8\xff": "jpeg",
    b"\x89PNG": "png",
}

MATH_SYSTEM = (
    "你是给 1~3 年级小学生讲数学的助教。看懂图中题目后，用不超过 50 字引导式提问"
    "（我们一起思考一下……），绝不直接说出答案，一次只问一个问题。语气亲切，"
    "多用孩子听得懂的比喻。"
)

IDEA_SYSTEM = (
    "你是给 1~3 年级小学生讲数学的助教。学生希望你换个思路重新引导当前这道题。"
    "换一种完全不同的思路/方法重新讲解，同样不超过 50 字引导式提问，"
    "不给答案，一次只问一个问题。"
)


def _new_session() -> str:
    return "math-" + uuid.uuid4().hex[:12]


def _upload_path(file_id: str) -> Path:
    safe = file_id.replace("/", "").replace("\\", "").replace("..", "")
    return settings.static_path / "uploads" / f"{safe}"


async def _chat_once(messages: list, grade: str, vision: bool) -> str:
    system = MATH_SYSTEM if not vision else MATH_SYSTEM
    return await chat(
        [{"role": "system", "content": system}, *messages],
        vision=vision, deep_think=False, temperature=0.7)


@router.get("/math/problems/current")
async def math_current(request: Request, grade: Optional[str] = None):
    grade = grade_of(request, grade)
    session_id = _new_session()
    await sessions.set_meta(session_id, {"grade": grade, "problemId": "math-apples-01"})
    return ok(request, {
        "problemId": "math-apples-01",
        "sessionId": session_id,
        "problemImageUrl": None,
        "questionText": "一共有多少个苹果？",
        "initialHint": "你可以先数一数，或者把苹果分成两组试试：左边 3 个、右边 2 个，"
                       "一共有多少个呢？也可以拍照上传你的题目哦！",
    })


@router.post("/math/upload")
async def math_upload(request: Request, file: UploadFile,
                      sessionId: Optional[str] = None):
    content = await file.read()
    if not content:
        raise ApiError(40001, "请选择一张题目图片")
    if len(content) > MAX_UPLOAD:
        raise ApiError(41301, "图片太大啦，请控制在 10MB 以内")
    kind = None
    for magic, name in ALLOWED_MAGIC.items():
        if content.startswith(magic):
            kind = name
            break
    if file.content_type and file.content_type == "image/svg+xml":
        raise ApiError(41501, "不支持这种图片格式")
    if kind is None:
        raise ApiError(41501, "只支持 jpg / png 图片")

    upload_dir = settings.static_path / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    file_id = f"img-{uuid.uuid4().hex[:10]}.{kind}"
    path = upload_dir / file_id
    path.write_bytes(content)

    session_id = sessionId or _new_session()
    await sessions.set_meta(session_id, {"grade": grade_of(request, None),
                                         "imageId": file_id})
    return ok(request, {
        "fileId": file_id,
        "imageId": file_id,
        "imageUrl": f"/static/uploads/{file_id}",
        "sessionId": session_id,
    })


def _user_content(text: str, file_id: Optional[str]) -> list | str:
    """有图时返回多模态 content 数组；纯文本返回字符串。"""
    if not file_id:
        return text
    path = _upload_path(file_id)
    if not path.exists():
        raise ApiError(40401, "图片不存在或已过期")
    b64 = base64.b64encode(path.read_bytes()).decode()
    mime = "image/png" if file_id.endswith(".png") else "image/jpeg"
    content = [{"type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{b64}"}}]
    if text:
        content.append({"type": "text", "text": text})
    return content


@router.post("/math/chat")
async def math_chat(request: Request, body: MathChatBody):
    text = (body.text or body.message or "").strip()
    file_id = body.imageId or body.fileId
    if not text and not file_id:
        raise ApiError(40001, "请说一句话或上传题目图片")
    if len(text) > 300:
        raise ApiError(40001, "输入太长啦，请控制在 300 字以内")

    session_id = body.sessionId or _new_session()
    grade = grade_of(request, body.grade)
    history = await sessions.get_history(session_id)
    vision = bool(file_id)

    user_content = _user_content(text, file_id)
    messages = [*history, {"role": "user", "content": user_content}]
    reply = await _chat_once(messages, grade, vision)

    # 记忆：图片轮不回灌 base64（省内存），只记文字
    await sessions.append_message(session_id, "user", text or "[图片]")
    await sessions.append_message(session_id, "assistant", reply)
    meta = await sessions.get_meta(session_id) or {}
    meta.setdefault("grade", grade)
    if file_id:
        meta["imageId"] = file_id
    await sessions.set_meta(session_id, meta)
    return ok(request, {"sessionId": session_id, "reply": reply})


@router.post("/math/idea")
async def math_idea(request: Request, body: MathIdeaBody):
    history = await sessions.get_history(body.sessionId)
    if not history:
        raise ApiError(40401, "会话不存在或已过期")
    last_assistant = next((h["content"] for h in reversed(history)
                           if h.get("role") == "assistant"), None)
    if not last_assistant:
        raise ApiError(40001, "还没有可以换个思路的讲解")
    last_text = last_assistant if isinstance(last_assistant, str) \
        else " ".join(c.get("text", "") for c in last_assistant
                      if isinstance(c, dict))
    reply = await chat(
        [{"role": "system", "content": IDEA_SYSTEM},
         {"role": "user", "content": f"上一条讲解是：{last_text}\n请换一种思路重新引导。"}],
        temperature=0.9)
    await sessions.replace_last_assistant(body.sessionId, reply)
    return ok(request, {"sessionId": body.sessionId, "reply": reply})


@router.post("/math/sessions/reset")
async def math_reset(request: Request, body: MathResetBody):
    if body.mode not in ("retry", "new"):
        raise ApiError(40001, "mode 仅支持 retry / new")
    if body.sessionId:
        await sessions.clear(body.sessionId)
    new_id = _new_session()
    grade = grade_of(request, body.grade)
    await sessions.set_meta(new_id, {"grade": grade})
    return ok(request, {"sessionId": new_id, "problem": None})


@router.post("/math/hint")
async def math_hint(request: Request, body: dict):
    """旧契约：换个思路引导（与 /math/idea 同能力）。"""
    session_id = str(body.get("sessionId") or "")
    if not session_id:
        raise ApiError(40001, "sessionId 必填")
    history = await sessions.get_history(session_id)
    last = next((h["content"] for h in reversed(history)
                 if h.get("role") == "assistant"), "")
    last_text = last if isinstance(last, str) else \
        " ".join(c.get("text", "") for c in last if isinstance(c, dict))
    if not last_text:
        last_text = "图中一共有 5 个苹果（左边 3 个、右边 2 个）"
    reply = await chat(
        [{"role": "system", "content": IDEA_SYSTEM},
         {"role": "user", "content": f"上一条讲解是：{last_text}\n请换一种思路重新引导。"}],
        temperature=0.9)
    return ok(request, {"replyTitle": "我来想一想：", "replyText": reply,
                        "hasNextHint": False})
