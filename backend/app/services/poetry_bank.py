# -*- coding: utf-8 -*-
"""诗意园 / ABC 数据加载：poems.json、narrations.json、quiz_bank.json、abc_scenes.json。

运行时扫描 data/poem_scenes/{poemId}/ 生成场景图列表；缺失时用占位图兜底。
"""
import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Dict, List

from ..config import settings

logger = logging.getLogger("kidspark.poetry_bank")

PLACEHOLDER_SCENE = "/static/placeholder_scene.png"


@lru_cache(maxsize=1)
def poems() -> List[dict]:
    path = settings.data_path / "poems.json"
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def narrations() -> Dict[str, dict]:
    path = settings.data_path / "narrations.json"
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def quiz_bank() -> Dict[str, list]:
    path = settings.data_path / "quiz_bank.json"
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def quiz_verses() -> Dict[str, list]:
    """每关对应的诗句（build_quiz_verses.py 离线生成）；缺失时返回空表。"""
    path = settings.data_path / "quiz_verses.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


@lru_cache(maxsize=1)
def abc_scenes() -> dict:
    path = settings.data_path / "abc_scenes.json"
    return json.loads(path.read_text(encoding="utf-8"))


def poem_by_id(poem_id: str) -> dict | None:
    for p in poems():
        if p["poemId"] == poem_id:
            return p
    return None


def poems_of_grade(grade: str) -> List[dict]:
    return [p for p in poems() if p.get("grade") == grade]


def scene_images(poem_id: str) -> List[str]:
    """场景图 URL 列表（按文件名排序）；缺失时以占位图兜底，至少返回 4 张。"""
    folder: Path = settings.data_path / "poem_scenes" / poem_id
    urls: List[str] = []
    if folder.is_dir():
        for f in sorted(folder.iterdir()):
            if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp"):
                urls.append(f"/static/poem_scenes/{poem_id}/{f.name}")
    if not urls:
        urls = [PLACEHOLDER_SCENE]
    return urls


def grade_key(grade: str) -> str:
    """一年级 -> grade1。"""
    return {"一年级": "grade1", "二年级": "grade2", "三年级": "grade3"}.get(grade, "grade3")
