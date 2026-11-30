"""data_query 分支测试：意图判定 + 流式回答（不经过 LLM）"""
import io

import pytest

from app.rag.graph import run_rag
from app.rag.router import Intent, rule_based_route

PROFILE = {"student_no": "2024010199", "major": "计算机科学与技术", "grade_year": "2024"}
COURSES_CSV = (
    "课程名称,学分,成绩,学期,模块\n"
    "高等数学,6,78,2024-2025-1,必修\n"
    "数据结构,4,85,2024-2025-1,必修\n"
)


class TestQueryIntent:
    @pytest.mark.parametrize(
        "question",
        [
            "我还差多少学分",
            "我的绩点是多少",
            "我高数考了多少分",
            "我挂了几门",
            "绩点够 2.0 吗",
        ],
    )
    def test_personal_questions_route_to_query(self, question):
        assert rule_based_route(question) is Intent.QUERY

    @pytest.mark.parametrize(
        "question",
        [
            "重修怎么报名",
            "我挂科了怎么办",
            "毕业需要多少学分",
            "我的成绩单怎么开",
        ],
    )
    def test_policy_questions_stay_on_search(self, question):
        """带「怎么/怎么办」的是政策咨询，不能被个人数据分支截走"""
        assert rule_based_route(question) is Intent.SEARCH


async def _prepare_student(client, auth_headers, admin_headers) -> dict:
    await client.put("/api/v1/students/me/profile", json=PROFILE, headers=auth_headers)
    me = (await client.get("/api/v1/auth/me", headers=auth_headers)).json()
    await client.post(
        f"/api/v1/admin/students/{me['id']}/courses/import",
        files={"file": ("c.csv", io.BytesIO(COURSES_CSV.encode("utf-8")), "text/csv")},
        headers=admin_headers,
    )
    return me


async def _collect(question: str, user_id: str) -> tuple[str, list[dict]]:
    events = [e async for e in run_rag(question, user_id=user_id)]
    text = "".join(e.get("content", "") for e in events if e["type"] == "token")
    return text, events


class TestPersonalAnswer:
    async def test_bound_student_gets_credits_answer(
        self, client, auth_headers, admin_headers
    ):
        me = await _prepare_student(client, auth_headers, admin_headers)
        text, events = await _collect("我还差多少学分", me["id"])

        assert "已修 10 学分" in text
        # 个人数据不产生引用事件
        assert not [e for e in events if e["type"] == "citation"]

    async def test_course_score_question(self, client, auth_headers, admin_headers):
        me = await _prepare_student(client, auth_headers, admin_headers)
        text, _ = await _collect("我高数考了多少分", me["id"])
        assert "《高等数学》" in text and "78 分" in text

    async def test_unbound_gives_hint_not_fabrication(self, client, auth_headers):
        me = (await client.get("/api/v1/auth/me", headers=auth_headers)).json()
        text, events = await _collect("我的绩点是多少", me["id"])

        assert "绑定学号" in text
        assert any(e["type"] == "notice" for e in events)
