# -*- coding: utf-8 -*-
"""Redis 会话短期记忆：小数岛 / ABC 通用。

- `chat:{sessionId}` 为 list，每轮 RPUSH 一条 JSON（OpenAI 消息格式）
- LTRIM 保留最近 12 条，EXPIRE 2 小时
- 另存 `chatmeta:{sessionId}` 存业务状态（如 ABC 当前场景/轮次）
"""
import json
import logging
from typing import Any, List, Optional

from ..deps import rds

logger = logging.getLogger("kidspark.sessions")

HISTORY_KEY = "chat:{sid}"
META_KEY = "chatmeta:{sid}"
MAX_TURNS = 24  # 保留最近 24 条消息（约 10+ 轮对话记忆）
TTL_SECONDS = 2 * 3600


async def append_message(session_id: str, role: str, content: Any) -> None:
    r = rds()
    key = HISTORY_KEY.format(sid=session_id)
    await r.rpush(key, json.dumps({"role": role, "content": content},
                                  ensure_ascii=False))
    await r.ltrim(key, -MAX_TURNS, -1)
    await r.expire(key, TTL_SECONDS)


async def get_history(session_id: str) -> List[dict]:
    raw = await rds().lrange(HISTORY_KEY.format(sid=session_id), 0, -1)
    out: List[dict] = []
    for item in raw:
        try:
            out.append(json.loads(item))
        except json.JSONDecodeError:
            continue
    return out


async def replace_last_assistant(session_id: str, new_content: Any) -> bool:
    """「换个思路」：替换最近一条 assistant 消息（不追加）。"""
    r = rds()
    key = HISTORY_KEY.format(sid=session_id)
    total = await r.llen(key)
    for idx in range(total - 1, -1, -1):
        try:
            item = json.loads(await r.lindex(key, idx))
        except json.JSONDecodeError:
            continue
        if item.get("role") == "assistant":
            item["content"] = new_content
            await r.lset(key, idx, json.dumps(item, ensure_ascii=False))
            return True
    return False


async def clear(session_id: str) -> None:
    r = rds()
    await r.delete(HISTORY_KEY.format(sid=session_id),
                   META_KEY.format(sid=session_id))


async def set_meta(session_id: str, meta: dict) -> None:
    await rds().set(META_KEY.format(sid=session_id),
                    json.dumps(meta, ensure_ascii=False), ex=TTL_SECONDS)


async def get_meta(session_id: str) -> Optional[dict]:
    raw = await rds().get(META_KEY.format(sid=session_id))
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None
