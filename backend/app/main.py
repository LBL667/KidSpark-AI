# -*- coding: utf-8 -*-
"""KidSpark AI 后端入口：FastAPI + CORS + 统一响应/异常 + 静态资源。"""
import asyncio
import json
import logging
import shutil
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .deps import ApiError, init_redis, rds
from .routers import abc, assistant, math, news, poetry, user, voice
from .services.news_pipeline import (
    daily_news_scheduler_loop,
    seed_default_news_if_empty,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
logger = logging.getLogger("kidspark.main")


def _ensure_static() -> None:
    """启动前准备静态目录：占位图、古诗场景图拷贝。"""
    static_dir = settings.static_path
    (static_dir / "news").mkdir(parents=True, exist_ok=True)
    (static_dir / "uploads").mkdir(parents=True, exist_ok=True)

    # 占位图（新闻 16:9 / 古诗场景 4:3）
    placeholder = static_dir / "placeholder.png"
    scene_placeholder = static_dir / "placeholder_scene.png"
    if not placeholder.exists() or not scene_placeholder.exists():
        from PIL import Image, ImageDraw
        w, h = 1024, 576
        img = Image.new("RGB", (w, h), (227, 237, 252))
        draw = ImageDraw.Draw(img)
        # 渐变天空 + 简笔云朵与星星
        for y in range(h):
            t = y / h
            draw.line([(0, y), (w, y)],
                      fill=(int(227 - 40 * t), int(237 - 20 * t), 252))
        for cx, cy, r in ((180, 150, 46), (240, 150, 60), (300, 150, 44),
                          (760, 380, 40), (820, 380, 54), (880, 380, 38)):
            draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(255, 255, 255))
        for cx, cy in ((520, 120), (600, 220), (460, 260), (660, 130)):
            draw.ellipse((cx - 5, cy - 5, cx + 5, cy + 5), fill=(255, 214, 90))
        img.save(placeholder)
        scene_placeholder.write_bytes(placeholder.read_bytes())

    # 古诗场景图：app/data/poem_scenes -> static/poem_scenes（已存在则跳过）
    src = settings.data_path / "poem_scenes"
    dst = static_dir / "poem_scenes"
    if src.is_dir():
        for poem_dir in src.iterdir():
            if not poem_dir.is_dir():
                continue
            target = dst / poem_dir.name
            if not target.exists():
                shutil.copytree(poem_dir, target)

    # 新闻默认样例图：app/data/news_seed/images -> static/news/{seed_date}/（已存在则跳过）
    seed_dir = settings.data_path / "news_seed"
    seed_file = seed_dir / "feed.json"
    seed_imgs = seed_dir / "images"
    if seed_file.is_file() and seed_imgs.is_dir():
        try:
            seed_meta = json.loads(seed_file.read_text(encoding="utf-8"))
            seed_date = str(seed_meta.get("date") or "").strip() if isinstance(seed_meta, dict) else ""
        except (OSError, json.JSONDecodeError):
            seed_date = ""
        if seed_date:
            news_dst = static_dir / "news" / seed_date
            news_dst.mkdir(parents=True, exist_ok=True)
            for img_file in seed_imgs.iterdir():
                if not img_file.is_file():
                    continue
                target_file = news_dst / img_file.name
                if not target_file.exists():
                    shutil.copy2(img_file, target_file)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_redis()
    await rds().ping()
    _ensure_static()
    await seed_default_news_if_empty()
    logger.info("Redis 已连接：%s", settings.redis_url)
    stop_event = asyncio.Event()
    scheduler_task: asyncio.Task | None = None
    if settings.news_auto_schedule:
        scheduler_task = asyncio.create_task(daily_news_scheduler_loop(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        if scheduler_task is not None:
            scheduler_task.cancel()
            try:
                await scheduler_task
            except asyncio.CancelledError:
                pass


app = FastAPI(title="KidSpark AI Backend", version="1.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_id_middleware(request: Request, call_next):
    rid = request.headers.get("X-Request-Id") or uuid.uuid4().hex[:12]
    request.state.request_id = rid
    response = await call_next(request)
    response.headers["X-Request-Id"] = rid
    # API 响应一律禁缓存：生成完成后前端立刻能拉到新数据
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(ApiError)
async def api_error_handler(request: Request, exc: ApiError):
    return JSONResponse(status_code=exc.status, content={
        "code": exc.code, "message": exc.message, "data": None,
        "requestId": getattr(request.state, "request_id", ""),
    })


@app.exception_handler(RequestValidationError)
async def validation_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=200, content={
        "code": 40001, "message": "参数校验失败：" + str(exc.errors()[:1]),
        "data": None, "requestId": getattr(request.state, "request_id", ""),
    })


@app.exception_handler(Exception)
async def unhandled_handler(request: Request, exc: Exception):
    logger.exception("未处理异常")
    return JSONResponse(status_code=200, content={
        "code": 50001, "message": "服务开小差了，请稍后再试",
        "data": None, "requestId": getattr(request.state, "request_id", ""),
    })


@app.get("/api/v1/health")
async def health():
    return {"ok": True, "service": "kidspark-backend", "time": int(
        __import__("time").time() * 1000)}


app.include_router(news.router)
app.include_router(poetry.router)
app.include_router(math.router)
app.include_router(abc.router)
app.include_router(user.router)
app.include_router(voice.router)
app.include_router(assistant.router)

settings.static_path.mkdir(parents=True, exist_ok=True)  # StaticFiles 挂载前必须已存在
app.mount("/static", StaticFiles(directory=str(settings.static_path)), name="static")
