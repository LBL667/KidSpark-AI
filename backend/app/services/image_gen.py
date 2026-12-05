# -*- coding: utf-8 -*-
"""腾讯 MaaS hy-image-v3.5-preview 生图封装 + Pillow 16:9 圆角后处理。

协议（TokenHub Hy 生图指南）：
- POST {HY_IMAGE_URL}，body: {model, messages:[{role:"user",content:[{type:"text",text:prompt}]}], size, session}
- 同步返回，取 choices[0].delta.image.url（临时地址 12h，必须立即下载转存）
"""
import asyncio
import io
import logging
import uuid
from typing import Optional

import httpx
from PIL import Image, ImageDraw

from ..config import settings
from ..deps import ApiError

logger = logging.getLogger("kidspark.image_gen")

IMAGE_SEM = asyncio.Semaphore(4)  # 并发上限 4


async def generate_image_bytes(prompt: str, session: str,
                               size: str = "1024x576") -> bytes:
    """调用生图接口并下载图片二进制。失败抛 ApiError(50001)。"""
    body = {
        "model": settings.hy_image_model,
        "messages": [{"role": "user",
                      "content": [{"type": "text", "text": prompt}]}],
        "size": size,
        "session": session,
    }
    async with IMAGE_SEM:
        async with httpx.AsyncClient(timeout=180) as client:
            resp = await client.post(
                settings.hy_image_url, json=body,
                headers={"Authorization": f"Bearer {settings.hy_image_api_key}"},
            )
            if resp.status_code != 200:
                raise ApiError(50001,
                               f"生图接口异常 HTTP {resp.status_code}: {resp.text[:200]}")
            data = resp.json()
            # 失败终态帧：finish_reason=error + error 对象
            choice = (data.get("choices") or [{}])[0]
            if data.get("error") or choice.get("finish_reason") == "error":
                err = data.get("error") or {}
                raise ApiError(50001, f"生图被拒绝：{err.get('message', err.get('code', 'unknown'))}")
            url = ((choice.get("delta") or {}).get("image") or {}).get("url")
            if not url:
                raise ApiError(50001, "生图响应缺少图片地址")
            img_resp = await client.get(url, follow_redirects=True, timeout=60)
            img_resp.raise_for_status()
            return img_resp.content


def crop_ratio_rounded(img: Image.Image, ratio: float = 3 / 4,
                       radius_ratio: float = 0.04) -> Image.Image:
    """中心裁剪为指定宽高比（默认 3:4 竖版），加微圆角（RGBA）。"""
    width, height = img.size
    if width / height > ratio:
        new_w = int(height * ratio)
        left = (width - new_w) // 2
        img = img.crop((left, 0, left + new_w, height))
    else:
        new_h = int(width / ratio)
        top = (height - new_h) // 2
        img = img.crop((0, top, width, top + new_h))

    img = img.convert("RGBA")
    radius = max(8, int(img.width * radius_ratio))
    mask = Image.new("L", img.size, 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, img.width - 1, img.height - 1),
                           radius=radius, fill=255)
    img.putalpha(mask)
    return img


async def render_story_image(prompt: str, session: str,
                             retries: int = 2) -> Optional[bytes]:
    """生成 + 后处理；单张失败重试 2 次，仍失败返回 None（用占位图）。"""
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        try:
            raw = await generate_image_bytes(
                prompt, f"{session}-{uuid.uuid4().hex[:6]}")
            img = Image.open(io.BytesIO(raw))
            out = crop_ratio_rounded(img, ratio=16 / 9)
            buf = io.BytesIO()
            out.save(buf, format="PNG")
            return buf.getvalue()
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            logger.warning("生图失败(attempt %d): %s", attempt + 1, exc)
    logger.error("生图最终失败: %s", last_exc)
    return None
