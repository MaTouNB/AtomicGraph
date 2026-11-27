"""Pydantic v2 core data models for AtomicGraph.

All class names, field names, and types strictly align with
docs/02_SCHEMA_AND_MOCK_SPEC.md.
"""

from __future__ import annotations

import re
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

BULLET_ID_PATTERN = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]*_b\d+$")
IDENTIFIER_PATTERN = re.compile(r"^[a-zA-Z][a-zA-Z0-9_-]*$")


class EducationItem(BaseModel):
    school: str
    degree: str
    major: str
    period: str


class HardFacts(BaseModel):
    """不可篡改的硬性事实白名单（用于防幻觉硬校验）"""

    name: str
    city: str
    phone: Optional[str] = ""
    email: Optional[str] = ""
    education: List[EducationItem]
    companies: List[str] = Field(description="真实任职过的公司全称列表")
    roles: List[str] = Field(description="真实担任过的职位名称列表")
    skills_core: List[str] = Field(description="核心主力技术栈，可随时接受深挖")
    skills_familiar: List[str] = Field(description="熟练使用过的技术栈")
    skills_exposed: List[str] = Field(description="仅了解或简单Demo用过，严禁写成精通")


class AtomicBullet(BaseModel):
    """最小粒度的战绩原子，一条只讲一件事"""

    bullet_id: str = Field(description="唯一编号，格式如 exp01_b1")
    focus_tag: str = Field(
        description="能力标签，如：业务链路重构 / 脏数据治理 / 评测与防幻觉 / 成本优化"
    )
    action: str = Field(description="具体执行或主导的动作")
    tech_detail: str = Field(description="落地的具体技术方案、架构或工具链")
    metric: str = Field(
        description="真实量化结果；无精确数字时写定性客观结果，严禁编造"
    )
    raw_evidence: str = Field(
        description="支撑该条目的原始素材依据，用于防幻觉溯源审计"
    )

    @field_validator("bullet_id")
    @classmethod
    def validate_bullet_id(cls, value: str) -> str:
        if not BULLET_ID_PATTERN.match(value):
            raise ValueError(
                f"Invalid bullet_id '{value}': expected format like 'exp01_b1' "
                f"(matching {BULLET_ID_PATTERN.pattern})"
            )
        return value


class PitfallRecord(BaseModel):
    """踩坑与权衡记录：不印在简历上，用于生成面试防深挖指南"""

    pitfall_id: str = Field(description="唯一编号，如 exp01_p1")
    problem: str = Field(description="遇到的具体技术瓶颈或业务脏数据问题")
    solution: str = Field(description="最终采用的工程解决方案")
    tradeoff: str = Field(description="为什么选A不选B的架构权衡")

    @field_validator("pitfall_id")
    @classmethod
    def validate_pitfall_id(cls, value: str) -> str:
        if not IDENTIFIER_PATTERN.match(value):
            raise ValueError(
                f"Invalid pitfall_id '{value}': must match {IDENTIFIER_PATTERN.pattern}"
            )
        return value


class ExperienceCard(BaseModel):
    """单段项目/工作经历的完整原子卡片"""

    card_id: str = Field(description="唯一卡片ID，如 exp_01")
    project_name: str
    company: str = Field(
        description="所属公司，必须属于 hard_facts.companies 或标注为个人开源项目"
    )
    role: str
    period: str
    domain_tags: List[str] = Field(description="业务领域标签")
    context: str = Field(description="2-3句话讲清业务背景与核心痛点")
    bullets: List[AtomicBullet]
    pitfalls: List[PitfallRecord] = Field(default_factory=list)
    angle_hints: Dict[str, str] = Field(
        default_factory=dict,
        description="不同目标岗位方向的改写侧重点指令，key如 fde_solution / ai_engineering",
    )

    @field_validator("card_id")
    @classmethod
    def validate_card_id(cls, value: str) -> str:
        if not IDENTIFIER_PATTERN.match(value):
            raise ValueError(
                f"Invalid card_id '{value}': must match {IDENTIFIER_PATTERN.pattern}"
            )
        return value


class MasterProfile(BaseModel):
    """个人原子经验库根节点 (Single Source of Truth)"""

    version: str = Field(default="1.0.0")
    updated_at: str = Field(default="")
    hard_facts: HardFacts
    experiences: List[ExperienceCard]


# ==================== 编译输出与审计模型 ====================


class TailoredBullet(BaseModel):
    source_bullet_ids: List[str] = Field(
        description="引用的原始 bullet_id 列表，必须非空"
    )
    original_text: str = Field(description="原始 bullet 的核心事实摘要，用于生成 Diff")
    tailored_text: str = Field(description="对齐目标 JD 术语后的简历条目文本")
    alignment_reason: str = Field(description="简述为何这样调整措辞以匹配 JD")


class TailoredProject(BaseModel):
    source_card_id: str
    project_name: str
    company: str
    role: str
    period: str
    relevance_score: int = Field(ge=0, le=100)
    tailored_summary: str = Field(description="对齐 JD 痛点的1句话项目背景概述")
    bullets: List[TailoredBullet]


class CheatSheetItem(BaseModel):
    source_pitfall_id: str
    likely_question: str = Field(
        description="面试官针对该简历条目最可能提出的深挖问题"
    )
    recommended_answer: str = Field(
        description="基于真实踩坑与架构权衡的标准应答思路"
    )


class TailoredPackage(BaseModel):
    target_role_title: str = Field(description="从 JD 提取的目标岗位名称")
    detected_angle: str = Field(
        description="识别出的岗位核心侧重方向，如 fde_solution / ai_engineering"
    )
    overall_match_score: int = Field(ge=0, le=100)
    match_rationale: str = Field(description="匹配度核心理由与短板提示")
    greeting_pitch: str = Field(
        description="80-120字高信噪比破冰招呼语，禁绝空洞AI套话"
    )
    selected_skills: List[str] = Field(
        description="从硬性白名单中挑选的最契合技能列表"
    )
    projects: List[TailoredProject]
    interview_cheat_sheet: List[CheatSheetItem]


class AuditViolation(BaseModel):
    layer: Literal["L1_DETERMINISTIC", "L2_SEMANTIC"]
    rule_code: str = Field(
        description="如 UNVERIFIED_NUMBER / SKILL_WHITELIST / SKILL_INFLATION / INVALID_CITATION / EXAGGERATION"
    )
    detail: str
    offending_text: str


class AuditReport(BaseModel):
    passed: bool
    violations: List[AuditViolation] = Field(default_factory=list)
    checked_numbers: List[str] = Field(default_factory=list)
    checked_skills: List[str] = Field(default_factory=list)
