# -*- coding: utf-8 -*-
"""腾讯 TokenHub 语音服务（tenlai TTS/ASR）封装。

TTS : POST {base}/v1/tenlai/ttsproxy/text_to_voice  (单次上限约 100 字，超出报 InvalidParameterValue)
      -> data.audio_url。因此长文本按句子切片，每片单独合成，返回多段音频 URL 列表，前端顺序连播。
ASR : POST {base}/v1/tenlai/asrproxy/create_rec_task        {model,input_url} -> id
      POST {base}/v1/tenlai/asrproxy/describe_task_status   {model,task_id} -> output.text
"""
import asyncio
import re
import time

import httpx

from ..config import settings
from ..deps import ApiError

# ASR 结果里的 [起始,结束] 时间戳前缀，去掉只留文字
_TS = re.compile(r"\[\s*\d+:\d+(?:\.\d+)?\s*,\s*\d+:\d+(?:\.\d+)?\s*\]")
_TIMEOUT = 60
# TTS 单片最大字符数（实测 100 可用、120 失败，取 90 保守值）
_TTS_CHUNK = 90
# 切片并行合成的并发上限（避免触发上游限流）
_TTS_CONCURRENCY = 4
# 单片失败重试次数与退避基数
_TTS_RETRIES = 2
_TTS_RETRY_DELAY = 0.6
# 按句末标点切分，保留标点
_SENT = re.compile(r'(?<=[。！？!?；;\.\n])')


def _headers() -> dict:
    return {"Authorization": "Bearer " + settings.tencent_voice_api_key}


def _clean_text(raw: str) -> str:
    out = []
    for line in (raw or "").splitlines():
        line = _TS.sub("", line).strip()
        if line:
            out.append(line)
    return " ".join(out).strip()


def _split_text(text: str, limit: int = _TTS_CHUNK) -> list:
    """把长文本切成每段 <= limit 的片段：优先按句末标点，超长句再硬切。"""
    text = (text or "").strip()
    if not text:
        return []
    parts = _SENT.split(text)
    chunks, cur = [], ""
    for p in parts:
        p = p.strip()
        if not p:
            continue
        if len(cur) + len(p) <= limit:
            cur += p
        else:
            if cur:
                chunks.append(cur)
                cur = ""
            while len(p) > limit:
                chunks.append(p[:limit])
                p = p[limit:]
            cur = p
    if cur:
        chunks.append(cur)
    return chunks or [text]


async def _synth_one(client: httpx.AsyncClient, chunk: str) -> str:
    """单片合成：失败自动重试（指数退避），杜绝一次抖动毁掉整段朗读。"""
    body = {
        "model": settings.tencent_tts_model,
        "text": chunk,
        "voice_setting": {"voice_id": settings.tencent_tts_voice_id,
                          "speed": 1, "volume": 0},
        "audio_setting": {"sample_rate": 16000},
        "output_format": "mp3",
    }
    last_err = ""
    delay = _TTS_RETRY_DELAY
    for attempt in range(_TTS_RETRIES + 1):
        try:
            resp = await client.post(
                settings.tencent_voice_base + "/v1/tenlai/ttsproxy/text_to_voice",
                json=body, headers=_headers())
            if resp.status_code == 200:
                url = (resp.json().get("data") or {}).get("audio_url")
                if url:
                    return url
                last_err = f"缺少 audio_url: {str(resp.json())[:120]}"
            else:
                last_err = f"HTTP {resp.status_code}: {resp.text[:120]}"
        except httpx.HTTPError as exc:
            last_err = f"网络异常: {exc}"
        if attempt < _TTS_RETRIES:
            await asyncio.sleep(delay)
            delay *= 2
    raise ApiError(50001, f"语音合成失败（{last_err}）")


async def tts(text: str) -> list:
    """文字转语音，返回 mp3 音频 URL 列表（长文本自动切片，切片并行合成）。"""
    text = (text or "").strip()
    if not text:
        raise ApiError(40001, "合成文本为空")
    if not settings.tencent_voice_api_key:
        raise ApiError(50001, "语音服务未配置 TENCENT_VOICE_API_KEY")
    chunks = _split_text(text, _TTS_CHUNK)
    sem = asyncio.Semaphore(_TTS_CONCURRENCY)
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        async def _run(ch: str) -> str:
            async with sem:
                return await _synth_one(client, ch)
        urls = await asyncio.gather(*[_run(ch) for ch in chunks])
    return list(urls)


async def asr(input_url: str, timeout_s: float = 60) -> str:
    """录音转文字：TokenHub 按 input_url 拉取音频，异步识别后返回纯文本。"""
    if not input_url:
        raise ApiError(40001, "音频地址为空")
    if not settings.tencent_voice_api_key:
        raise ApiError(50001, "语音服务未配置 TENCENT_VOICE_API_KEY")
    base = settings.tencent_voice_base
    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        r = await client.post(
            base + "/v1/tenlai/asrproxy/create_rec_task",
            json={"model": settings.tencent_asr_model, "input_url": input_url},
            headers=_headers())
        if r.status_code != 200:
            raise ApiError(50001, f"识别任务创建失败 HTTP {r.status_code}: {r.text[:160]}")
        tid = (r.json() or {}).get("id")
        if tid is None:
            raise ApiError(50001, f"识别任务返回缺少 id: {r.text[:160]}")
        deadline = time.time() + timeout_s
        while time.time() < deadline:
            await asyncio.sleep(2)
            rr = await client.post(
                base + "/v1/tenlai/asrproxy/describe_task_status",
                json={"model": settings.tencent_asr_model, "task_id": tid},
                headers=_headers())
            if rr.status_code != 200:
                continue
            j = rr.json() or {}
            status = str(j.get("status") or "").lower()
            if status in ("completed", "success", "succeeded", "finished", "done"):
                out = j.get("output") or {}
                return _clean_text(out.get("text") or out.get("result") or "")
            if status in ("failed", "error"):
                raise ApiError(50001, f"语音识别失败: {str(j)[:160]}")
        raise ApiError(50001, "语音识别超时")
