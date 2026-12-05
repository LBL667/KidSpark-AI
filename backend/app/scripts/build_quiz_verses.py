# -*- coding: utf-8 -*-
"""为诗词闯关题库生成每关对应的诗句（quiz_verses.json）。

用法（在 backend/ 目录下）：
    uv run python -m app.scripts.build_quiz_verses

策略：
1. 启发式：从题干中的引号片段（「」/“”/‘’/'）在诗句里找包含它的原句；
2. 兜底：调用 DeepSeek 为该诗缺失的关卡批量选出对应原句（并发 4）。
"""
import asyncio
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from app.config import settings  # noqa: E402
from app.services.llm import chat_json  # noqa: E402

BASE = settings.data_path
QUOTE = re.compile(r"[「『]([^」』]{2,})[」』]|[“\"]([^”\"]{2,})[”\"]|'([^']{2,})'")

VERSE_SYSTEM = (
    "你是古诗题库编辑。给定一首诗的全文和若干道闯关题目，为每道题选出它考查或对应"
    "的诗句：必须是诗中原句（保留原标点，一句一行）；若题目考查全诗主旨，给出最能"
    "概括主旨的一句。只输出 JSON：{\"verses\":[{\"level\":关卡号,\"verse\":\"原句\"}]}。"
)


def heuristic(lines, q: str) -> str | None:
    for m in QUOTE.finditer(q):
        frag = (m.group(1) or m.group(2) or m.group(3) or "").strip("，。？！、")
        if len(frag) < 2:
            continue
        for line in lines:
            core = line.replace("，", "").replace("。", "").replace("？", "") \
                       .replace("！", "").replace("、", "")
            if frag in core or frag in line:
                return line
    return None


async def main() -> None:
    poems = json.loads((BASE / "poems.json").read_text(encoding="utf-8"))
    quiz = json.loads((BASE / "quiz_bank.json").read_text(encoding="utf-8"))
    out_path = BASE / "quiz_verses.json"
    verses: dict = {}
    if out_path.exists():
        verses = json.loads(out_path.read_text(encoding="utf-8"))

    sem = asyncio.Semaphore(4)
    done = {"n": 0}

    async def one(p: dict) -> None:
        pid = p["poemId"]
        lines = p["lines"]
        result: dict[str, str] = {}
        for q in quiz.get(pid, []):
            v = heuristic(lines, q["q"])
            if v:
                result[str(q["level"])] = v
        missing = [q for q in quiz.get(pid, [])
                   if str(q["level"]) not in result]
        if missing:
            listing = "\n".join(f"- 第{q['level']}关：{q['q']}" for q in missing)
            full_text = "\n".join(lines)
            async with sem:
                try:
                    data = await chat_json(
                        [{"role": "system", "content": VERSE_SYSTEM},
                         {"role": "user", "content":
                          f"《{p['title']}》{p['dynasty']}·{p['author']}\n{full_text}\n\n题目：\n{listing}"}],
                        deep_think=False)
                    for item in data.get("verses", []):
                        lv = str(item.get("level"))
                        v = str(item.get("verse") or "").strip()
                        if lv and v:
                            result[lv] = v
                except Exception as exc:  # noqa: BLE001
                    print(f"  ! {pid} LLM 失败: {exc}")
        verses[pid] = [{"level": int(k), "verse": v}
                       for k, v in sorted(result.items(), key=lambda x: int(x[0]))]
        done["n"] += 1
        print(f"[{done['n']}/45] {pid}: {len(result)}/10 关有诗句", flush=True)

    await asyncio.gather(*[one(p) for p in poems])
    out_path.write_text(json.dumps(verses, ensure_ascii=False, indent=1),
                        encoding="utf-8")
    total = sum(len(v) for v in verses.values())
    print(f"已保存 {out_path}（共 {total} 关有对应诗句）")


if __name__ == "__main__":
    asyncio.run(main())
