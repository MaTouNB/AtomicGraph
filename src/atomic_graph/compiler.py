"""JD-targeted resume compiler with dual-layer anti-hallucination retry loop."""

from __future__ import annotations

import json
from typing import List, Optional, Tuple

from atomic_graph.guardrails import run_full_audit
from atomic_graph.llm_client import LLMClient
from atomic_graph.schema import AuditReport, AuditViolation, MasterProfile, TailoredPackage

COMPILER_SYSTEM_PROMPT = """你是一个克制、精准、零幻觉的简历靶向编译引擎。你的任务是根据【个人原子经验库 (MasterProfile)】和【目标岗位 JD】，组装出高度匹配的定制简历数据包（TailoredPackage JSON）。

【严格红线（违反任意一条将导致系统拦截报错）】：
1. 零新增事实：只能从 MasterProfile 的 experiences 中选择真实存在的卡片和 AtomicBullet 进行重组。严禁引入库中不存在的项目、技术名词、业务场景或数字指标！
2. 精确引用溯源：每一条生成的 TailoredBullet 必须在 source_bullet_ids 中准确列出其源自的 bullet_id（如 ["exp01_b1"]），并保留 original_text 以便用户审阅 Diff。
3. 克制的术语对齐：允许将原始描述中的通用词替换为 JD 中的等价专业术语（例如将“自动化检查输出格式”对齐为“构建结构化输出校验护栏”），但绝不允许将“协助参与”拔高为“独立主导架构”，也不允许改动任何数字。
4. 技能白名单限制：selected_skills 中的每一项必须逐字匹配 hard_facts 中的 skills_core、skills_familiar 或 skills_exposed。
5. 高信噪比破冰招呼语（greeting_pitch）：控制在 80-120 字之间，结构为【点出对方业务场景痛点 + 抛出你最对口的1条原子战绩（带真实数据）+ 表达沟通意愿】。严禁出现“赋能、抓手、闭环、深度参与、具备极强的学习能力、抗压能力强”等空洞 AI 套话！
6. 面试防深挖小抄（interview_cheat_sheet）：从入选项目卡片的 pitfalls 中提取对应记录，转化为面试官针对当前定制简历最可能追问的问题及基于真实权衡的回答思路。"""


class HallucinationAuditError(RuntimeError):
    """Raised when a compiled resume fails anti-hallucination audit after max retries."""

    def __init__(self, message: str, report: AuditReport) -> None:
        super().__init__(message)
        self.report = report


def _build_compiler_user_prompt(
    jd_text: str,
    profile: MasterProfile,
    previous_violations: Optional[List[AuditViolation]] = None,
) -> str:
    sections = [
        "请基于以下【个人原子经验库】和【目标岗位 JD】编译定制简历数据包（TailoredPackage）：",
        "",
        "<<<MASTER_PROFILE_JSON>>>",
        json.dumps(profile.model_dump(), ensure_ascii=False, indent=2),
        "<<<END_MASTER_PROFILE_JSON>>>",
        "",
        "<<<TARGET_JD>>>",
        jd_text.strip(),
        "<<<END_TARGET_JD>>>",
    ]

    if previous_violations:
        violation_lines = [
            f"- [{v.layer} / {v.rule_code}] {v.detail} | 违规文本：{v.offending_text}"
            for v in previous_violations
        ]
        sections.extend(
            [
                "",
                "【上一次编译未通过防幻觉审计，请务必逐条修正以下违规项】：",
                *violation_lines,
                "请严格删除或更正所有违规内容，确保 100% 忠于 MasterProfile 原文事实。",
            ]
        )

    return "\n".join(sections)


def generate_draft(
    jd_text: str,
    profile: MasterProfile,
    llm: LLMClient,
    previous_violations: Optional[List[AuditViolation]] = None,
) -> TailoredPackage:
    """Generate a single TailoredPackage draft using the compiler prompt."""
    user_prompt = _build_compiler_user_prompt(
        jd_text=jd_text,
        profile=profile,
        previous_violations=previous_violations,
    )
    return llm.chat_structured(
        system_prompt=COMPILER_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_model=TailoredPackage,
        temperature=0.15,
    )


def compile_tailored_resume(
    jd_text: str,
    profile: MasterProfile,
    llm: LLMClient,
    max_retries: int = 2,
    enable_llm_judge: bool = True,
) -> Tuple[TailoredPackage, AuditReport]:
    """Compile a JD-targeted resume package with automatic hallucination-retry healing."""
    feedback_history: List[AuditViolation] = []
    last_report: Optional[AuditReport] = None

    for _attempt in range(max_retries + 1):
        package = generate_draft(
            jd_text=jd_text,
            profile=profile,
            llm=llm,
            previous_violations=feedback_history or None,
        )
        report = run_full_audit(
            profile=profile,
            package=package,
            llm=llm,
            enable_llm_judge=enable_llm_judge,
        )
        if report.passed:
            return package, report
        feedback_history = report.violations
        last_report = report

    assert last_report is not None
    raise HallucinationAuditError(
        f"经过 {max_retries} 次自动修正仍未通过防幻觉审计（剩余违规 {len(last_report.violations)} 项）",
        report=last_report,
    )


# Alias matching docs/03_PROMPTS_AND_GUARDRAILS.md Section 2.4
compile_with_guardrails = compile_tailored_resume
