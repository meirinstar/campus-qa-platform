"""用户表（三角色 RBAC）"""
import uuid
from datetime import datetime
from sqlalchemy import String, DateTime, func
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


# 角色常量 —— 全项目唯一来源，避免各处硬编码字符串
ROLE_ADMIN = "admin"      # 管理员：用户管理 + 知识库管理
ROLE_TEACHER = "teacher"  # 教务/教师：知识库维护，不能改用户角色
ROLE_STUDENT = "student"  # 学生：只能问答

ROLES = (ROLE_ADMIN, ROLE_TEACHER, ROLE_STUDENT)
ROLE_LABELS = {
    ROLE_ADMIN: "管理员",
    ROLE_TEACHER: "教务人员",
    ROLE_STUDENT: "学生",
}


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    username: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False, index=True
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(
        String(20), default=ROLE_STUDENT, nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now()
    )

    sessions: Mapped[list["Session"]] = relationship(
        "Session", back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def is_admin(self) -> bool:
        """兼容旧接口与 token 字段：role == admin 即为管理员"""
        return self.role == ROLE_ADMIN

    @property
    def can_manage_knowledge(self) -> bool:
        """知识库维护权限：管理员 + 教务人员"""
        return self.role in (ROLE_ADMIN, ROLE_TEACHER)
