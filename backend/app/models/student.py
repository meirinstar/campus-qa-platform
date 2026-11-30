"""学业数据表：学籍绑定、成绩记录、学分要求

为什么单独建表而不是往 users 上加列：
- 学籍信息（学号/专业/年级）只对 student 角色有意义，admin/teacher 不需要
- 成绩是 1:N 的明细数据，塞进用户表会变成宽表
- 教务处导入成绩时，按 user_id 覆盖写入，互不影响
"""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


# 课程模块 —— 与培养方案的学分构成对应（必修 / 专业选修 / 通识选修）
MODULE_REQUIRED = "必修"
MODULE_MAJOR_ELECTIVE = "专业选修"
MODULE_GENERAL_ELECTIVE = "通识选修"
MODULES = (MODULE_REQUIRED, MODULE_MAJOR_ELECTIVE, MODULE_GENERAL_ELECTIVE)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class StudentProfile(Base):
    """学籍绑定：一名学生一条，user_id 作主键"""

    __tablename__ = "student_profiles"

    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        primary_key=True,
    )
    student_no: Mapped[str] = mapped_column(
        String(32), unique=True, nullable=False, index=True
    )
    major: Mapped[str] = mapped_column(String(100), nullable=False)
    grade_year: Mapped[str] = mapped_column(
        String(4), nullable=False, index=True
    )  # 入学年级，如 "2024"
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=_now, onupdate=_now
    )


class CourseRecord(Base):
    """单门课程的成绩记录

    (user_id, semester, course_name) 唯一：重复导入同一学期成绩时做更新而不是堆重复行。
    重修会单独占一行（semester 不同，或 is_retake=True 且学期相同则覆盖为最新一次）。
    """

    __tablename__ = "course_records"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "semester", "course_name", name="uq_course_user_term_name"
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    user_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    course_code: Mapped[str] = mapped_column(String(32), default="")
    course_name: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    credits: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    grade_point: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    module: Mapped[str] = mapped_column(
        String(20), default=MODULE_REQUIRED, nullable=False
    )
    semester: Mapped[str] = mapped_column(
        String(20), default="", nullable=False
    )  # "2024-2025-1"
    is_retake: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)


class CreditRequirement(Base):
    """毕业学分要求（按专业 + 年级 + 模块）

    培养方案里的「总学分 165，其中必修 115、通识 20、专业选修 30」落到这张表。
    没有维护对应年级时，服务层会退回按模块汇总、只报已修学分，不虚构要求。
    """

    __tablename__ = "credit_requirements"
    __table_args__ = (
        UniqueConstraint(
            "major", "grade_year", "module", name="uq_requirement_major_year_module"
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    major: Mapped[str] = mapped_column(String(100), nullable=False, index=True)
    grade_year: Mapped[str] = mapped_column(String(4), nullable=False, index=True)
    module: Mapped[str] = mapped_column(String(20), nullable=False)
    required_credits: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
