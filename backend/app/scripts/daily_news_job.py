# -*- coding: utf-8 -*-
"""独立批处理入口：每日凌晨 04:00 由 Cron 容器执行，生成全年级共用四分类新闻。

用法：
  python -m app.scripts.daily_news_job
  python -m app.scripts.daily_news_job --force
  python -m app.scripts.daily_news_job --date 2026-12-06
"""
import argparse
import asyncio
import json
import logging
import sys
from datetime import date
from typing import List, Optional

from ..config import GRADES, settings
from ..deps import init_redis, rds
from ..services.news_pipeline import run_daily_news_job

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("kidspark.daily_news_job")


def _parse_grades(raw: Optional[str]) -> Optional[List[str]]:
    if not raw:
        return None
    picked = [g.strip() for g in raw.split(",") if g.strip()]
    invalid = [g for g in picked if g not in GRADES]
    if invalid:
        raise ValueError(f"非法年级参数：{invalid}，仅支持 {', '.join(GRADES)}")
    return picked


def _parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="知天下每日新闻定时生成任务（全年级共用一套内容）")
    parser.add_argument(
        "--force",
        action="store_true",
        help="忽略当日 Redis 任务锁，强制重新生成",
    )
    parser.add_argument(
        "--grades",
        type=str,
        default=None,
        help="兼容旧参数（当前一~三年级共用一套新闻，保留以兼容既有调用）",
    )
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="指定目标日期 YYYY-MM-DD，默认按配置时区的当天日期",
    )
    return parser.parse_args(argv)


async def _async_main(args: argparse.Namespace) -> int:
    grades = _parse_grades(args.grades)
    if args.date:
        date.fromisoformat(args.date)

    (settings.static_path / "news").mkdir(parents=True, exist_ok=True)
    init_redis()
    client = rds()
    try:
        await client.ping()
        summary = await run_daily_news_job(
            grades=grades,
            force=args.force,
            target_date=args.date,
        )
        logger.info("任务执行汇总：%s", json.dumps(summary, ensure_ascii=False))
        return 1 if summary.get("errors") else 0
    finally:
        await client.aclose()


def main(argv: Optional[List[str]] = None) -> int:
    try:
        args = _parse_args(argv)
        return asyncio.run(_async_main(args))
    except Exception as exc:  # noqa: BLE001
        logger.exception("daily_news_job 执行异常: %s", exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
