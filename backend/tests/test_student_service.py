"""学业服务单测：绩点换算、成绩解析、学分汇总、模板回答"""
import json

import pytest

from app.models.student import CourseRecord, CreditRequirement
from app.services import student_service as svc


def _course(name, credits, score, module="必修", semester="2024-2025-1", retake=False):
    return CourseRecord(
        course_name=name,
        credits=credits,
        score=score,
        grade_point=svc.score_to_grade_point(score),
        module=module,
        semester=semester,
        is_retake=retake,
    )


class TestGradePoint:
    @pytest.mark.parametrize(
        "score,expected",
        [(95, 4.0), (90, 4.0), (89, 3.7), (85, 3.7), (82, 3.3), (78, 3.0),
         (75, 2.7), (72, 2.3), (68, 2.0), (64, 1.5), (60, 1.0), (59, 0.0), (0, 0.0)],
    )
    def test_score_to_grade_point(self, score, expected):
        assert svc.score_to_grade_point(score) == expected

    def test_score_clamped(self):
        """超过 100 或负数按边界处理，不抛异常"""
        assert svc.score_to_grade_point(120) == 4.0
        assert svc.score_to_grade_point(-5) == 0.0

    @pytest.mark.parametrize(
        "raw,expected",
        [("85", 85.0), ("85.5分", 85.5), ("优秀", 95.0), ("合格", 65.0),
         ("不及格", 50.0), ("", 0.0), (None, 0.0), (78, 78.0)],
    )
    def test_parse_score(self, raw, expected):
        assert svc.parse_score(raw) == expected


class TestParseCoursesFile:
    def test_csv_with_chinese_headers(self):
        raw = (
            "课程代码,课程名称,学分,成绩,学期,模块,重修\n"
            "MATH101,高等数学,6,78,2024-2025-1,必修,否\n"
            "CS101,数据结构,4,优秀,2024-2025-1,专业选修课,是\n"
        ).encode("utf-8")
        rows = svc.parse_courses_file("scores.csv", raw)
        assert len(rows) == 2
        assert rows[0]["course_name"] == "高等数学"
        assert rows[0]["grade_point"] == 3.0
        assert rows[1]["score"] == 95.0
        # 「专业选修课」应归一到项目内的三档模块
        assert rows[1]["module"] == "专业选修"
        assert rows[1]["is_retake"] is True

    def test_csv_with_bom(self):
        """教务系统导出的 CSV 常带 BOM"""
        raw = "课程名称,学分,成绩\n高等数学,6,80\n".encode("utf-8-sig")
        rows = svc.parse_courses_file("scores.csv", raw)
        assert rows[0]["course_name"] == "高等数学"

    def test_json_wrapper(self):
        raw = json.dumps(
            {"courses": [{"course_name": "线性代数", "credits": 3, "score": 66}]},
            ensure_ascii=False,
        ).encode("utf-8")
        rows = svc.parse_courses_file("scores.json", raw)
        assert rows[0]["course_name"] == "线性代数"
        assert rows[0]["grade_point"] == 1.5

    def test_rows_without_course_name_skipped(self):
        raw = "课程名称,学分,成绩\n,6,80\n高等数学,6,80\n".encode("utf-8")
        rows = svc.parse_courses_file("scores.csv", raw)
        assert len(rows) == 1


class TestSummarize:
    def test_retake_uses_best_attempt(self):
        """重修通过后按最高分计一次学分，不重复累加"""
        courses = [
            _course("线性代数", 3, 55),
            _course("线性代数", 3, 72, semester="2024-2025-2", retake=True),
        ]
        summary = svc.summarize_courses(courses)
        assert summary["earned_credits"] == 3.0
        assert summary["attempted_credits"] == 3.0
        assert summary["gpa"] == 2.3
        assert summary["failed_courses"] == []

    def test_failed_courses_listed(self):
        courses = [_course("高等数学", 6, 55), _course("大学英语", 4, 88)]
        summary = svc.summarize_courses(courses)
        assert summary["earned_credits"] == 4.0
        assert [f["course_name"] for f in summary["failed_courses"]] == ["高等数学"]

    def test_gap_and_module_breakdown(self):
        courses = [
            _course("高等数学", 6, 78),
            _course("大学英语", 4, 88, module="通识选修"),
        ]
        reqs = [
            CreditRequirement(major="计算机科学与技术", grade_year="2024",
                              module="必修", required_credits=115),
            CreditRequirement(major="计算机科学与技术", grade_year="2024",
                              module="通识选修", required_credits=20),
        ]
        summary = svc.summarize_courses(courses, reqs, "计算机科学与技术", "2024")
        assert summary["required_total"] == 135.0
        assert summary["gap_credits"] == 125.0
        assert summary["by_module"] == {"必修": 6.0, "通识选修": 4.0}

    def test_no_requirement_returns_none_gap(self):
        summary = svc.summarize_courses([_course("高等数学", 6, 78)])
        assert summary["required_total"] is None
        assert summary["gap_credits"] is None


class TestBuildAnswer:
    @pytest.fixture
    def setup(self):
        courses = [
            _course("高等数学", 6, 78),
            _course("线性代数", 3, 55),
            _course("大学英语", 4, 88, module="通识选修"),
            _course("线性代数", 3, 72, semester="2024-2025-2", retake=True),
        ]
        reqs = [
            CreditRequirement(major="计算机科学与技术", grade_year="2024",
                              module="必修", required_credits=115),
            CreditRequirement(major="计算机科学与技术", grade_year="2024",
                              module="通识选修", required_credits=20),
        ]
        summary = svc.summarize_courses(courses, reqs, "计算机科学与技术", "2024")
        return summary, courses

    def test_credits_answer(self, setup):
        summary, courses = setup
        answer = svc.build_answer(summary, courses, "我还差多少学分")
        assert "已修 13 学分" in answer
        assert "还差 122 学分" in answer
        assert "必修 9/115" in answer

    def test_gpa_answer(self, setup):
        summary, courses = setup
        answer = svc.build_answer(summary, courses, "我的绩点多少")
        assert "加权平均绩点" in answer
        # (6×3.0 + 3×2.3 + 4×3.7) / 13 = 3.05
        assert "3.05" in answer

    def test_module_order_is_stable(self, setup):
        """模块明细按 必修 → 专业选修 → 通识选修 输出，不随数据库顺序变化"""
        summary, courses = setup
        answer = svc.build_answer(summary, courses, "我还差多少学分")
        assert answer.index("必修") < answer.index("通识选修")

    def test_course_score_answer_with_alias(self, setup):
        """「高数」应能匹配到《高等数学》"""
        summary, courses = setup
        answer = svc.build_answer(summary, courses, "我高数考了多少分")
        assert "《高等数学》" in answer
        assert "78 分" in answer

    def test_failed_answer(self, setup):
        summary, courses = setup
        answer = svc.build_answer(summary, courses, "我挂了几门")
        assert "没有未通过" in answer

    def test_no_courses(self):
        summary = svc.summarize_courses([])
        answer = svc.build_answer(summary, [], "我绩点多少")
        assert "还没有成绩记录" in answer

    def test_no_requirement_is_honest(self):
        """没有维护学分要求时，只报已修，不编造差额"""
        courses = [_course("高等数学", 6, 78)]
        summary = svc.summarize_courses(courses)
        answer = svc.build_answer(summary, courses, "我还差多少学分")
        assert "还没维护" in answer
        assert "还差" not in answer
