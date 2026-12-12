# -*- coding: utf-8 -*-
"""DeepSeek（OpenAI 兼容网关）封装：超时 60s、失败重试 1 次、JSON 模式降级剥壳。"""
import json
import logging
import re
from typing import Any, AsyncIterator, List, Optional

from openai import AsyncOpenAI, BadRequestError

from ..config import settings
from ..deps import ApiError

logger = logging.getLogger("kidspark.llm")

_client: Optional[AsyncOpenAI] = None


def client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(
            api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_base_url,
            timeout=60.0,
            max_retries=0,
        )
    return _client


def _is_param_error(exc: Exception) -> bool:
    return isinstance(exc, BadRequestError)


async def chat(
    messages: List[dict],
    *,
    json_mode: bool = False,
    deep_think: bool = False,
    vision: bool = False,
    temperature: Optional[float] = None,
) -> str:
    """一次聊天补全调用。deep_think=True 时开启推理（判断/推理类）；生成类轻量调用关闭。"""
    model = (settings.deepseek_vision_model or settings.deepseek_model) if vision \
        else settings.deepseek_model
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": False,
        "timeout": 60,
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    if deep_think:
        kwargs["reasoning_effort"] = "high"
    if temperature is not None:
        kwargs["temperature"] = temperature

    last_exc: Exception | None = None
    for attempt in range(2):  # 失败重试 1 次
        try:
            resp = await client().chat.completions.create(**kwargs)
            content = resp.choices[0].message.content or ""
            logger.info("llm ok model=%s json=%s think=%s chars=%d",
                        model, json_mode, deep_think, len(content))
            return content
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            # 网关不支持 reasoning_effort / json_object 时降级去掉再试
            if _is_param_error(exc) and attempt == 0:
                dropped = False
                for key in ("reasoning_effort", "response_format"):
                    if key in kwargs:
                        kwargs.pop(key)
                        dropped = True
                if dropped:
                    logger.warning("llm 降级参数重试: %s", exc)
                    continue
            logger.warning("llm 调用失败(attempt %d): %s", attempt + 1, exc)
    raise ApiError(50001, f"AI 服务调用失败：{last_exc}")


_JSON_BLOCK = re.compile(r"```(?:json)?\s*([\s\S]*?)```")


def extract_json(text: str) -> Any:
    """从模型输出中稳健地解析 JSON：优先整体解析 -> 代码块 -> 首个 {...}/[...]。"""
    text = (text or "").strip()
    for candidate in (text, ):
        try:
            return json.loads(candidate)
        except json.JSONDecodeError:
            pass
    m = _JSON_BLOCK.search(text)
    if m:
        try:
            return json.loads(m.group(1).strip())
        except json.JSONDecodeError:
            pass
    for pattern in (r"\{[\s\S]*\}", r"\[[\s\S]*\]"):
        m = re.search(pattern, text)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                continue
    raise ApiError(50001, "AI 返回内容无法解析为 JSON")


async def chat_json(messages: List[dict], *, deep_think: bool = False,
                    vision: bool = False) -> Any:
    """json_object 模式 + 解析失败降级正则剥壳。"""
    try:
        text = await chat(messages, json_mode=True, deep_think=deep_think,
                          vision=vision)
        return extract_json(text)
    except ApiError as exc:
        if "无法解析" not in exc.message:
            raise
        # json_object 模式解析失败 → 关闭该模式再试一次
        text = await chat(messages, deep_think=deep_think, vision=vision)
        return extract_json(text)


async def chat_stream(
    messages: List[dict],
    *,
    temperature: Optional[float] = 0.7,
) -> AsyncIterator[str]:
    """流式聊天补全：逐段产出增量文本。"""
    model = settings.deepseek_model
    kwargs: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": True,
        "timeout": 60,
    }
    if temperature is not None:
        kwargs["temperature"] = temperature

    total_chars = 0
    try:
        stream = await client().chat.completions.create(**kwargs)
        async for chunk in stream:
            choices = getattr(chunk, "choices", None) or []
            if not choices:
                continue
            delta = getattr(choices[0], "delta", None)
            text = getattr(delta, "content", None) if delta else None
            if text:
                total_chars += len(text)
                yield text
        logger.info("llm stream ok model=%s chars=%d", model, total_chars)
    except Exception as exc:  # noqa: BLE001
        logger.warning("llm 流式调用失败: %s", exc)
        raise ApiError(50001, f"AI 服务调用失败：{exc}")
