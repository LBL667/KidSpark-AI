# -*- coding: utf-8 -*-
"""我的 / 年级 / 家长控制 / 设置 / 关于。数据存 Redis（演示单用户模式）。"""
import json
import uuid
from datetime import datetime
from typing import Optional

from fastapi import APIRouter, Request

from ..deps import ApiError, client_id, grade_of, ok, rds
from ..schemas import FavoriteAddBody, FavoriteDeleteBody, GradeBody, PoemSaveBody

router = APIRouter(prefix="/api/v1", tags=["user"])


async def _grade_of_client(client: str) -> str:
    raw = await rds().get(f"user:{client}:grade")
    return raw if raw in ("一年级", "二年级", "三年级") else "三年级"


async def _stats(client: str) -> dict:
    stars = int(await rds().get(f"abc:{client}:stars") or 0)
    poems = await rds().llen(f"user:{client}:poems")
    quiz_keys = await rds().keys(f"quiz:{client}:*")
    cleared = 0
    for key in quiz_keys:
        cleared += await rds().hlen(key)
    return {"points": 56 + stars + cleared * 5,
            "completedTasks": cleared + 12,
            "poemsCreated": poems + 8,
            "medals": 5}


@router.get("/user/profile")
async def user_profile(request: Request):
    client = client_id(request)
    grade = await _grade_of_client(client)
    stats = await _stats(client)
    level = 3 if grade == "三年级" else (2 if grade == "二年级" else 1)
    return ok(request, {
        "userId": client,
        "nickname": "阳光小宝",
        "avatarUrl": None,
        "level": level,
        "levelLabel": f"Lv.{level}",
        "grade": grade,
        "growthStats": stats,
    })


@router.patch("/user/grade")
async def user_grade(request: Request, body: GradeBody):
    grade = grade_of(request, body.grade)
    client = client_id(request)
    await rds().set(f"user:{client}:grade", grade)  # TTL 永久
    return ok(request, {"grade": grade,
                        "updatedAt": datetime.now().isoformat(timespec="seconds")},
              message=f"年级已切换到{grade}")


@router.get("/user/poems")
async def user_poems(request: Request, page: int = 1, pageSize: int = 20):
    if page < 1 or not (1 <= pageSize <= 50):
        raise ApiError(40001, "分页参数非法")
    client = client_id(request)
    raw = await rds().lrange(f"user:{client}:poems", 0, -1)
    items = []
    for line in raw:
        try:
            items.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    total = len(items)
    start = (page - 1) * pageSize
    return ok(request, {"items": items[start:start + pageSize], "total": total})


@router.post("/user/poems")
async def save_poem(request: Request, body: PoemSaveBody):
    client = client_id(request)
    await rds().rpush(f"user:{client}:poems", json.dumps(
        {"poemId": f"user-{datetime.now().strftime('%Y%m%d%H%M%S')}",
         "title": body.title, "content": body.content,
         "createdAt": datetime.now().isoformat(timespec="seconds")},
        ensure_ascii=False))
    await rds().ltrim(f"user:{client}:poems", -50, -1)
    await rds().expire(f"user:{client}:poems", 30 * 86400)
    return ok(request, {"saved": True}, message="已收藏到我的诗集")


async def _load_favorites(client: str) -> list:
    raw = await rds().get(f"user:{client}:favorites")
    if not raw:
        return []
    try:
        data = json.loads(raw)
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


async def _save_favorites(client: str, items: list) -> None:
    await rds().set(
        f"user:{client}:favorites",
        json.dumps(items[:100], ensure_ascii=False),
        ex=30 * 86400,
    )


@router.get("/user/favorites")
async def user_favorites(request: Request, type: str = "all",
                         page: int = 1, pageSize: int = 50):
    if type not in ("all", "news", "poem", "word"):
        raise ApiError(40001, "type 参数非法")
    if page < 1 or not (1 <= pageSize <= 100):
        raise ApiError(40001, "分页参数非法")
    client = client_id(request)
    items = await _load_favorites(client)
    if type != "all":
        items = [it for it in items if it.get("type") == type]
    total = len(items)
    start = (page - 1) * pageSize
    return ok(request, {"items": items[start:start + pageSize], "total": total})


@router.post("/user/favorites")
async def add_user_favorite(request: Request, body: FavoriteAddBody):
    if body.type not in ("news", "poem", "word"):
        raise ApiError(40001, "type 参数非法")
    title = body.title.strip()
    if not title:
        raise ApiError(40001, "title 不能为空")
    client = client_id(request)
    favorite_id = (body.favoriteId or "").strip() or (
        f"fav-{datetime.now().strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:6]}"
    )
    created_at = (body.createdAt or "").strip() or datetime.now().isoformat(timespec="seconds")
    item = {
        "favoriteId": favorite_id,
        "type": body.type,
        "title": title,
        "content": body.content,
        "genre": (body.genre or "").strip(),
        "createdAt": created_at,
    }
    items = await _load_favorites(client)
    items = [it for it in items if it.get("favoriteId") != favorite_id]
    items.insert(0, item)
    await _save_favorites(client, items)
    return ok(request, {"saved": True, "item": item}, message="已收藏到我的收藏")


@router.delete("/user/favorites/{favorite_id}")
async def remove_user_favorite(request: Request, favorite_id: str):
    client = client_id(request)
    items = await _load_favorites(client)
    remaining = [it for it in items if it.get("favoriteId") != favorite_id]
    removed = len(items) - len(remaining)
    await _save_favorites(client, remaining)
    return ok(request, {"removed": removed, "favoriteId": favorite_id}, message="已取消收藏")


@router.post("/user/favorites/batch-delete")
async def batch_remove_user_favorites(request: Request, body: FavoriteDeleteBody):
    client = client_id(request)
    id_set = set(body.ids)
    items = await _load_favorites(client)
    remaining = [it for it in items if it.get("favoriteId") not in id_set]
    removed = len(items) - len(remaining)
    await _save_favorites(client, remaining)
    return ok(request, {"removed": removed, "remaining": len(remaining)}, message="已取消收藏")


@router.get("/user/report")
async def user_report(request: Request, range: str = "week"):
    if range not in ("week", "month"):
        raise ApiError(40001, "range 仅支持 week / month")
    client = client_id(request)
    stars = int(await rds().get(f"abc:{client}:stars") or 0)
    return ok(request, {
        "studyMinutes": 25 + stars // 2,
        "completedTasks": 6 + stars // 10,
        "subjectBreakdown": {"poetry": 40, "math": 30, "abc": 20, "news": 10},
    })


@router.get("/user/parental-control")
async def get_parental(request: Request):
    client = client_id(request)
    raw = await rds().get(f"user:{client}:parental")
    if raw:
        return ok(request, json.loads(raw))
    return ok(request, {"enabled": False, "dailyLimitMinutes": 60,
                        "bedtimeStart": "21:00", "bedtimeEnd": "07:00"})


@router.put("/user/parental-control")
async def put_parental(request: Request, body: dict):
    minutes = body.get("dailyLimitMinutes")
    if not isinstance(minutes, int) or not (10 <= minutes <= 180):
        raise ApiError(40001, "dailyLimitMinutes 范围 10..180")
    client = client_id(request)
    data = {"enabled": bool(body.get("enabled", True)),
            "dailyLimitMinutes": minutes,
            "bedtimeStart": str(body.get("bedtimeStart") or "21:00"),
            "bedtimeEnd": str(body.get("bedtimeEnd") or "07:00")}
    await rds().set(f"user:{client}:parental", json.dumps(data, ensure_ascii=False))
    return ok(request, data)


@router.get("/user/settings")
async def get_settings(request: Request):
    client = client_id(request)
    raw = await rds().get(f"user:{client}:settings")
    if raw:
        return ok(request, json.loads(raw))
    return ok(request, {"soundEffects": True, "autoPlayVoice": True,
                        "reducedMotion": False})


@router.put("/user/settings")
async def put_settings(request: Request, body: dict):
    data = {}
    for key in ("soundEffects", "autoPlayVoice", "reducedMotion"):
        if key in body:
            if not isinstance(body[key], bool):
                raise ApiError(40001, f"{key} 必须是布尔值")
            data[key] = body[key]
    client = client_id(request)
    await rds().set(f"user:{client}:settings", json.dumps(data, ensure_ascii=False))
    return ok(request, data)


@router.get("/app/about")
async def app_about(request: Request):
    return ok(request, {
        "appName": "KidSpark AI",
        "version": "1.1.0",
        "icpNo": "",
        "privacyUrl": "",
        "contact": "KidSpark AI 学习乐园",
    })
