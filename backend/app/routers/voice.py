# -*- coding: utf-8 -*-
"""语音路由：服务端 TTS（文字转语音）+ ASR（录音转文字），供安卓/微信 H5 使用。

前端只负责 <audio> 播放 和 录音上传，合成与识别都放到服务端，
从根本上绕开安卓浏览器/微信里 Web Speech（TTS/ASR）不可用、Chrome 识别走 Google 被墙的问题。
"""
import pathlib
import uuid

from fastapi import APIRouter, File, Request, UploadFile

from ..config import settings
from ..deps import ApiError, ok
from ..services import tencent_voice

router = APIRouter(prefix="/api/v1", tags=["voice"])

MAX_AUDIO = 12 * 1024 * 1024

# 部署根目录（隧道地址文件所在处）；可通过 settings 覆盖
_TUNNEL_URL_FILE = pathlib.Path("/root/kidspark/.tunnel_url")


def _public_base(request: Request) -> str:
    """构造 TokenHub 能访问到的公网基地址（ASR 需要它来拉取录音）。

    关键：隧道转发到 nginx/后端时 Host 会变成 127.0.0.1，若据此拼接录音地址会被
    TokenHub 的 SSRF 防护判为内网地址而拒绝。因此优先用「隧道公网地址」。
    顺序：显式 public_base_url > .tunnel_url 文件 > 请求头推断。
    """
    base = (settings.public_base_url or "").strip()
    if not base:
        try:
            base = _TUNNEL_URL_FILE.read_text(encoding="utf-8").strip()
        except Exception:  # noqa: BLE001
            base = ""
    if base:
        return base.rstrip("/")
    host = request.headers.get("host") or request.url.netloc
    scheme = request.headers.get("x-forwarded-proto") or request.url.scheme
    return f"{scheme}://{host}"


@router.post("/tts")
async def tts_endpoint(request: Request, body: dict):
    """文字转语音：返回可播放的音频直链。"""
    text = str((body or {}).get("text") or "").strip()
    if not text:
        raise ApiError(40001, "text 必填")
    urls = await tencent_voice.tts(text)
    return ok(request, {"audioUrls": urls, "audioUrl": urls[0] if urls else None, "text": text})


@router.post("/asr")
async def asr_endpoint(request: Request, file: UploadFile = File(...)):
    """录音转文字：存到 static/uploads，再把公网地址交给 TokenHub 异步识别。"""
    content = await file.read()
    if not content:
        raise ApiError(40001, "录音为空")
    if len(content) > MAX_AUDIO:
        raise ApiError(41301, "录音太大，请控制在 12MB 以内")
    up = settings.static_path / "uploads"
    up.mkdir(parents=True, exist_ok=True)
    ext = pathlib.Path(file.filename or "").suffix.lower()
    if ext not in (".wav", ".mp3", ".m4a", ".mp4", ".webm", ".ogg"):
        ext = ".wav"
    name = f"asr-{uuid.uuid4().hex[:12]}{ext}"
    (up / name).write_bytes(content)
    audio_url = f"{_public_base(request)}/static/uploads/{name}"
    text = await tencent_voice.asr(audio_url)
    return ok(request, {"text": text, "audioUrl": audio_url})
