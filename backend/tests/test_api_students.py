"""学业数据接口测试：绑定、成绩导入、学分汇总、权限隔离"""
import io
import json

import pytest

PROFILE = {"student_no": "2024010101", "major": "计算机科学与技术", "grade_year": "2024"}

COURSES_CSV = (
    "课程代码,课程名称,学分,成绩,学期,模块,重修\n"
    "MATH101,高等数学,6,78,2024-2025-1,必修,否\n"
    "CS101,数据结构,4,85,2024-2025-1,必修,否\n"
)


async def _register_and_login(client, username: str) -> dict:
    await client.post(
        "/api/v1/auth/register", json={"username": username, "password": "pass123456"}
    )
    resp = await client.post(
        "/api/v1/auth/login", json={"username": username, "password": "pass123456"}
    )
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


async def _me(client, headers) -> dict:
    return (await client.get("/api/v1/auth/me", headers=headers)).json()


class TestMyProfile:
    async def test_unbound_profile(self, client, auth_headers):
        resp = await client.get("/api/v1/students/me/profile", headers=auth_headers)
        assert resp.status_code == 200
        assert resp.json()["bound"] is False

    async def test_bind_profile(self, client, auth_headers):
        resp = await client.put(
            "/api/v1/students/me/profile", json=PROFILE, headers=auth_headers
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["bound"] is True
        assert data["student_no"] == PROFILE["student_no"]

        # 再次获取应保持一致
        again = await client.get("/api/v1/students/me/profile", headers=auth_headers)
        assert again.json()["major"] == "计算机科学与技术"

    async def test_bind_rejects_bad_student_no(self, client, auth_headers):
        bad = {**PROFILE, "student_no": "abc123"}
        resp = await client.put(
            "/api/v1/students/me/profile", json=bad, headers=auth_headers
        )
        assert resp.status_code == 400
        assert "学号" in resp.json()["detail"]

    async def test_bind_rejects_bad_grade_year(self, client, auth_headers):
        bad = {**PROFILE, "grade_year": "24"}
        resp = await client.put(
            "/api/v1/students/me/profile", json=bad, headers=auth_headers
        )
        assert resp.status_code == 400

    async def test_student_no_cannot_be_taken(self, client, auth_headers):
        """学号已被别的账号绑定 → 409"""
        await client.put("/api/v1/students/me/profile", json=PROFILE, headers=auth_headers)

        other = await _register_and_login(client, "other")
        resp = await client.put(
            "/api/v1/students/me/profile", json=PROFILE, headers=other
        )
        assert resp.status_code == 409
        assert "已被" in resp.json()["detail"]


class TestImportAndSummary:
    async def test_student_cannot_import(self, client, auth_headers):
        """学生不能给自己导成绩（成绩是学校出具的凭证）"""
        me = await _me(client, auth_headers)
        resp = await client.post(
            f"/api/v1/admin/students/{me['id']}/courses/import",
            files={"file": ("c.csv", io.BytesIO(COURSES_CSV.encode("utf-8")), "text/csv")},
            headers=auth_headers,
        )
        assert resp.status_code == 403

    async def test_admin_import_and_summary(
        self, client, auth_headers, admin_headers
    ):
        await client.put("/api/v1/students/me/profile", json=PROFILE, headers=auth_headers)
        me = await _me(client, auth_headers)

        resp = await client.post(
            f"/api/v1/admin/students/{me['id']}/courses/import",
            files={"file": ("c.csv", io.BytesIO(COURSES_CSV.encode("utf-8")), "text/csv")},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["inserted"] == 2

        courses = await client.get("/api/v1/students/me/courses", headers=auth_headers)
        assert len(courses.json()) == 2
        assert {c["course_name"] for c in courses.json()} == {"高等数学", "数据结构"}

        summary = await client.get("/api/v1/students/me/credits", headers=auth_headers)
        data = summary.json()
        assert data["bound"] is True
        assert data["earned_credits"] == 10.0
        assert data["course_count"] == 2
        # 未维护学分要求时不编造差额
        assert data["required_total"] is None

    async def test_reimport_updates_instead_of_duplicating(
        self, client, auth_headers, admin_headers
    ):
        await client.put("/api/v1/students/me/profile", json=PROFILE, headers=auth_headers)
        me = await _me(client, auth_headers)
        url = f"/api/v1/admin/students/{me['id']}/courses/import"

        await client.post(
            url,
            files={"file": ("c.csv", io.BytesIO(COURSES_CSV.encode("utf-8")), "text/csv")},
            headers=admin_headers,
        )
        updated_csv = COURSES_CSV.replace(",78,", ",88,")
        resp = await client.post(
            url,
            files={"file": ("c.csv", io.BytesIO(updated_csv.encode("utf-8")), "text/csv")},
            headers=admin_headers,
        )
        assert resp.json()["updated"] == 2
        assert resp.json()["inserted"] == 0

        courses = await client.get("/api/v1/students/me/courses", headers=auth_headers)
        assert len(courses.json()) == 2
        assert any(c["score"] == 88 for c in courses.json())

    async def test_requirements_drive_gap(
        self, client, auth_headers, admin_headers
    ):
        await client.put("/api/v1/students/me/profile", json=PROFILE, headers=auth_headers)
        me = await _me(client, auth_headers)

        reqs = json.dumps(
            [
                {"major": "计算机科学与技术", "grade_year": "2024",
                 "module": "必修", "required_credits": 115},
                {"major": "计算机科学与技术", "grade_year": "2024",
                 "module": "通识选修", "required_credits": 20},
            ],
            ensure_ascii=False,
        ).encode("utf-8")
        resp = await client.post(
            "/api/v1/admin/credit-requirements/import",
            files={"file": ("req.json", io.BytesIO(reqs), "application/json")},
            headers=admin_headers,
        )
        assert resp.status_code == 200
        assert resp.json()["saved"] == 2

        await client.post(
            f"/api/v1/admin/students/{me['id']}/courses/import",
            files={"file": ("c.csv", io.BytesIO(COURSES_CSV.encode("utf-8")), "text/csv")},
            headers=admin_headers,
        )
        summary = (await client.get("/api/v1/students/me/credits", headers=auth_headers)).json()
        assert summary["required_total"] == 135.0
        assert summary["gap_credits"] == 125.0
        assert summary["required_by_module"]["必修"] == 115.0

    async def test_bad_requirement_module(self, client, admin_headers):
        reqs = json.dumps(
            [{"major": "计算机科学与技术", "grade_year": "2024",
              "module": "随便", "required_credits": 10}],
            ensure_ascii=False,
        ).encode("utf-8")
        resp = await client.post(
            "/api/v1/admin/credit-requirements/import",
            files={"file": ("req.json", io.BytesIO(reqs), "application/json")},
            headers=admin_headers,
        )
        assert resp.status_code == 400
        assert "未知模块" in resp.json()["detail"]

    async def test_courses_are_isolated_between_users(
        self, client, auth_headers, admin_headers
    ):
        await client.put("/api/v1/students/me/profile", json=PROFILE, headers=auth_headers)
        me = await _me(client, auth_headers)
        await client.post(
            f"/api/v1/admin/students/{me['id']}/courses/import",
            files={"file": ("c.csv", io.BytesIO(COURSES_CSV.encode("utf-8")), "text/csv")},
            headers=admin_headers,
        )

        other = await _register_and_login(client, "other")
        courses = await client.get("/api/v1/students/me/courses", headers=other)
        assert courses.json() == []

    async def test_empty_file_rejected(self, client, admin_headers, auth_headers):
        me = await _me(client, auth_headers)
        resp = await client.post(
            f"/api/v1/admin/students/{me['id']}/courses/import",
            files={"file": ("c.csv", io.BytesIO(b""), "text/csv")},
            headers=admin_headers,
        )
        assert resp.status_code == 400

    async def test_clear_courses(self, client, auth_headers, admin_headers):
        await client.put("/api/v1/students/me/profile", json=PROFILE, headers=auth_headers)
        me = await _me(client, auth_headers)
        await client.post(
            f"/api/v1/admin/students/{me['id']}/courses/import",
            files={"file": ("c.csv", io.BytesIO(COURSES_CSV.encode("utf-8")), "text/csv")},
            headers=admin_headers,
        )
        resp = await client.delete(
            f"/api/v1/admin/students/{me['id']}/courses", headers=admin_headers
        )
        assert resp.status_code == 200
        courses = await client.get("/api/v1/students/me/courses", headers=auth_headers)
        assert courses.json() == []
