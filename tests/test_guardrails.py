"""Milestone 2 tests: Layer 1 deterministic guardrails & Layer 2 semantic audit."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Type

from pydantic import BaseModel

from atomic_graph.guardrails import (
    audit_layer1_deterministic,
    extract_numeric_tokens,
    extract_numeric_values,
    run_full_audit,
)
from atomic_graph.llm_client import LLMClient
from atomic_graph.schema import (
    AuditReport,
    AuditViolation,
    CheatSheetItem,
    MasterProfile,
    TailoredBullet,
    TailoredPackage,
    TailoredProject,
)
from atomic_graph.storage import load_master_profile

GOLDEN_PROFILE_PATH = Path(__file__).resolve().parents[1] / "mocks" / "golden_master_profile.yaml"


def _make_clean_package() -> TailoredPackage:
    """Build a 100% grounded TailoredPackage aligned with golden_master_profile.yaml."""
    return TailoredPackage(
        target_role_title="AI 解决方案架构师 / FDE",
        detected_angle="fde_solution",
        overall_match_score=92,
        match_rationale="业务流拆解与非标长文档自动化交付高度匹配。",
        greeting_pitch=(
            "您好，看到贵司关注投融资尽调等非标长文档自动化交付与合规溯源。"
            "我在星辰企服重构过尽调工作流，将单份尽调底稿耗时从 16 小时缩短至 1.5 小时，期待交流。"
        ),
        selected_skills=[
            "Python",
            "FastAPI",
            "LLM工作流编排",
            "防幻觉护栏(Guardrails)",
        ],
        projects=[
            TailoredProject(
                source_card_id="exp_01",
                project_name="企业投融资尽调与行业研报自动化交付系统",
                company="星辰企服咨询有限公司",
                role="AI开发工程师",
                period="2024.07 - 至今",
                relevance_score=95,
                tailored_summary="面向企业投融资尽调场景，重构非标 PDF 财报解析与交付工作流，解决单份 16 小时人工耗时痛点。",
                bullets=[
                    TailoredBullet(
                        source_bullet_ids=["exp01_b1"],
                        original_text="将单份初步尽调底稿耗时从 16 小时缩短至 1.5 小时",
                        tailored_text="拆解咨询顾问尽调 SOP，搭建四阶段自动化交付工作流并实现原文页码溯源，将单份耗时从 16 小时压缩至 1.5 小时。",
                        alignment_reason="对齐 FDE 岗位对 SOP 重构与交付周期量化的要求",
                    ),
                    TailoredBullet(
                        source_bullet_ids=["exp01_b2"],
                        original_text="在 120 份黄金测试集上准确率从 81% 提升至 98.2%",
                        tailored_text="构建 120 份脱敏报告黄金评测集与确定性财务勾稽校验护栏，核心字段提取准确率从 81% 提升至 98.2%。",
                        alignment_reason="对齐防幻觉与可追溯数据核查机制",
                    ),
                ],
            )
        ],
        interview_cheat_sheet=[
            CheatSheetItem(
                source_pitfall_id="exp01_p1",
                likely_question="跨页财报表格解析错行时为何不用纯视觉多模态大模型逐页处理？",
                recommended_answer="视觉大模型逐页推理延迟高且单页成本贵，因此采用规则版面解析加跨页表头拼接并输出原文页码引用。",
            )
        ],
    )


def test_clean_package_passes_layer1() -> None:
    profile = load_master_profile(GOLDEN_PROFILE_PATH)
    package = _make_clean_package()

    report = audit_layer1_deterministic(profile, package)
    assert report.passed is True
    assert report.violations == []
    assert "98.2" in report.checked_numbers
    assert "16" in report.checked_numbers
    assert "Python" in report.checked_skills


def test_year_whitelist_exemption() -> None:
    """Years 2010-2030 must be exempt and not flagged as unverified metrics."""
    tokens = extract_numeric_tokens("2024年启动，2025年迭代至2026年，准确率98.2%，降幅87%")
    assert "2024" in tokens
    values = extract_numeric_values("2024年启动，2025年迭代至2026年，准确率98.2%，降幅87%")
    assert "2024" not in values
    assert "2025" not in values
    assert "2026" not in values
    assert values == {"98.2", "87"}


def test_unverified_number_blocked() -> None:
    """Injecting a fabricated number '99.99%' must trigger UNVERIFIED_NUMBER."""
    profile = load_master_profile(GOLDEN_PROFILE_PATH)
    package = _make_clean_package()
    package.projects[0].bullets[1].tailored_text = "搭建自动化评测体系，将准确率提升至 99.99%。"

    report = audit_layer1_deterministic(profile, package)
    assert report.passed is False
    codes = {v.rule_code for v in report.violations}
    assert "UNVERIFIED_NUMBER" in codes
    assert any("99.99" in v.detail for v in report.violations)


def test_unauthorized_skill_blocked() -> None:
    """Adding 'Kubernetes' (not in hard_facts whitelist) must trigger SKILL_WHITELIST."""
    profile = load_master_profile(GOLDEN_PROFILE_PATH)
    package = _make_clean_package()
    package.selected_skills.append("Kubernetes")

    report = audit_layer1_deterministic(profile, package)
    assert report.passed is False
    codes = {v.rule_code for v in report.violations}
    assert "SKILL_WHITELIST" in codes
    assert any(v.offending_text == "Kubernetes" for v in report.violations)


def test_exposed_skill_inflation_blocked() -> None:
    """Claiming '精通 Docker' when Docker is in skills_exposed must trigger SKILL_INFLATION."""
    profile = load_master_profile(GOLDEN_PROFILE_PATH)
    package = _make_clean_package()
    package.projects[0].bullets[0].tailored_text += " 期间精通 Docker 容器集群编排与线上运维。"

    report = audit_layer1_deterministic(profile, package)
    assert report.passed is False
    codes = {v.rule_code for v in report.violations}
    assert "SKILL_INFLATION" in codes
    assert any("Docker" in v.detail for v in report.violations)


def test_invalid_citation_and_company_blocked() -> None:
    """Invalid bullet_id, empty citation, and unverified company must all be caught."""
    profile = load_master_profile(GOLDEN_PROFILE_PATH)
    package = _make_clean_package()
    package.projects[0].company = "虚构顶级大厂有限公司"
    package.projects[0].bullets[0].source_bullet_ids = ["exp01_b999"]
    package.projects[0].bullets[1].source_bullet_ids = []

    report = audit_layer1_deterministic(profile, package)
    assert report.passed is False
    codes = [v.rule_code for v in report.violations]
    assert "UNVERIFIED_COMPANY" in codes
    assert codes.count("INVALID_CITATION") == 2


def test_layer2_semantic_audit_integration() -> None:
    """run_full_audit merges Layer 2 semantic entailment violations with Layer 1 results."""
    profile = load_master_profile(GOLDEN_PROFILE_PATH)
    package = _make_clean_package()

    def fake_reviewer(system_prompt: str, user_prompt: str, response_model: Type[BaseModel]) -> Any:
        assert response_model is AuditReport
        return AuditReport(
            passed=False,
            violations=[
                AuditViolation(
                    layer="L2_SEMANTIC",
                    rule_code="EXAGGERATION",
                    detail="原文为负责开发工作流，改写稿拔高为独立主导公司级架构",
                    offending_text=package.projects[0].bullets[0].tailored_text,
                )
            ],
        )

    llm = LLMClient(mock_handler=fake_reviewer)
    report = run_full_audit(profile, package, llm=llm, enable_llm_judge=True)
    assert report.passed is False
    assert len(report.violations) == 1
    assert report.violations[0].layer == "L2_SEMANTIC"
    assert report.violations[0].rule_code == "EXAGGERATION"
