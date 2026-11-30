"""学业数据 API

两组接口，权限边界清晰：
- `/students/me/*`      学生自助：绑定学号、看自己的成绩与学分，只能操作自己
- `/admin/students/*`   教务（admin / teacher）：代绑定、导入成绩、维护学分要求

为什么成绩不由学生自己上传：
成绩是学校出具的凭证，学生能改就意味着「我的绩点」不可信。自助接口只允许读，
写入一律走教务侧，这也是个人数据链路能成立的前提。
"""
import json
import logging

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_staff_user
from app.core.database import get_db
from app.models.student import (
    MODULES,
    CourseRecord,
    CreditRequirement,
    StudentProfile,
)
from app.models.user import User
from app.services import auth_service, student_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/students", tags=["我的学业"])
admin_router = APIRouter(prefix="/admin/students", tags=["教务-学业数据"])
requirement_router = APIRouter(prefix="/admin/credit-requirements", tags=["教务-学分要求"])


# ============================================================
# Schemas
# ============================================================

class ProfileRequest(BaseModel):
    student_no: str = Field(..., description="学号，6–20 位数字")
    major: str = Field(..., description="专业名称")
    grade_year: str = Field(..., description="入学年级，如 2024")


class ProfileResponse(BaseModel):
    bound: bool
    student_no: str = ""
    major: str = ""
    grade_year: str = ""


class CourseItem(BaseModel):
    id: str
    course_code: str
    course_name: str
    credits: float
    score: float
    grade_point: float
    module: str
    semester: str
    is_retake: bool


class SummaryResponse(BaseModel):
    bound: bool
    major: str = ""
    grade_year: str = ""
    course_count: int = 0
    earned_credits: float = 0
    attempted_credits: float = 0
    gpa: float = 0
    by_module: dict[str, float] = {}
    required_by_module: dict[str, float] = {}
    required_total: float | None = None
    gap_credits: float | None = None
    failed_courses: list[dict] = []


class ImportResult(BaseModel):
    total: int
    inserted: int
    updated: int
    student_no: str = ""


class RequirementItem(BaseModel):
    major: str
    grade_year: str
    module: str
    required_credits: float
    note: str = ""


# ============================================================
# 学生自助
# ============================================================

def _profile_response(profile: StudentProfile | None) -> ProfileResponse:
    if not profile:
        return ProfileResponse(bound=False)
    return ProfileResponse(
        bound=True,
        student_no=profile.student_no,
        major=profile.major,
        grade_year=profile.grade_year,
    )


@router.get("/me/profile", response_model=ProfileResponse)
async def get_my_profile(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """查看自己的学籍绑定状态"""
    profile = await student_service.get_profile(db, user.id)
    return _profile_response(profile)


@router.put("/me/profile", response_model=ProfileResponse)
async def bind_my_profile(
    req: ProfileRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """绑定/更新自己的学号

    生产环境应改为对接学校统一身份认证校验学号归属；本地演示只保证学号唯一。
    """
    try:
        profile = await student_service.bind_profile(
            db, user.id, req.student_no, req.major, req.grade_year
        )
    except student_service.ProfileError as e:
        status = 409 if "已被" in str(e) else 400
        raise HTTPException(status_code=status, detail=str(e))
    return _profile_response(profile)


@router.get("/me/courses", response_model=list[CourseItem])
async def list_my_courses(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """我的成绩记录"""
    courses = await student_service.list_courses(db, user.id)
    return [
        CourseItem(
            id=c.id,
            course_code=c.course_code,
            course_name=c.course_name,
            credits=c.credits,
            score=c.score,
            grade_point=c.grade_point,
            module=c.module,
            semester=c.semester,
            is_retake=c.is_retake,
        )
        for c in courses
    ]


@router.get("/me/credits", response_model=SummaryResponse)
async def get_my_credits(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """学分与绩点汇总（没绑定时返回 bound=false，不返 404）"""
    summary = await student_service.get_summary(db, user.id)
    if not summary:
        return SummaryResponse(bound=False)
    return SummaryResponse(bound=True, **summary)


# ============================================================
# 教务侧：代绑定 + 成绩导入
# ============================================================

async def _require_user(db: AsyncSession, user_id: str):
    target = await auth_service.get_user_by_id(db, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="用户不存在")
    return target


def _import_result(result: dict, student_no: str = "") -> ImportResult:
    return ImportResult(
        total=result["total"],
        inserted=result["inserted"],
        updated=result["updated"],
        student_no=student_no,
    )


@admin_router.put("/{user_id}/profile", response_model=ProfileResponse)
async def bind_student_profile(
    user_id: str,
    req: ProfileRequest,
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """教务人员代学生绑定学籍信息"""
    await _require_user(db, user_id)
    try:
        profile = await student_service.bind_profile(
            db, user_id, req.student_no, req.major, req.grade_year
        )
    except student_service.ProfileError as e:
        status = 409 if "已被" in str(e) else 400
        raise HTTPException(status_code=status, detail=str(e))
    return _profile_response(profile)


@admin_router.post("/{user_id}/courses/import", response_model=ImportResult)
async def import_courses(
    user_id: str,
    file: UploadFile = File(..., description="CSV 或 JSON 成绩文件"),
    replace: bool = False,
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """导入成绩（CSV / JSON）

    - 默认按 (学期, 课程名) 覆盖更新，可反复导入同一份文件
    - `replace=true` 先清空该学生的成绩再写入，用于教务系统整表导出
    """
    target = await _require_user(db, user_id)
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="文件为空")

    try:
        rows = student_service.parse_courses_file(file.filename or "", raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise HTTPException(status_code=400, detail=f"文件解析失败: {e}")

    if not rows:
        raise HTTPException(status_code=400, detail="没有解析到有效成绩行（至少需要课程名称）")

    if replace:
        result = await student_service.replace_courses(db, user_id, rows)
    else:
        result = await student_service.import_courses(db, user_id, rows)

    profile = await student_service.get_profile(db, user_id)
    logger.info(
        f"成绩导入 user={target.username} rows={result['total']} "
        f"inserted={result['inserted']} updated={result['updated']} replace={replace}"
    )
    return _import_result(result, profile.student_no if profile else "")


@admin_router.get("/{user_id}/summary", response_model=SummaryResponse)
async def get_student_summary(
    user_id: str,
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """教务查看某学生的学分/绩点汇总"""
    await _require_user(db, user_id)
    summary = await student_service.get_summary(db, user_id)
    if not summary:
        return SummaryResponse(bound=False)
    return SummaryResponse(bound=True, **summary)


@admin_router.delete("/{user_id}/courses")
async def clear_courses(
    user_id: str,
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """清空某学生的成绩（导入出错时用，避免脏数据影响统计）"""
    await _require_user(db, user_id)
    await db.execute(delete(CourseRecord).where(CourseRecord.user_id == user_id))
    return {"deleted": True}


# ============================================================
# 教务侧：学分要求维护
# ============================================================

def _validate_requirement(item: dict) -> dict:
    major = str(item.get("major") or item.get("专业") or "").strip()
    grade_year = str(item.get("grade_year") or item.get("年级") or "").strip()
    module = str(item.get("module") or item.get("模块") or "").strip()
    if not major:
        raise HTTPException(status_code=400, detail="缺少 major（专业）")
    if not grade_year:
        raise HTTPException(status_code=400, detail="缺少 grade_year（年级）")
    if module not in MODULES:
        raise HTTPException(
            status_code=400,
            detail=f"未知模块: {module}（可选：{'、'.join(MODULES)}）",
        )
    try:
        credits = float(item.get("required_credits") or item.get("学分") or 0)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"{major} {module} 的 required_credits 不是数字")
    return {
        "major": major,
        "grade_year": grade_year,
        "module": module,
        "required_credits": credits,
        "note": str(item.get("note") or ""),
    }


@requirement_router.post("/import")
async def import_requirements(
    file: UploadFile = File(..., description="JSON 数组：[{major, grade_year, module, required_credits}]"),
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """导入培养方案的学分要求（按 专业+年级+模块 覆盖）"""
    raw = await file.read()
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise HTTPException(status_code=400, detail=f"JSON 解析失败: {e}")

    if isinstance(data, dict):
        data = data.get("requirements") or data.get("items") or []
    if not isinstance(data, list) or not data:
        raise HTTPException(status_code=400, detail="需要一个非空的 JSON 数组")

    saved = 0
    for item in data:
        if not isinstance(item, dict):
            continue
        fields = _validate_requirement(item)
        result = await db.execute(
            select(CreditRequirement).where(
                CreditRequirement.major == fields["major"],
                CreditRequirement.grade_year == fields["grade_year"],
                CreditRequirement.module == fields["module"],
            )
        )
        existing = result.scalar_one_or_none()
        if existing:
            existing.required_credits = fields["required_credits"]
            existing.note = fields["note"]
        else:
            db.add(CreditRequirement(**fields))
        saved += 1

    return {"saved": saved}


@requirement_router.get("", response_model=list[RequirementItem])
async def list_requirements(
    major: str | None = None,
    grade_year: str | None = None,
    staff: User = Depends(get_staff_user),
    db: AsyncSession = Depends(get_db),
):
    """查看已维护的学分要求"""
    stmt = select(CreditRequirement)
    if major:
        stmt = stmt.where(CreditRequirement.major == major)
    if grade_year:
        stmt = stmt.where(CreditRequirement.grade_year == grade_year)
    result = await db.execute(stmt.order_by(CreditRequirement.major, CreditRequirement.module))
    return [
        RequirementItem(
            major=r.major,
            grade_year=r.grade_year,
            module=r.module,
            required_credits=r.required_credits,
            note=r.note,
        )
        for r in result.scalars().all()
    ]
