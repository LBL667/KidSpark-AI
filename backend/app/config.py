# -*- coding: utf-8 -*-
"""全局配置：pydantic-settings 读取 backend/.env。"""
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent  # backend/


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # DeepSeek / OpenAI 兼容网关
    deepseek_base_url: str = "https://api.deepseek.com/v1"
    deepseek_api_key: str = ""
    deepseek_model: str = "deepseek-flash"
    deepseek_vision_model: str = ""

    # 腾讯 MaaS 生图
    hy_image_url: str = "https://tokenhub.tencentmaas.com/v1/wand/hunyuan-image/v35-generation"
    hy_image_api_key: str = ""
    hy_image_model: str = "hy-image-v3.5-preview"

    # 腾讯 TokenHub 语音（tenlai TTS/ASR）
    tencent_voice_api_key: str = ""
    tencent_voice_base: str = "https://tokenhub.tencentmaas.com"
    tencent_tts_model: str = "tenlai-tts-v1.0"
    tencent_tts_voice_id: int = 402001
    tencent_asr_model: str = "tenlai-asr-v1.0"
    # ASR 需 TokenHub 能拉取录音：留空则自动用请求 Host（隧道公网地址）
    public_base_url: str = ""

    redis_url: str = "redis://127.0.0.1:6379/0"

    rss_sources: str = ""

    # 知天下每日定时生成配置（默认每天早上 9 点）
    news_history_days: int = 30
    news_feed_ttl_hours: int = 72
    news_image_retention_days: int = 14
    news_cron_retry_count: int = 3
    news_cron_retry_delay: int = 300
    news_timezone: str = "Asia/Shanghai"
    news_publish_hour: int = 9
    news_auto_schedule: bool = True

    static_dir: str = "static"
    data_dir: str = "app/data"

    @property
    def static_path(self) -> Path:
        return (BASE_DIR / self.static_dir).resolve()

    @property
    def data_path(self) -> Path:
        return (BASE_DIR / self.data_dir).resolve()

    @property
    def rss_list(self) -> list[str]:
        return [s.strip() for s in self.rss_sources.split(",") if s.strip()]


settings = Settings()

GRADES = ("一年级", "二年级", "三年级")
NEWS_CATEGORIES = ("科技", "自然", "艺术", "体育")
