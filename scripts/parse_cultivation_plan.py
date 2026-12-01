"""
把《西南财经大学 2024 级本科专业人才培养方案》PDF 解析成可直接入库的 JSON。

为什么单独写一个离线脚本：
- 生产链路只依赖 PyPDF2，抽表格会得到「单元格粘连」的文本，学分构成表基本不可用；
- 这里用 pdfplumber 离线把表格还原成规整行，产出 JSON 用接口导入，
  运行时不需要 pdfplumber（它不在 requirements.txt 里）。

用法：
    python scripts/parse_cultivation_plan.py --pdf "C:/path/2024级培养方案.pdf" \
        --out data/generated --major 计算机科学与技术

产出：
    <out>/programs_2024.json               每份方案一条，doc_type=program / grade_years=2024
    <out>/credit_requirements_2024.json    专业 + 模块 → 要求学分
    <out>/program_courses_2024.json        课程设置明细（课程名/学分/性质/学期），供核对
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
from typing import Iterable

import pdfplumber

# 目录页在 PDF 的第 3-5 页，正文第 1 页 = PDF 第 7 页
TOC_PDF_PAGES = (3, 4, 5)
PAGE_OFFSET = 6

# 页眉形如「368计算机类专业人才培养方案」「2统计学院」，页脚是孤立的页码
_HEADER_RE = re.compile(r"^\d{1,3}(?=\S)")
_DOT_LEADER_RE = re.compile(r"^(.*?)\.{4,}(\d+)\s*$")
_CREDIT_TOTAL_RE = re.compile(r"毕业最低学分要求[:：]\s*([0-9.]+)\s*学分")


def _normalize_row(row: Iterable[str | None]) -> list[str]:
    return [re.sub(r"\s+", "", c or "") for c in row]


def load_pdf(path: str) -> list[dict]:
    """
    逐页取出「表格以外的正文」与表格本身

    为什么要按 bbox 剔掉表格区域：
    extract_text() 会把表格里的字符按阅读顺序摊平（「思政必修课 必修 17-19」这种），
    再叠加一份还原后的表格，同一份内容就出现两遍；而且摊平的表格文字会插进正文，
    让章节切分把后一章的表格算到前一章头上。剔掉后正文干净，表格单独按行还原。
    """
    pages: list[dict] = []
    with pdfplumber.open(path) as pdf:
        for idx, page in enumerate(pdf.pages, start=1):
            try:
                found = page.find_tables()
                bboxes = [t.bbox for t in found]
                tables = [t.extract() for t in found]
            except Exception:  # 个别页表格识别失败就退回纯文本
                bboxes, tables = [], []

            def outside(obj, bboxes=bboxes):
                cx = (obj["x0"] + obj["x1"]) / 2
                cy = (obj["top"] + obj["bottom"]) / 2
                return not any(
                    x0 <= cx <= x1 and top <= cy <= bottom for (x0, top, x1, bottom) in bboxes
                )

            try:
                text = (page.filter(outside).extract_text() or "") if bboxes else (page.extract_text() or "")
            except Exception:
                text = ""
            pages.append({"page": idx, "text": text, "tables": [t for t in tables if t]})
    return pages


def parse_toc(pages: list[dict]) -> list[tuple[str, int]]:
    """从目录页解析 (标题, 印刷页码)"""
    raw = "\n".join(pages[p - 1]["text"] for p in TOC_PDF_PAGES)
    lines = [ln.strip() for ln in raw.split("\n") if ln.strip()]

    merged: list[str] = []
    buf = ""
    for line in lines:
        buf += line
        if _DOT_LEADER_RE.match(line):
            merged.append(buf)
            buf = ""
    # 目录首条会把「目 录」标题粘进来，去掉
    if merged:
        merged[0] = re.sub(r"^\s*(?:\d+\s*)?目\s*录\s*", "", merged[0])

    entries: list[tuple[str, int]] = []
    for item in merged:
        m = _DOT_LEADER_RE.match(item)
        if not m:
            continue
        title = re.sub(r"^\d+", "", m.group(1)).strip()
        title = re.sub(r"^\s*目\s*录\s*", "", title).strip()
        title = title.replace(" ", "")
        if title:
            entries.append((title, int(m.group(2))))
    return entries


def clean_text(text: str, title: str) -> str:
    """去掉页眉（页码+标题）与孤立页脚页码"""
    out: list[str] = []
    for line in text.split("\n"):
        s = line.strip()
        if not s:
            continue
        if _HEADER_RE.match(s) and (title[:6] in s or len(s) <= 4):
            s = _HEADER_RE.sub("", s, count=1).strip()
            if not s:
                continue
        if len(s) <= 3 and s.isdigit():
            continue
        out.append(s)
    return "\n".join(out)


def table_to_md(table: list[list[str | None]]) -> str:
    """把表格还原成 markdown，单元格为空时保留占位以维持列对齐"""
    rows = [_normalize_row(r) for r in table]
    rows = [r for r in rows if any(r)]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(r) + " |" for r in rows]
    lines.insert(1, "|" + "---|" * width)
    return "\n".join(lines)


def _looks_like_course_table(table: list[list[str | None]]) -> bool:
    """
    课程设置表才有「课程代码」表头

    只用「课程代码」判据：前面几章的「培养目标×课程」矩阵表也有「课程名称」列，
    但它们没有课程代码，早期版本用「课程名称」判断，结果标题插到了矩阵图前面。
    """
    head = "".join(cell for row in table[:3] for cell in _normalize_row(row))
    return "课程代码" in head


def build_section(pages: list[dict], start: int, end: int, title: str) -> tuple[str, list[list[list[str]]]]:
    """拼出某份方案的正文；表格以 markdown 形式追加在所在页文本之后"""
    body: list[str] = []
    all_tables: list[list[list[str]]] = []
    course_heading_added = False
    for pno in range(start, end + 1):
        if pno - 1 >= len(pages):
            break
        page = pages[pno - 1]
        text = clean_text(page["text"], title)
        if text:
            body.append(text)
        for table in page["tables"]:
            md = table_to_md(table)
            if not md:
                continue
            # 「课程设置」在原文档里是表格上方的大标题，而整页被识别成表格后
            # 这个标题会被当作表格区域一起剔掉，所以这里主动补一个一级标题，
            # 否则几千字的课程表会挂在上一章（授予学位）名下
            if not course_heading_added and _looks_like_course_table(table):
                body.append("九、课程设置（教学计划表）")
                course_heading_added = True
            body.append(md)
            all_tables.append([_normalize_row(r) for r in table])
    return "\n".join(body), all_tables


def find_credit_total(text: str) -> float | None:
    m = _CREDIT_TOTAL_RE.search(text.replace("\n", ""))
    return float(m.group(1)) if m else None


def find_declared_totals(text: str) -> dict[str, float]:
    """
    找「计算机科学与技术153学分、人工智能152学分」这类逐专业声明

    单专业方案写成「毕业最低学分要求：165 学分」，多专业共用一份方案时
    逐专业列出，两种写法都要能读出来 —— 它是校验模块学分之和的唯一依据。
    """
    flat = text.replace("\n", "")
    idx = flat.rfind("毕业最低学分要求")
    window = flat[idx : idx + 200] if idx >= 0 else flat
    totals: dict[str, float] = {}
    for name, num in re.findall(r"([\u4e00-\u9fa5]{2,20}?)(\d{2,3})\s*学分", window):
        totals[name] = float(num)
    single = _CREDIT_TOTAL_RE.search(flat)
    if single and not totals:
        totals[""] = float(single.group(1))
    return totals


# 培养方案「模块及类别」→ 学生成绩单使用的三档模块
# 成绩单只分必修 / 专业选修 / 通识选修，这里做一次有据可查的归并
MODULE_MAP = {
    "思想政治与通识课程": {"必修": "必修", "选修": "通识选修"},
    "专业课程": {"必修": "必修", "选修": "专业选修"},
}


def extract_credit_stats(tables: list[list[list[str]]], majors: list[str]) -> dict[str, dict[str, float]]:
    """
    解析「学分统计」表：模块及类别 × 专业 → 必修/选修/合计

    表结构与列位（合并单元格导致大类只写在首行）：
        | 模块及类别 | 专业 | 必修门数 | 必修学分 | 选修学分 | 合计 | 占总学分比例 |
    这里按表头定位列，而不是「把行里的数字都抓出来」——否则会把「门数」当成学分。
    """
    stats: dict[str, dict[str, float]] = {}
    current_category = ""
    carry: dict[str, float] = {}

    for table in tables:
        col = _locate_credit_columns(table)
        if not col:
            continue
        for row in table:
            cells = _normalize_row(row)
            if len(cells) <= max(col.values()):
                continue
            category, major = cells[0], cells[1]
            if category and category != current_category:
                current_category = category
                carry = {}   # 换模块后不再沿用小计，避免串行
            if major not in majors:
                continue
            bucket = MODULE_MAP.get(current_category)
            if not bucket:
                continue

            # 合并单元格：同一模块下多专业的行，后面几行只写差异列，空列沿用上一行
            values: dict[str, float] = {}
            for key in ("required", "elective", "total"):
                val = _to_float(cells[col[key]])
                if val is None and key in carry:
                    val = carry[key]
                if val is not None:
                    carry[key] = val
                    values[key] = val
            total = values.get("total", 0.0)
            if total <= 0:
                continue
            required = values.get("required", 0.0)
            elective = values.get("elective")
            if elective is None:
                elective = max(total - required, 0.0)

            entry = stats.setdefault(major, {})
            if required:
                entry[bucket["必修"]] = entry.get(bucket["必修"], 0) + required
            if elective:
                entry[bucket["选修"]] = entry.get(bucket["选修"], 0) + elective
            entry["_total"] = entry.get("_total", 0) + total
    return stats


def _to_float(raw: str) -> float | None:
    return float(raw) if raw and re.fullmatch(r"\d+(\.\d+)?", raw) else None


def _locate_credit_columns(table: list[list[str | None]]) -> dict[str, int] | None:
    """在表头里找「门数 / 必修学分 / 选修学分 / 合计」的列号"""
    for idx, row in enumerate(table[:3]):
        cells = _normalize_row(row)
        joined = "".join(cells)
        if "门数" not in joined:
            continue
        # 二级表头：门数 | 学分 | 学分 | 合计
        try:
            count_col = next(i for i, c in enumerate(cells) if "门数" in c)
        except StopIteration:
            continue
        credit_cols = [i for i, c in enumerate(cells) if "学分" in c]
        if len(credit_cols) < 2:
            continue
        total_col = next((i for i, c in enumerate(cells) if "合计" in c), None)
        if total_col is None:
            # 合计列常落在下一列（表头为空但数据有值）
            total_col = credit_cols[-1] + 1
        return {
            "required": credit_cols[0],
            "elective": credit_cols[1],
            "total": total_col,
            "count": count_col,
        }
    return None


def _strip_english(cell: str) -> str:
    """
    去掉课程名后面跟着的英文译名，保留括号里的中文

    「数据结构（C语言）DataStructures(CLanguage)」→「数据结构（C语言）」
    「形势与政策（I-IV）CurrentSituation...」→「形势与政策（I-IV）」
    只把「连续 4 个以上字母」或「大写字母 + 小写词」当作英文译名的起点，
    避免把「C语言」里的 C 和罗马数字 I-IV 误判。
    """
    m = re.search(r"(?<=[\u4e00-\u9fa5）)])[A-Za-z]{4,}|(?<=[\u4e00-\u9fa5）)])[A-Z][a-z]{2,}", cell)
    name = cell[: m.start()] if m else cell
    name = re.sub(r"[（(]\s*[)）]", "", name).strip(" （）()、,，")
    return name


def extract_courses(tables: list[list[list[str]]]) -> list[dict]:
    """
    抽出「课程设置」里的课程行

    只认「课程代码 + 中文课程名 + 学分 + 课程性质」四件套都在的行，
    合计行、注释行、英文小标题都会被自然过滤掉。
    """
    courses: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for table in tables:
        for row in table:
            cells = _normalize_row(row)
            if len(cells) < 8:
                continue
            code = cells[0]
            if not re.fullmatch(r"[A-Z]{2,4}\d{3,4}", code):
                continue
            # 课程名中英混排，英文译名从「连续 4 个以上字母」或「大写+小写词」处开始
            name = _strip_english(cells[1])
            if not name:
                continue
            score_idx = next((i for i, c in enumerate(cells[2:], start=2) if re.fullmatch(r"\d+(\.\d+)?", c)), None)
            if score_idx is None:
                continue
            credits = float(cells[score_idx])
            nature = next((c for c in cells if "必修" in c or "限选" in c or "选修" in c), "")
            semester = next((c for c in reversed(cells) if re.fullmatch(r"\d+(-\d+)?", c)), "")
            key = (code, name)
            if key in seen:
                continue
            seen.add(key)
            courses.append(
                {
                    "code": code,
                    "name": name,
                    "credits": credits,
                    "nature": nature,
                    "semester": semester,
                }
            )
    return courses


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--out", default="data/generated")
    ap.add_argument("--major", action="append", default=[], help="要抽取的学分统计专业，可重复")
    ap.add_argument(
        "--only",
        action="append",
        default=[],
        help="只导出标题含该子串的方案，可重复；不填则全量导出",
    )
    args = ap.parse_args()

    pages = load_pdf(args.pdf)
    toc = parse_toc(pages)
    print(f"目录条目 {len(toc)}")

    programs: list[dict] = []
    for i, (title, printed) in enumerate(toc):
        start = printed + PAGE_OFFSET
        nxt_printed = toc[i + 1][1] if i + 1 < len(toc) else printed + 1
        end = max(start, nxt_printed + PAGE_OFFSET - 1)
        content, tables = build_section(pages, start, end, title)
        programs.append(
            {
                "title": title,
                "start_page": printed,
                "content": content,
                "tables": tables,
            }
        )

    os.makedirs(args.out, exist_ok=True)
    majors = args.major or []

    docs = []
    reqs: list[dict] = []
    course_rows: list[dict] = []
    for p in programs:
        if args.only and not any(k in p["title"] for k in args.only):
            continue
        total = find_credit_total(p["content"])
        declared = find_declared_totals(p["content"])
        docs.append(
            {
                "title": p["title"].replace("人才培养方案", "") + "人才培养方案（2024级）"
                if p["title"].endswith("人才培养方案")
                else p["title"] + "（2024级）",
                "doc_type": "program",
                "grade_years": "2024",
                "content": p["content"],
                "source_meta": {
                    "pdf_page_start": p["start_page"],
                    # 一份方案覆盖多个专业时，总学分不是一个数，交给学分要求表按专业记
                    "credit_total": total or (list(declared.values())[0] if len(declared) == 1 else None),
                },
            }
        )
        stats = extract_credit_stats(p["tables"], majors) if majors else {}
        for major, by_module in stats.items():
            accounted = by_module.pop("_total", 0.0)
            # 交叉校验：模块学分之和应等于「毕业最低学分要求」里声明的数字
            expect = declared.get(major)
            if expect and abs(accounted - expect) > 0.01:
                print(f"  ! {major}: 模块合计 {accounted} ≠ 声明 {expect}（{p['title']}）")
            for module, credits in by_module.items():
                reqs.append(
                    {
                        "major": major,
                        "grade_year": "2024",
                        "module": module,
                        "required_credits": credits,
                    }
                )
        courses = extract_courses(p["tables"])
        if courses:
            course_rows.append({"program": p["title"], "courses": courses})

    with io.open(os.path.join(args.out, "programs_2024.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(docs, f, ensure_ascii=False, indent=2)
    with io.open(os.path.join(args.out, "credit_requirements_2024.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(reqs, f, ensure_ascii=False, indent=2)
    with io.open(os.path.join(args.out, "program_courses_2024.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(course_rows, f, ensure_ascii=False, indent=2)

    print(f"方案 {len(docs)} 份 / 学分要求 {len(reqs)} 条 / 含课程的方案 {len(course_rows)} 份")
    print("总字数", sum(len(d["content"]) for d in docs))


if __name__ == "__main__":
    main()
