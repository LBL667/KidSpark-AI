# -*- coding: utf-8 -*-
"""全局悬浮 AI 助手路由：流式 SSE 对话与会话重置。"""
import json
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from ..deps import ApiError, grade_of, ok
from ..schemas import AssistantChatBody, AssistantResetBody
from ..services import llm, sessions

logger = logging.getLogger("kidspark.routers.assistant")

router = APIRouter(prefix="/api/v1", tags=["assistant"])


def _new_session() -> str:
    return "ai-" + uuid.uuid4().hex[:12]


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _build_system_prompt(grade: str, page: str, context: Optional[dict]) -> str:
    """构造适合小学低年级孩子的「小知」AI 伙伴提示词，融入当前页面上下文。"""
    grade_hint = {
        "一年级": "孩子读小学一年级（6-7岁），请用极其浅显、有画面感的日常比喻，少用生僻字和长句子。",
        "二年级": "孩子读小学二年级（7-8岁），请用生动亲切的口吻解释清楚原理，适当联系生活常识。",
        "三年级": "孩子读小学三年级（8-9岁），可以讲得更有探索感，鼓励提问和独立思考。",
    }.get(grade, "孩子是小学生，请用亲切、好奇、充满鼓励的语气讲解。")

    lines = [
        f"你是 KidSpark AI 里的儿童科普与学习伙伴「小知」。当前孩子正在浏览「{page}」页面。",
        grade_hint,
        "回答规范：",
        "1. 语气温暖、积极、充满好奇心，称呼孩子为「小朋友」或自然对话。",
        "2. 回答精炼清晰，通常控制在 80-180 字以内（除非孩子明确要求讲详细故事或长解答）。",
        "3. 多用孩子听得懂的生活比喻，避免生硬的 Markdown 标题、表格或复杂符号，纯自然段或简短序号即可。",
        "4. 严禁涉及不适合儿童的内容，保持科学严谨与童趣兼备。",
    ]

    if isinstance(context, dict) and context:
        ctx_parts = []
        cat = str(context.get("category") or "").strip()
        if cat:
            ctx_parts.append(f"当前新闻分类：{cat}")
        active = context.get("activeStory")
        if isinstance(active, dict) and active.get("title"):
            title = str(active.get("title") or "").strip()[:80]
            text = str(active.get("text") or "").strip()[:240]
            ctx_parts.append(f"正在阅读的新闻：《{title}》" + (f"（摘要：{text}）" if text else ""))
        headlines = context.get("headlines")
        if isinstance(headlines, list) and headlines:
            items = []
            for h in headlines[:5]:
                if isinstance(h, dict):
                    t = str(h.get("title") or "").strip()
                    if t:
                        items.append(t[:50])
                elif isinstance(h, str) and h.strip():
                    items.append(h.strip()[:50])
            if items:
                ctx_parts.append("页面可见新闻：" + "；".join(items))
        if ctx_parts:
            lines.append("当前页面上下文（仅在孩子问及相关内容时自然结合，不要生硬复述）：")
            lines.extend(ctx_parts)

    return "\n".join(lines)


@router.post("/assistant/chat/stream")
async def assistant_chat_stream(request: Request, body: AssistantChatBody):
    text = body.message.strip()
    if not text:
        raise ApiError(40001, "请输入想问的问题哦")

    session_id = (body.sessionId or "").strip() or _new_session()
    grade = grade_of(request, body.grade)
    page = (body.page or "知天下").strip()

    try:
        history = await sessions.get_history(session_id)
    except Exception:  # noqa: BLE001
        logger.warning("读取会话历史失败 sid=%s", session_id)
        history = []

    system_prompt = _build_system_prompt(grade, page, body.context)
    messages = [
        {"role": "system", "content": system_prompt},
        *history,
        {"role": "user", "content": text},
    ]

    async def event_gen():
        yield _sse("meta", {"sessionId": session_id})
        full_parts: list[str] = []
        disconnected = False
        try:
            async for delta in llm.chat_stream(messages, temperature=0.7):
                if await request.is_disconnected():
                    disconnected = True
                    break
                full_parts.append(delta)
                yield _sse("delta", {"text": delta})
        except ApiError as exc:
            yield _sse("error", {"message": exc.message})
            return
        except Exception as exc:  # noqa: BLE001
            logger.exception("assistant 流式输出异常")
            yield _sse("error", {"message": f"小知遇到了一点小问题：{exc}"})
            return

        full_reply = "".join(full_parts).strip()
        if full_reply:
            try:
                await sessions.append_message(session_id, "user", text)
                await sessions.append_message(session_id, "assistant", full_reply)
            except Exception:  # noqa: BLE001
                logger.warning("保存会话记忆失败 sid=%s", session_id)

        if not disconnected:
            yield _sse("done", {"sessionId": session_id, "reply": full_reply})

    return StreamingResponse(
        event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/assistant/reset")
async def assistant_reset(request: Request, body: AssistantResetBody):
    if body.sessionId:
        try:
            await sessions.clear(body.sessionId)
        except Exception:  # noqa: BLE001
            logger.warning("清理会话失败 sid=%s", body.sessionId)
    return ok(request, {"sessionId": _new_session()})
