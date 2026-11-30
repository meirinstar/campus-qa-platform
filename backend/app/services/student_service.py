"""学业数据服务：学籍绑定、成绩导入、学分/绩点统计、结构化回答

设计原则（和 RAG 分支刻意相反）：
- 政策问答走检索 + LLM 生成，回答必须带条款引用
- 个人数据（成绩、学分、绩点）走数据库 + 模板表达，**不经过 LLM**
  理由：数字一旦让模型"复述"，就有被改写/编造的风险；而这类问题的答案本来就完全由
  结构化数据决定，模板比生成更准确、更快、更好测。
"""
import csv
import io
import json
import logging
import re
from typing import Any, Iterable

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.student import (
    MODULE_GENERAL_ELECTIVE,
    MODULE_MAJOR_ELECTIVE,
    MODULE_REQUIRED,
    MODULES,
    CourseRecord,
    CreditRequirement,
    StudentProfile,
)

logger = logging.getLogger(__name__)

PASS_SCORE = 60.0

# 常见课程简称：从问题里认出"高数"指的是《高等数学》
COURSE_ALIASES: dict[str, tuple[str, ...]] = {
    "高等数学": ("高数", "高等数学", "数分"),
    "线性代数": ("线代", "线性代数"),
    "概率论与数理统计": ("概率论", "概率统计", "概率"),
    "大学物理": ("大物", "大学物理"),
    "大学英语": ("大英", "大学英语", "英语"),
    "数据结构": ("数据结构", "数构"),
    "计算机组成原理": ("计算机组成原理", "计组"),
    "操作系统": ("操作系统", "OS"),
    "计算机网络": ("计算机网络", "计网"),
    "数据库原理": ("数据库原理", "数据库"),
    "编译原理": ("编译原理",),
    "软件工程": ("软件工程",),
}

# 等级制成绩 → 百分制（部分学校成绩单只给等级）
LEVEL_SCORES = {
    "优秀": 95.0,
    "良好": 85.0,
    "中等": 75.0,
    "及格": 65.0,
    "合格": 65.0,
    "不及格": 50.0,
    "不合格": 50.0,
    "缺考": 0.0,
    "缓考": 0.0,
}

# 百分制 → 4.0 绩点（常见的分段换算，学校不同可替换）
_GRADE_POINT_TABLE = (
    (90, 4.0),
    (85, 3.7),
    (82, 3.3),
    (78, 3.0),
    (75, 2.7),
    (72, 2.3),
    (68, 2.0),
    (64, 1.5),
    (60, 1.0),
)


class ProfileError(ValueError):
    """学籍绑定校验失败（API 层映射为 400/409）"""


# ============================================================
# 基础换算
# ============================================================

def score_to_grade_point(score: float) -> float:
    """百分制成绩换算绩点（4.0 制）"""
    if score is None:
        return 0.0
    try:
        score = float(score)
    except (TypeError, ValueError):
        return 0.0
    score = max(0.0, min(100.0, score))
    for threshold, point in _GRADE_POINT_TABLE:
        if score >= threshold:
            return point
    return 0.0


def parse_score(raw: Any) -> float:
    """把成绩字段转成百分制数字（兼容"优秀/良好"与空值）"""
    if raw is None:
        return 0.0
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    if not text:
        return 0.0
    if text in LEVEL_SCORES:
        return LEVEL_SCORES[text]
    match = re.search(r"\d+(?:\.\d+)?", text)
    return float(match.group()) if match else 0.0


def _is_true(raw: Any) -> bool:
    return str(raw).strip().lower() in ("1", "是", "true", "yes", "y", "重修")


# ============================================================
# 学籍绑定
# ============================================================

def validate_profile(student_no: str, major: str, grade_year: str) -> tuple[str, str, str]:
    """校验并规范化学籍信息，返回 (student_no, major, grade_year)"""
    student_no = (student_no or "").strip()
    major = (major or "").strip()
    grade_year = (grade_year or "").strip()

    if not re.fullmatch(r"\d{6,20}", student_no):
        raise ProfileError("学号应为 6–20 位数字")
    if not major or len(major) > 100:
        raise ProfileError("专业名称不能为空且不超过 100 字")
    if not re.fullmatch(r"(19|20)\d{2}", grade_year):
        raise ProfileError("入学年级应为 4 位年份，如 2024")
    return student_no, major, grade_year


async def get_profile(db: AsyncSession, user_id: str) -> StudentProfile | None:
    result = await db.execute(
        select(StudentProfile).where(StudentProfile.user_id == user_id)
    )
    return result.scalar_one_or_none()


async def bind_profile(
    db: AsyncSession,
    user_id: str,
    student_no: str,
    major: str,
    grade_year: str,
) -> StudentProfile:
    """绑定/更新学籍信息。已绑定则更新专业与年级，学号不可被他人占用。

    生产环境应通过学校统一身份认证校验学号归属；本项目没有对接教务系统，
    因此只做「学号唯一」这一条硬约束，并在 README 里明确这一边界。
    """
    student_no, major, grade_year = validate_profile(student_no, major, grade_year)

    occupied = await db.execute(
        select(StudentProfile).where(
            StudentProfile.student_no == student_no,
            StudentProfile.user_id != user_id,
        )
    )
    if occupied.scalar_one_or_none():
        raise ProfileError("该学号已被其他账号绑定，请联系教务处处理")

    profile = await get_profile(db, user_id)
    if profile:
        profile.student_no = student_no
        profile.major = major
        profile.grade_year = grade_year
    else:
        profile = StudentProfile(
            user_id=user_id,
            student_no=student_no,
            major=major,
            grade_year=grade_year,
        )
        db.add(profile)

    await db.flush()
    return profile


# ============================================================
# 成绩导入
# ============================================================

_FIELD_ALIASES = {
    "course_code": ("课程代码", "课程编号", "课号", "course_code", "code"),
    "course_name": ("课程名称", "课程名", "课程", "course_name", "course", "name"),
    "credits": ("学分", "credits", "credit"),
    "score": ("成绩", "分数", "score", "grade"),
    "semester": ("学期", "开课学期", "semester", "term"),
    "module": ("模块", "课程性质", "课程模块", "module", "type"),
    "is_retake": ("重修", "是否重修", "is_retake", "retake"),
}


def _normalize_row(row: dict) -> dict | None:
    """把一行（中文/英文键）规范成内部字段；缺课程名则丢弃"""
    lowered = {str(k).strip().lower(): v for k, v in row.items()}

    def pick(field: str):
        for alias in _FIELD_ALIASES[field]:
            if alias.lower() in lowered:
                return lowered[alias.lower()]
        return None

    course_name = pick("course_name")
    if not course_name or not str(course_name).strip():
        return None

    module = str(pick("module") or MODULE_REQUIRED).strip()
    if module not in MODULES:
        # 学校常用的"专业选修课/通识选修课"统一到本项目的三档
        if "通识" in module or "公选" in module:
            module = MODULE_GENERAL_ELECTIVE
        elif "选修" in module:
            module = MODULE_MAJOR_ELECTIVE
        else:
            module = MODULE_REQUIRED

    score = parse_score(pick("score"))
    try:
        credits = float(pick("credits") or 0)
    except (TypeError, ValueError):
        credits = 0.0

    return {
        "course_code": str(pick("course_code") or "").strip(),
        "course_name": str(course_name).strip(),
        "credits": credits,
        "score": score,
        "grade_point": score_to_grade_point(score),
        "module": module,
        "semester": str(pick("semester") or "").strip(),
        "is_retake": _is_true(pick("is_retake")),
    }


def parse_courses_file(filename: str, raw: bytes) -> list[dict]:
    """解析成绩文件（CSV / JSON），返回规范化后的行

    只做格式识别与字段映射，不做校验失败即整体拒绝：单行缺课程名就跳过，
    这样教务导出的脏数据不会让整批导入失败，导入结果里单独报 skip 数。
    """
    text = raw.decode("utf-8-sig", errors="replace")
    name = (filename or "").lower()

    rows: list[dict] = []
    if name.endswith(".json"):
        data = json.loads(text)
        if isinstance(data, dict):
            data = data.get("courses") or data.get("items") or []
        rows = [r for r in data if isinstance(r, dict)]
    else:
        reader = csv.DictReader(io.StringIO(text))
        rows = [dict(r) for r in reader]

    normalized = []
    for row in rows:
        item = _normalize_row(row)
        if item:
            normalized.append(item)
    return normalized


async def import_courses(
    db: AsyncSession, user_id: str, rows: Iterable[dict]
) -> dict:
    """导入成绩：按 (user_id, semester, course_name) 覆盖，避免重复导入堆行"""
    inserted = 0
    updated = 0
    total = 0

    for row in rows:
        total += 1
        result = await db.execute(
            select(CourseRecord).where(
                CourseRecord.user_id == user_id,
                CourseRecord.semester == row["semester"],
                CourseRecord.course_name == row["course_name"],
            )
        )
        record = result.scalar_one_or_none()
        if record:
            record.credits = row["credits"]
            record.score = row["score"]
            record.grade_point = row["grade_point"]
            record.module = row["module"]
            record.is_retake = row["is_retake"]
            if row["course_code"]:
                record.course_code = row["course_code"]
            updated += 1
        else:
            db.add(CourseRecord(user_id=user_id, **row))
            inserted += 1

    await db.flush()
    return {"total": total, "inserted": inserted, "updated": updated}


async def replace_courses(
    db: AsyncSession, user_id: str, rows: list[dict]
) -> dict:
    """整批替换（教务系统重新导出时用）：先清空再写入，保证与源数据一致"""
    await db.execute(delete(CourseRecord).where(CourseRecord.user_id == user_id))
    for row in rows:
        db.add(CourseRecord(user_id=user_id, **row))
    await db.flush()
    return {"total": len(rows), "inserted": len(rows), "updated": 0}


async def list_courses(db: AsyncSession, user_id: str) -> list[CourseRecord]:
    result = await db.execute(
        select(CourseRecord)
        .where(CourseRecord.user_id == user_id)
        .order_by(CourseRecord.semester, CourseRecord.course_name)
    )
    return list(result.scalars().all())


# ============================================================
# 学分 / 绩点统计
# ============================================================

def summarize_courses(
    courses: list[CourseRecord],
    requirements: list[CreditRequirement] | None = None,
    major: str = "",
    grade_year: str = "",
) -> dict:
    """按「每门课取最高一次成绩」汇总学分与绩点

    为什么按课程而不是按记录：
    - 重修会留下多条记录，按记录累加会把同一门课的学分算两遍
    - 刷分取最高分，与多数学校「取最好成绩」的口径一致
    """
    best: dict[str, CourseRecord] = {}
    for record in courses:
        key = record.course_name
        if key not in best or record.score > best[key].score:
            best[key] = record

    earned_credits = 0.0
    attempted_credits = 0.0
    weighted_points = 0.0
    by_module: dict[str, float] = {m: 0.0 for m in MODULES}
    failed: list[CourseRecord] = []

    for record in best.values():
        attempted_credits += record.credits
        if record.score >= PASS_SCORE:
            earned_credits += record.credits
            weighted_points += record.grade_point * record.credits
            by_module[record.module] = by_module.get(record.module, 0.0) + record.credits
        else:
            failed.append(record)

    gpa = weighted_points / earned_credits if earned_credits else 0.0

    required_by_module: dict[str, float] = {}
    for req in requirements or []:
        required_by_module[req.module] = (
            required_by_module.get(req.module, 0.0) + req.required_credits
        )
    required_total = sum(required_by_module.values()) if required_by_module else None

    return {
        "major": major,
        "grade_year": grade_year,
        "course_count": len(best),
        "earned_credits": round(earned_credits, 1),
        "attempted_credits": round(attempted_credits, 1),
        "gpa": round(gpa, 2),
        "by_module": {k: round(v, 1) for k, v in by_module.items() if v},
        "required_by_module": required_by_module,
        "required_total": required_total,
        "gap_credits": (
            round(required_total - earned_credits, 1) if required_total else None
        ),
        "failed_courses": [
            {
                "course_name": r.course_name,
                "score": r.score,
                "credits": r.credits,
                "semester": r.semester,
            }
            for r in failed
        ],
    }


async def get_summary(db: AsyncSession, user_id: str) -> dict:
    profile = await get_profile(db, user_id)
    if not profile:
        return {}

    courses = await list_courses(db, user_id)
    req_result = await db.execute(
        select(CreditRequirement).where(
            CreditRequirement.major == profile.major,
            CreditRequirement.grade_year == profile.grade_year,
        )
    )
    requirements = list(req_result.scalars().all())
    return summarize_courses(courses, requirements, profile.major, profile.grade_year)


# ============================================================
# 结构化回答（不经过 LLM）
# ============================================================

_CREDIT_WORDS = ("学分", "还差", "差多少", "毕业", "进度", "修满", "够不够")
_GPA_WORDS = ("绩点", "gpa", "平均分", "加权", "均分")
_FAILED_WORDS = ("挂", "不及格", "没过", "补考", "重修过")
_SCORE_WORDS = ("多少分", "考了", "成绩", "分数", "几分")


def _match_course(question: str, courses: list[CourseRecord]) -> CourseRecord | None:
    """从问题里认出具体课程（支持简称，如"高数"）"""
    names = {c.course_name for c in courses}
    for full, aliases in COURSE_ALIASES.items():
        if full not in names:
            continue
        if any(alias in question for alias in aliases):
            by_name = [c for c in courses if c.course_name == full]
            return max(by_name, key=lambda c: c.score) if by_name else None
    for name in names:
        if name in question:
            by_name = [c for c in courses if c.course_name == name]
            return max(by_name, key=lambda c: c.score) if by_name else None
    return None


def _fmt_credits(value: float) -> str:
    return f"{value:g}"


def build_answer(summary: dict, courses: list[CourseRecord], question: str) -> str:
    """把统计结果组织成一段话；只陈述数据里有的，不做推测"""
    if not courses:
        return (
            "你还没有成绩记录。如果刚绑定学号，可能是成绩还没导入，"
            "可以联系教务处确认，或在「我的学业」页面查看绑定信息。"
        )

    parts: list[str] = []

    course = _match_course(question, courses)
    if course and any(w in question for w in _SCORE_WORDS):
        status = "及格" if course.score >= PASS_SCORE else "未通过"
        parts.append(
            f"《{course.course_name}》成绩 {course.score:g} 分（{course.credits:g} 学分，"
            f"{course.grade_point:.1f} 绩点，{status}）"
            + (f"，{course.semester} 学期" if course.semester else "")
            + "。"
        )

    if any(w in question for w in _GPA_WORDS):
        gpa = summary["gpa"]
        line = f"当前加权平均绩点 {gpa:.2f}（已修 {_fmt_credits(summary['earned_credits'])} 学分）"
        if gpa >= 2.0:
            line += "，达到学士学位授予的 2.0 要求。"
        else:
            line += "，低于学士学位授予要求的 2.0，建议尽快规划重修。"
        parts.append(line)

    if any(w in question for w in _FAILED_WORDS):
        failed = summary["failed_courses"]
        if failed:
            names = "、".join(
                f"《{f['course_name']}》（{f['score']:g} 分）" for f in failed
            )
            parts.append(f"目前未通过的课程有 {len(failed)} 门：{names}。")
        else:
            parts.append("目前没有未通过的课程。")

    if any(w in question for w in _CREDIT_WORDS) or not parts:
        earned = summary["earned_credits"]
        required = summary["required_total"]
        if required:
            gap = summary["gap_credits"]
            text = f"你已修 {_fmt_credits(earned)} 学分，{summary['grade_year']} 级{summary['major']}培养方案要求 {_fmt_credits(required)} 学分，"
            text += (
                f"还差 {_fmt_credits(gap)} 学分。" if gap and gap > 0 else "已满足毕业学分要求。"
            )
            detail = []
            # 按模块的固定顺序输出（必修 → 专业选修 → 通识选修），不依赖数据库返回顺序
            for module in MODULES:
                if module not in summary["required_by_module"]:
                    continue
                need = summary["required_by_module"][module]
                have = summary["by_module"].get(module, 0.0)
                detail.append(f"{module} {_fmt_credits(have)}/{_fmt_credits(need)}")
            if detail:
                text += "分模块：" + "、".join(detail) + "。"
            parts.append(text)
        else:
            modules = "、".join(
                f"{m} {_fmt_credits(summary['by_module'][m])} 学分"
                for m in MODULES
                if m in summary["by_module"]
            )
            scope = (
                f"{summary['grade_year']} 级{summary['major']}"
                if summary.get("major") and summary.get("grade_year")
                else "你所在专业"
            )
            parts.append(
                f"你已修 {_fmt_credits(earned)} 学分（{modules}）。"
                f"培养方案里{scope}的学分要求还没维护，"
                "暂时无法给出差额，可以联系教务处确认。"
            )

    if not parts:
        parts.append(
            f"你已修 {_fmt_credits(summary['earned_credits'])} 学分，"
            f"加权平均绩点 {summary['gpa']:.2f}。"
        )

    return "".join(parts)


UNBOUND_HINT = (
    "我还不知道你的学号，没法查你的成绩和学分。"
    "请先在「我的学业」页面绑定学号、专业和入学年级（或联系教务处绑定），绑好后再问我一次。"
)


async def answer_personal_question(
    db: AsyncSession, user_id: str, question: str
) -> tuple[str, bool]:
    """回答个人数据类问题

    Returns:
        (回答文本, 是否已绑定学号)
    """
    profile = await get_profile(db, user_id)
    if not profile:
        return UNBOUND_HINT, False

    courses = await list_courses(db, user_id)
    req_result = await db.execute(
        select(CreditRequirement).where(
            CreditRequirement.major == profile.major,
            CreditRequirement.grade_year == profile.grade_year,
        )
    )
    requirements = list(req_result.scalars().all())
    summary = summarize_courses(courses, requirements, profile.major, profile.grade_year)
    return build_answer(summary, courses, question), True
