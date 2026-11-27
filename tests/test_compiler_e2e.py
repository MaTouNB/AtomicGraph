"""Milestone 2 end-to-end tests: auto-retry self-healing and multi-angle JD compilation."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Type

import pytest
from pydantic import BaseModel

from atomic_graph.compiler import HallucinationAuditError, compile_tailored_resume
from atomic_graph.llm_client import LLMClient
from atomic_graph.schema import (
    AuditReport,
    CheatSheetItem,
    TailoredBullet,
    TailoredPackage,
    TailoredProject,
)
from atomic_graph.storage import load_master_profile

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLDEN_PROFILE_PATH = REPO_ROOT / "mocks" / "golden_master_profile.yaml"
MOCK_JD_FDE_PATH = REPO_ROOT / "mocks" / "mock_jd_fde.txt"
MOCK_JD_AI_ENG_PATH = REPO_ROOT / "mocks" / "mock_jd_ai_eng.txt"


def test_auto_retry_self_healing_fixes_hallucinated_number() -> None:
    """First compiler attempt invents '99.99%'; guardrails block it and second attempt heals."""
    profile = load_master_profile(GOLDEN_PROFILE_PATH)
    jd_text = MOCK_JD_FDE_PATH.read_text(encoding="utf-8")

    compiler_calls = {"count": 0}
    seen_violation_feedback = {"flag": False}

    def mock_llm(system_prompt: str, user_prompt: str, response_model: Type[BaseModel]) -> Any:
        if response_model is AuditReport:
            return AuditReport(passed=True, violations=[])

        assert response_model is TailoredPackage
        compiler_calls["count"] += 1

        if compiler_calls["count"] == 1:
            # First draft injects a hallucinated number (99.99%)
            metric_sentence = "核心财务字段提取准确率达到 99.99%。"
        else:
            # Verify violation feedback from Layer 1 was forwarded to the compiler prompt
            if "UNVERIFIED_NUMBER" in user_prompt and "99.99" in user_prompt:
                seen_violation_feedback["flag"] = True
            metric_sentence = "在 120 份脱敏黄金测试集上，核心财务字段提取准确率从 81% 提升至 98.2%。"

        return TailoredPackage(
            target_role_title="AI 解决方案架构师 / Forward Deployed Engineer",
            detected_angle="fde_solution",
            overall_match_score=93,
            match_rationale="具备金融投融资尽调一线交付经验。",
            greeting_pitch="您好，看到贵司在招 FDE，我在星辰企服重构过尽调工作流，将单份尽调底稿耗时从 16 小时缩短至 1.5 小时，期待沟通。",
            selected_skills=["Python", "FastAPI", "LLM工作流编排", "防幻觉护栏(Guardrails)"],
            projects=[
                TailoredProject(
                    source_card_id="exp_01",
                    project_name="企业投融资尽调与行业研报自动化交付系统",
                    company="星辰企服咨询有限公司",
                    role="AI开发工程师",
                    period="2024.07 - 至今",
                    relevance_score=95,
                    tailored_summary="面向企业投融资场景，重构非标 PDF 财报解析与交付工作流。",
                    bullets=[
                        TailoredBullet(
                            source_bullet_ids=["exp01_b2"],
                            original_text="在 120 份黄金测试集上核心字段提取准确率从 81% 提升至 98.2%",
                            tailored_text=metric_sentence,
                            alignment_reason="对齐非标文档防幻觉与高准确率要求",
                        )
                    ],
                )
            ],
            interview_cheat_sheet=[
                CheatSheetItem(
                    source_pitfall_id="exp01_p1",
                    likely_question="跨页表格解析为何不直接用多模态视觉模型？",
                    recommended_answer="视觉大模型延迟与成本较高，因此使用版面解析加跨页表头拼接并输出页码引用。",
                )
            ],
        )

    llm = LLMClient(mock_handler=mock_llm)
    package, report = compile_tailored_resume(jd_text, profile, llm, max_retries=2)

    assert compiler_calls["count"] == 2
    assert seen_violation_feedback["flag"] is True
    assert report.passed is True
    assert "98.2%" in package.projects[0].bullets[0].tailored_text
    assert "99.99" not in package.projects[0].bullets[0].tailored_text


def test_persistent_hallucination_raises_error_after_max_retries() -> None:
    """If hallucinations persist past max_retries, HallucinationAuditError must be raised."""
    profile = load_master_profile(GOLDEN_PROFILE_PATH)
    jd_text = MOCK_JD_FDE_PATH.read_text(encoding="utf-8")

    def always_bad(system_prompt: str, user_prompt: str, response_model: Type[BaseModel]) -> Any:
        if response_model is AuditReport:
            return AuditReport(passed=True, violations=[])
        return TailoredPackage(
            target_role_title="AI 解决方案架构师",
            detected_angle="fde_solution",
            overall_match_score=90,
            match_rationale="匹配度较高。",
            greeting_pitch="您好，我将准确率提升到了 99.99%，期待交流。",
            selected_skills=["Python", "Kubernetes"],
            projects=[
                TailoredProject(
                    source_card_id="exp_01",
                    project_name="企业投融资尽调与行业研报自动化交付系统",
                    company="星辰企服咨询有限公司",
                    role="AI开发工程师",
                    period="2024.07 - 至今",
                    relevance_score=90,
                    tailored_summary="重构尽调工作流。",
                    bullets=[
                        TailoredBullet(
                            source_bullet_ids=["exp01_b1"],
                            original_text="耗时从 16 小时降至 1.5 小时",
                            tailored_text="精通 Docker 并实现 99.99% 准确率。",
                            alignment_reason="测试拦截",
                        )
                    ],
                )
            ],
            interview_cheat_sheet=[],
        )

    llm = LLMClient(mock_handler=always_bad)
    with pytest.raises(HallucinationAuditError) as exc_info:
        compile_tailored_resume(jd_text, profile, llm, max_retries=2)

    codes = {v.rule_code for v in exc_info.value.report.violations}
    assert "UNVERIFIED_NUMBER" in codes
    assert "SKILL_WHITELIST" in codes
    assert "SKILL_INFLATION" in codes


def test_multi_angle_compilation_fde_vs_ai_eng() -> None:
    """Compiling against FDE JD vs AI Engineering JD must yield distinct angles and bullet ordering."""
    profile = load_master_profile(GOLDEN_PROFILE_PATH)
    jd_fde = MOCK_JD_FDE_PATH.read_text(encoding="utf-8")
    jd_ai = MOCK_JD_AI_ENG_PATH.read_text(encoding="utf-8")

    llm = LLMClient.from_settings(allow_offline_demo=True)

    pkg_fde, report_fde = compile_tailored_resume(jd_fde, profile, llm, max_retries=2)
    pkg_ai, report_ai = compile_tailored_resume(jd_ai, profile, llm, max_retries=2)

    assert report_fde.passed is True
    assert report_ai.passed is True

    assert pkg_fde.detected_angle == "fde_solution"
    assert pkg_ai.detected_angle == "ai_engineering"
    assert pkg_fde.detected_angle != pkg_ai.detected_angle

    # FDE prioritizes exp01_b1 (SOP & 16h -> 1.5h delivery efficiency)
    assert pkg_fde.projects[0].bullets[0].source_bullet_ids == ["exp01_b1"]
    # AI Engineering prioritizes exp01_b2 or exp01_b3 (Evals / Guardrails / Model Routing)
    assert pkg_ai.projects[0].bullets[0].source_bullet_ids[0] in {"exp01_b2", "exp01_b3"}
    assert pkg_fde.projects[0].bullets[0].source_bullet_ids != pkg_ai.projects[0].bullets[0].source_bullet_ids
    assert len(pkg_fde.interview_cheat_sheet) == 2
    assert len(pkg_ai.interview_cheat_sheet) == 2
