# -*- coding: utf-8 -*-
"""诗意园数据构建脚本。

用法（在 backend/ 目录下）：
    uv run python -m app.scripts.build_poetry_bank            # 解析古诗 + 校验数据完整性
    uv run python -m app.scripts.build_poetry_bank --llm      # 调 DeepSeek 重新生成朗读稿与题库（覆盖现有）

职责：
1. 解析 data/source/gushi.txt -> data/poems.json（45 首，按年级分组）
2. 为每首诗在 data/poem_scenes/{poemId}/ 建立场景图文件夹（图片未放入时运行时用占位图兜底）
3. 校验 data/narrations.json（每首诗的场景解说 + 完整朗读稿）与 data/quiz_bank.json（每首诗 10 关）完整性
"""
import json
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent / "data"
SOURCE = BASE / "source" / "gushi.txt"
GRADE_IDS = {
    "yong_e": "咏鹅", "jiang_nan": "江南", "hua": "画", "min_nong_2": "悯农（其二）",
    "gu_lang_yue_xing": "古朗月行（节选）", "feng": "风", "chun_xiao": "春晓",
    "zeng_wang_lun": "赠汪伦", "jing_ye_si": "静夜思", "xun_yin_zhe_bu_yu": "寻隐者不遇",
    "chi_shang": "池上", "xiao_chi": "小池", "hua_ji": "画鸡",
    "mei_hua": "梅花", "xiao_er_chui_diao": "小儿垂钓", "deng_guan_que_lou": "登鹳雀楼",
    "wang_lu_shan_pu_bu": "望庐山瀑布", "jiang_xue": "江雪", "ye_su_shan_si": "夜宿山寺",
    "chi_le_ge": "敕勒歌", "cun_ju": "村居", "yong_liu": "咏柳",
    "fu_de_gu_yuan_cao": "赋得古原草送别（节选）", "xiao_chu_jing_ci": "晓出净慈寺送林子方",
    "min_nong_1": "悯农（其一）", "zhou_ye_shu_suo_jian": "舟夜书所见",
    "suo_jian": "所见", "shan_xing": "山行", "zeng_liu_jing_wen": "赠刘景文",
    "ye_shu_suo_jian": "夜书所见", "wang_tian_men_shan": "望天门山",
    "yin_hu_shang_chu_qing_hou_yu": "饮湖上初晴后雨", "wang_dong_ting": "望洞庭",
    "zao_fa_bai_di_cheng": "早发白帝城", "cai_lian_qu": "采莲曲",
    "hui_chong_chun_jiang": "惠崇春江晚景",
    "san_qu_dao_zhong": "三衢道中", "yi_jiang_nan": "忆江南", "yuan_ri": "元日",
    "qing_ming": "清明", "jiu_yue_jiu_ri": "九月九日忆山东兄弟",
    "chu_zhou_xi_jian": "滁州西涧", "da_lin_si_tao_hua": "大林寺桃花",
}
# 同名诗（两首《绝句》）按年级区分
DUP_MAP = {("二年级", "绝句"): "jue_ju_huang_li", ("三年级", "绝句"): "jue_ju_chi_ri"}
TITLE_TO_ID = {v: k for k, v in GRADE_IDS.items()}
HEADER = re.compile(r"^(\d+)\.\s*《(.+?)》\s*(\S+?)（(.+?)\s*·\s*(上册|下册)）")
GRADE_LINE = re.compile(r"^([一二三]年级)（\d+\s*首）")
VERSE_LINE = re.compile(r"^\s{2,}(.+?)\s*$")


def parse_gushi() -> list[dict]:
    poems, grade = [], None
    for raw in SOURCE.read_text(encoding="utf-8-sig").splitlines():
        m = GRADE_LINE.match(raw.strip())
        if m:
            grade = m.group(1)
            continue
        m = HEADER.match(raw.strip())
        if m:
            poems.append({"title": m.group(2), "author": m.group(3),
                          "dynasty": m.group(4), "volume": m.group(5),
                          "grade": grade, "lines": []})
            continue
        m = VERSE_LINE.match(raw)
        if m and poems and raw.strip():
            poems[-1]["lines"].append(m.group(1))
    for p in poems:
        pid = TITLE_TO_ID.get(p["title"]) or DUP_MAP.get((p["grade"], p["title"]))
        if not pid:
            raise SystemExit(f"未映射 poemId：{p['title']}，请更新 GRADE_IDS")
        p["poemId"] = pid
    return poems


def make_scene_dirs(poems: list[dict]) -> None:
    for p in poems:
        d = BASE / "poem_scenes" / p["poemId"]
        d.mkdir(parents=True, exist_ok=True)


def validate(poems: list[dict]) -> list[str]:
    problems = []
    ids = {p["poemId"] for p in poems}
    narr = json.loads((BASE / "narrations.json").read_text(encoding="utf-8"))
    quiz = json.loads((BASE / "quiz_bank.json").read_text(encoding="utf-8"))
    for pid in ids:
        if pid not in narr:
            problems.append(f"narrations.json 缺 {pid}")
        elif not narr[pid].get("script") or not narr[pid].get("scenes"):
            problems.append(f"narrations.json {pid} 内容不完整")
        if pid not in quiz:
            problems.append(f"quiz_bank.json 缺 {pid}")
            continue
        levels = quiz[pid]
        if [q["level"] for q in levels] != list(range(1, 11)):
            problems.append(f"quiz_bank.json {pid} 关卡数/顺序不是 1..10")
        for q in levels:
            if len(q["opts"]) != 3 or q["answer"] not in (0, 1, 2):
                problems.append(f"quiz_bank.json {pid} 第{q['level']}关选项非法")
    extra = (set(narr) | set(quiz)) - ids
    if extra:
        problems.append(f"数据中存在多余诗目：{sorted(extra)}")
    return problems


def main() -> None:
    poems = parse_gushi()
    if len(poems) != 45:
        raise SystemExit(f"解析出 {len(poems)} 首，预期 45 首，请检查源文件")
    (BASE / "poems.json").write_text(
        json.dumps(poems, ensure_ascii=False, indent=2), encoding="utf-8")
    # poems.json 里补上两首《绝句》的区分副题
    poems_out = json.loads((BASE / "poems.json").read_text(encoding="utf-8"))
    display = {"jue_ju_huang_li": "绝句（两个黄鹂）", "jue_ju_chi_ri": "绝句（迟日）"}
    for p in poems_out:
        if p["title"] == "绝句" and p["poemId"] in display:
            p["displayTitle"] = display[p["poemId"]]
    (BASE / "poems.json").write_text(
        json.dumps(poems_out, ensure_ascii=False, indent=2), encoding="utf-8")
    make_scene_dirs(poems)
    problems = validate(poems)
    by_grade: dict[str, int] = {}
    for p in poems:
        by_grade[p["grade"]] = by_grade.get(p["grade"], 0) + 1
    print(f"poems.json OK：共 {len(poems)} 首 {by_grade}")
    print(f"poem_scenes/ 目录就绪（{len(poems)} 个文件夹，等待放入场景图）")
    if problems:
        print("发现数据问题：")
        print("\n".join(problems))
        sys.exit(1)
    print("narrations.json / quiz_bank.json 完整性校验通过（45 首 × 10 关）")


if __name__ == "__main__":
    main()
