"""Dual-layer anti-hallucination guardrails (Layer 1 deterministic + Layer 2 semantic)."""

from __future__ import annotations

import json
import re
from typing import List, Optional, Set

from atomic_graph.llm_client import LLMClient
from atomic_graph.schema import AuditReport, AuditViolation, MasterProfile, TailoredPackage

REVIEWER_ENTAILMENT_SYSTEM_PROMPT = """你是一个冷酷无情的简历事实审计员（Fact-Checking Auditor）。
你将收到两份输入：【原始原子经验库】和【AI 改写后的定制简历条目】。
你的唯一任务是执行严格的自然语言蕴含（Entailment）检查，揪出任何“吹牛、夸大、偷换概念或无中生有”。

重点审查以下四类违规（发现即输出违规项）：
1. [EXAGGERATION] 职责拔高：原文写“参与/负责某模块开发”，改写稿变成“从0到1主导整体架构设计”。
2. [SKILL_INFLATION] 熟练度注水：把归类在 skills_exposed（仅了解）中的技术写成“精通/深入掌握/核心主力”。
3. [SCOPE_CREEP] 场景编造：原文是“企业投融资尽调文档”，改写稿擅自扩展为“服务过数十家头部券商与银行”。
4. [METRIC_DISTORTION] 指标偷换：把“测试集准确率 98%”偷换为“线上生产环境全量业务准确率 98%”。

如果全部条目均 100% 忠于原始事实，返回 passed: true；否则返回 passed: false 并列出每一条违规的具体原因。"""

# Spec regex from docs/03_PROMPTS_AND_GUARDRAILS.md Section 2.1
NUMERIC_TOKEN_PATTERN = re.compile(
    r"(?<![a-zA-Z0-9_])(?:¥|\$)?\d+(?:\.\d+)?(?:%|倍|万|亿|k|K|ms|s|分钟|小时|天|人天|份|条|家)?(?![a-zA-Z0-9_])"
)
PURE_NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?")
YEAR_EXEMPTION_PATTERN = re.compile(r"^(?:20[12]\d|2030)$")

INFLATION_KEYWORDS: List[str] = [
    "精通",
    "深入掌握",
    "深度定制",
    "架构设计",
    "主导",
    "expert",
    "mastered",
    "deeply",
]
INFLATION_WINDOW_CHARS = 15


def extract_numeric_tokens(text: str) -> List[str]:
    """Extract numeric/metric tokens from ``text`` using the spec deterministic regex."""
    return NUMERIC_TOKEN_PATTERN.findall(text)


def extract_numeric_values(text: str) -> Set[str]:
    """Extract normalized pure numeric cores from ``text``, exempting 2010–2030 years."""
    values: Set[str] = set()
    for token in extract_numeric_tokens(text):
        match = PURE_NUMBER_PATTERN.search(token)
        if not match:
            continue
        num_str = match.group(0)
        if YEAR_EXEMPTION_PATTERN.match(num_str):
            continue
        values.add(num_str)
    return values


def _collect_profile_source_text(profile: MasterProfile) -> str:
    """Gather all factual source text from MasterProfile (excluding metadata timestamps/phones)."""
    chunks: List[str] = []
    for edu in profile.hard_facts.education:
        chunks.extend([edu.school, edu.degree, edu.major, edu.period])
    chunks.extend(profile.hard_facts.companies)
    chunks.extend(profile.hard_facts.roles)
    chunks.extend(profile.hard_facts.skills_core)
    chunks.extend(profile.hard_facts.skills_familiar)
    chunks.extend(profile.hard_facts.skills_exposed)

    for card in profile.experiences:
        chunks.extend([card.project_name, card.company, card.role, card.period, card.context])
        chunks.extend(card.domain_tags)
        chunks.extend(card.angle_hints.values())
        for bullet in card.bullets:
            chunks.extend(
                [bullet.focus_tag, bullet.action, bullet.tech_detail, bullet.metric, bullet.raw_evidence]
            )
        for pitfall in card.pitfalls:
            chunks.extend([pitfall.problem, pitfall.solution, pitfall.tradeoff])

    return "\n".join(chunks)


def _collect_package_generated_texts(package: TailoredPackage) -> List[tuple[str, str]]:
    """Return labeled generated text segments from TailoredPackage to audit."""
    segments: List[tuple[str, str]] = []
    if package.greeting_pitch:
        segments.append(("greeting_pitch", package.greeting_pitch))

    for proj in package.projects:
        segments.append((f"project:{proj.source_card_id}:summary", proj.tailored_summary))
        for idx, bullet in enumerate(proj.bullets, start=1):
            segments.append((f"project:{proj.source_card_id}:bullet#{idx}", bullet.tailored_text))

    for idx, item in enumerate(package.interview_cheat_sheet, start=1):
        segments.append((f"cheat_sheet#{idx}", item.recommended_answer))

    return segments


def _build_skill_pattern(skill: str) -> re.Pattern[str]:
    escaped = re.escape(skill.strip())
    if re.fullmatch(r"[A-Za-z0-9_+.#-]+", skill.strip()):
        return re.compile(rf"(?<![A-Za-z0-9_]){escaped}(?![A-Za-z0-9_])", re.IGNORECASE)
    return re.compile(escaped, re.IGNORECASE)


def audit_layer1_deterministic(
    profile: MasterProfile,
    package: TailoredPackage,
) -> AuditReport:
    """Layer 1 pure-Python deterministic anti-hallucination audit (<10ms, zero tokens)."""
    violations: List[AuditViolation] = []
    hf = profile.hard_facts

    # 1. Numeric zero-hallucination diff check
    allowed_numbers = extract_numeric_values(_collect_profile_source_text(profile))
    generated_segments = _collect_package_generated_texts(package)

    checked_numbers_set: Set[str] = set()
    reported_numbers: Set[str] = set()

    for label, text in generated_segments:
        seg_numbers = extract_numeric_values(text)
        checked_numbers_set.update(seg_numbers)
        unverified = sorted(seg_numbers - allowed_numbers)
        for num in unverified:
            if num in reported_numbers:
                continue
            reported_numbers.add(num)
            violations.append(
                AuditViolation(
                    layer="L1_DETERMINISTIC",
                    rule_code="UNVERIFIED_NUMBER",
                    detail=f"在 {label} 中发现未出现在原子经验库源文本中的数字 '{num}'",
                    offending_text=text,
                )
            )

    # 2. Skill whitelist check
    allowed_skills_lower = {
        s.strip().lower()
        for s in (hf.skills_core + hf.skills_familiar + hf.skills_exposed)
        if s.strip()
    }
    checked_skills: List[str] = list(package.selected_skills)

    for skill in package.selected_skills:
        if skill.strip().lower() not in allowed_skills_lower:
            violations.append(
                AuditViolation(
                    layer="L1_DETERMINISTIC",
                    rule_code="SKILL_WHITELIST",
                    detail=f"技能 '{skill}' 不在 hard_facts 允许的技能白名单内",
                    offending_text=skill,
                )
            )

    # 3. Low-proficiency (skills_exposed) inflation window check
    for exposed_skill in hf.skills_exposed:
        if not exposed_skill.strip():
            continue
        pattern = _build_skill_pattern(exposed_skill)
        for label, text in generated_segments:
            for match in pattern.finditer(text):
                win_start = max(0, match.start() - INFLATION_WINDOW_CHARS)
                win_end = min(len(text), match.end() + INFLATION_WINDOW_CHARS)
                window = text[win_start:win_end]
                window_lower = window.lower()
                for kw in INFLATION_KEYWORDS:
                    if kw.lower() in window_lower:
                        violations.append(
                            AuditViolation(
                                layer="L1_DETERMINISTIC",
                                rule_code="SKILL_INFLATION",
                                detail=(
                                    f"在 {label} 中将低熟练度技能 '{exposed_skill}' (skills_exposed) "
                                    f"与高熟练度修饰词 '{kw}' 搭配使用"
                                ),
                                offending_text=window,
                            )
                        )
                        break

    # 4. Citation provenance & hard facts (company / role / period / bullet_id) check
    card_map = {card.card_id: card for card in profile.experiences}
    allowed_companies = {c.strip() for c in hf.companies}
    allowed_pitfall_ids = {
        p.pitfall_id for card in profile.experiences for p in card.pitfalls
    }

    for proj in package.projects:
        company_ok = (
            proj.company.strip() in allowed_companies
            or "开源" in proj.company
            or "个人项目" in proj.company
        )
        if not company_ok:
            violations.append(
                AuditViolation(
                    layer="L1_DETERMINISTIC",
                    rule_code="UNVERIFIED_COMPANY",
                    detail=f"公司名称 '{proj.company}' 不在 hard_facts.companies 白名单内",
                    offending_text=proj.company,
                )
            )

        source_card = card_map.get(proj.source_card_id)
        if source_card is None:
            violations.append(
                AuditViolation(
                    layer="L1_DETERMINISTIC",
                    rule_code="INVALID_CITATION",
                    detail=f"项目引用了不存在的 card_id: '{proj.source_card_id}'",
                    offending_text=proj.project_name,
                )
            )
            valid_bullet_ids: Set[str] = set()
        else:
            valid_bullet_ids = {b.bullet_id for b in source_card.bullets}
            if proj.period.strip() != source_card.period.strip():
                violations.append(
                    AuditViolation(
                        layer="L1_DETERMINISTIC",
                        rule_code="UNVERIFIED_PERIOD",
                        detail=(
                            f"项目 '{proj.source_card_id}' 的时间段 '{proj.period}' "
                            f"与原始记录 '{source_card.period}' 不一致"
                        ),
                        offending_text=proj.period,
                    )
                )

        for bullet in proj.bullets:
            if not bullet.source_bullet_ids:
                violations.append(
                    AuditViolation(
                        layer="L1_DETERMINISTIC",
                        rule_code="INVALID_CITATION",
                        detail=f"项目 '{proj.source_card_id}' 中存在空的 source_bullet_ids 引用",
                        offending_text=bullet.tailored_text,
                    )
                )
                continue

            for bid in bullet.source_bullet_ids:
                if bid not in valid_bullet_ids:
                    violations.append(
                        AuditViolation(
                            layer="L1_DETERMINISTIC",
                            rule_code="INVALID_CITATION",
                            detail=(
                                f"项目 '{proj.source_card_id}' 引用了不存在的 bullet_id: '{bid}'"
                            ),
                            offending_text=bullet.tailored_text,
                        )
                    )

    for item in package.interview_cheat_sheet:
        if item.source_pitfall_id and allowed_pitfall_ids and item.source_pitfall_id not in allowed_pitfall_ids:
            violations.append(
                AuditViolation(
                    layer="L1_DETERMINISTIC",
                    rule_code="INVALID_CITATION",
                    detail=f"面试小抄引用了不存在的 pitfall_id: '{item.source_pitfall_id}'",
                    offending_text=item.recommended_answer,
                )
            )

    return AuditReport(
        passed=len(violations) == 0,
        violations=violations,
        checked_numbers=sorted(checked_numbers_set),
        checked_skills=checked_skills,
    )


def audit_layer2_semantic(
    profile: MasterProfile,
    package: TailoredPackage,
    llm: LLMClient,
) -> AuditReport:
    """Layer 2 LLM-based semantic entailment audit."""
    user_prompt = (
        "请对照以下【原始原子经验库】严格审查【AI 改写后的定制简历数据包】是否存在任何职责拔高、"
        "熟练度注水、场景编造或指标偷换。\n\n"
        "<<<MASTER_PROFILE_JSON>>>\n"
        f"{json.dumps(profile.model_dump(), ensure_ascii=False, indent=2)}\n"
        "<<<END_MASTER_PROFILE_JSON>>>\n\n"
        "<<<TAILORED_PACKAGE_JSON>>>\n"
        f"{json.dumps(package.model_dump(), ensure_ascii=False, indent=2)}\n"
        "<<<END_TAILORED_PACKAGE_JSON>>>"
    )
    raw_report = llm.chat_structured(
        system_prompt=REVIEWER_ENTAILMENT_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_model=AuditReport,
        temperature=0.1,
    )
    normalized_violations = [
        AuditViolation(
            layer="L2_SEMANTIC",
            rule_code=v.rule_code,
            detail=v.detail,
            offending_text=v.offending_text,
        )
        for v in raw_report.violations
    ]
    return AuditReport(
        passed=raw_report.passed and len(normalized_violations) == 0,
        violations=normalized_violations,
        checked_numbers=raw_report.checked_numbers,
        checked_skills=raw_report.checked_skills,
    )


def run_full_audit(
    profile: MasterProfile,
    package: TailoredPackage,
    llm: Optional[LLMClient] = None,
    enable_llm_judge: bool = True,
) -> AuditReport:
    """Execute Layer 1 deterministic audit, followed optionally by Layer 2 semantic audit."""
    l1_report = audit_layer1_deterministic(profile, package)
    all_violations = list(l1_report.violations)

    if enable_llm_judge and llm is not None:
        l2_report = audit_layer2_semantic(profile, package, llm)
        all_violations.extend(l2_report.violations)

    return AuditReport(
        passed=len(all_violations) == 0,
        violations=all_violations,
        checked_numbers=l1_report.checked_numbers,
        checked_skills=l1_report.checked_skills,
    )
