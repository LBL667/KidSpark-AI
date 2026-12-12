# -*- coding: utf-8 -*-
"""Pydantic 请求模型。响应统一走 ok() 包装的 dict。"""
from typing import List, Optional

from pydantic import BaseModel, Field


class NewsGenerateBody(BaseModel):
    grade: Optional[str] = None
    category: Optional[str] = None          # 兴趣标签：推荐/航天/自然/科技/体育
    categories: Optional[List[str]] = None  # 兼容旧契约数组形态


class PoetryCreateBody(BaseModel):
    grade: Optional[str] = None
    genre: Optional[str] = None
    text: Optional[str] = None
    idea: Optional[str] = None  # 兼容旧契约字段
    sessionId: Optional[str] = None
    saveToCollection: bool = False


class PoetryQuizSubmitBody(BaseModel):
    poemId: Optional[str] = None
    level: Optional[int] = None
    choice: Optional[str] = None
    # 兼容 API_DOC 旧契约
    quizId: Optional[str] = None
    optionId: Optional[str] = None


class MathChatBody(BaseModel):
    sessionId: Optional[str] = None
    text: Optional[str] = None
    message: Optional[str] = None  # 兼容旧契约
    imageId: Optional[str] = None
    fileId: Optional[str] = None  # 兼容旧契约
    grade: Optional[str] = None


class MathIdeaBody(BaseModel):
    sessionId: str


class MathResetBody(BaseModel):
    sessionId: Optional[str] = None
    mode: str = "new"
    grade: Optional[str] = None


class AbcStartBody(BaseModel):
    sceneId: str
    grade: Optional[str] = None


class AbcReplyBody(BaseModel):
    sessionId: str
    text: str


class AbcHintBody(BaseModel):
    sessionId: Optional[str] = None
    sceneId: Optional[str] = None
    grade: Optional[str] = None


class AbcProgressBody(BaseModel):
    wordId: Optional[str] = None
    sceneId: Optional[str] = None
    action: Optional[str] = None
    stars: Optional[int] = None
    grade: Optional[str] = None


class GradeBody(BaseModel):
    grade: str


class PoemSaveBody(BaseModel):
    title: str = Field(min_length=1, max_length=60)
    content: str = Field(min_length=1, max_length=2000)


class FavoriteAddBody(BaseModel):
    favoriteId: Optional[str] = Field(default=None, max_length=64)
    type: str = Field(default="poem", max_length=16)
    title: str = Field(min_length=1, max_length=80)
    content: str = Field(default="", max_length=2000)
    genre: Optional[str] = Field(default=None, max_length=32)
    createdAt: Optional[str] = Field(default=None, max_length=32)


class FavoriteDeleteBody(BaseModel):
    ids: List[str] = Field(min_length=1, max_length=100)


class AssistantChatBody(BaseModel):
    sessionId: Optional[str] = None
    message: str = Field(min_length=1, max_length=500)
    grade: Optional[str] = None
    page: Optional[str] = Field(default="知天下", max_length=32)
    context: Optional[dict] = None


class AssistantResetBody(BaseModel):
    sessionId: Optional[str] = None

