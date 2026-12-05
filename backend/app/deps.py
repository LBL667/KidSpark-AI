# -*- coding: utf-8 -*-
"""公共依赖：Redis 连接、LLM 客户端、统一响应与错误、年级/客户端解析。"""
import uuid
from typing import Any, Optional

import redis.asyncio as aioredis
from fastapi import Request

from .config import GRADES, settings


class ApiError(Exception):
    """业务错误：由全局异常处理器包装成统一响应体。"""

    def __init__(self, code: int, message: str, status: int = 200):
        self.code = code
        self.message = message
        self.status = status
        super().__init__(message)


# ---- Redis ----
redis_client: Optional[aioredis.Redis] = None


def init_redis() -> aioredis.Redis:
    global redis_client
    redis_client = aioredis.from_url(
        settings.redis_url, decode_responses=True,
        socket_connect_timeout=5, socket_timeout=10,
    )
    return redis_client


def rds() -> aioredis.Redis:
    if redis_client is None:
        raise ApiError(50001, "Redis 未初始化")
    return redis_client


# ---- 请求上下文 / 统一响应 ----
def request_id(request: Request) -> str:
    return getattr(request.state, "request_id", "") or uuid.uuid4().hex[:12]


def ok(request: Request, data: Any = None, message: str = "ok") -> dict:
    return {"code": 0, "message": message, "data": data,
            "requestId": request_id(request)}


# ---- 年级 / 客户端 ----
def normalize_grade(raw: Optional[str]) -> str:
    """校验年级枚举；非法抛 40001。空值默认三年级。"""
    if raw is None or str(raw).strip() == "":
        return GRADES[2]
    value = str(raw).strip()
    if value not in GRADES:
        raise ApiError(40001, f"年级参数非法：{value}（仅支持一~三年级）")
    return value


def header_grade(request: Request, fallback: str = GRADES[2]) -> str:
    """X-Child-Grade 头：兼容原样中文与百分号编码（浏览器 fetch 只允许单字节头）。"""
    value = request.headers.get("X-Child-Grade", "")
    if "%" in value:
        try:
            from urllib.parse import unquote
            value = unquote(value)
        except Exception:  # noqa: BLE001
            pass
    return value if value in GRADES else fallback


def client_id(request: Request) -> str:
    """演示模式单用户：前端 localStorage 生成 UUID 后经 X-Client-Id 上报。"""
    raw = request.headers.get("X-Client-Id", "").strip()
    return raw[:64] if raw else "demo-user"


def grade_of(request: Request, query_grade: Optional[str]) -> str:
    """接口年级解析顺序：Query grade > X-Child-Grade 头 > 默认三年级。"""
    if query_grade:
        return normalize_grade(query_grade)
    header = header_grade(request, "")
    if header in GRADES:
        return header
    return GRADES[2]
