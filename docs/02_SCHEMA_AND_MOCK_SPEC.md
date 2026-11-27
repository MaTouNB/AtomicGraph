# 02 — 数据模型规范与 Mock 数据集说明（Schema & Mocks）

## 1. 核心 Pydantic v2 数据模型 (`src/atomic_graph/schema.py`)

Agent 必须严格按照以下字段名称与类型实现 `schema.py`，以确保与 `mocks/golden_master_profile.yaml` 及所有单元测试 100% 兼容。

```python
from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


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
    focus_tag: str = Field(description="能力标签，如：业务链路重构 / 脏数据治理 / 评测与防幻觉 / 成本优化")
    action: str = Field(description="具体执行或主导的动作")
    tech_detail: str = Field(description="落地的具体技术方案、架构或工具链")
    metric: str = Field(description="真实量化结果；无精确数字时写定性客观结果，严禁编造")
    raw_evidence: str = Field(description="支撑该条目的原始素材依据，用于防幻觉溯源审计")


class PitfallRecord(BaseModel):
    """踩坑与权衡记录：不印在简历上，用于生成面试防深挖指南"""
    pitfall_id: str = Field(description="唯一编号，如 exp01_p1")
    problem: str = Field(description="遇到的具体技术瓶颈或业务脏数据问题")
    solution: str = Field(description="最终采用的工程解决方案")
    tradeoff: str = Field(description="为什么选A不选B的架构权衡")


class ExperienceCard(BaseModel):
    """单段项目/工作经历的完整原子卡片"""
    card_id: str = Field(description="唯一卡片ID，如 exp_01")
    project_name: str
    company: str = Field(description="所属公司，必须属于 hard_facts.companies 或标注为个人开源项目")
    role: str
    period: str
    domain_tags: List[str] = Field(description="业务领域标签")
    context: str = Field(description="2-3句话讲清业务背景与核心痛点")
    bullets: List[AtomicBullet]
    pitfalls: List[PitfallRecord] = Field(default_factory=list)
    angle_hints: Dict[str, str] = Field(
        default_factory=dict,
        description="不同目标岗位方向的改写侧重点指令，key如 fde_solution / ai_engineering"
    )


class MasterProfile(BaseModel):
    """个人原子经验库根节点 (Single Source of Truth)"""
    version: str = Field(default="1.0.0")
    updated_at: str = Field(default="")
    hard_facts: HardFacts
    experiences: List[ExperienceCard]


# ==================== 编译输出与审计模型 ====================

class TailoredBullet(BaseModel):
    source_bullet_ids: List[str] = Field(description="引用的原始 bullet_id 列表，必须非空")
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
    likely_question: str = Field(description="面试官针对该简历条目最可能提出的深挖问题")
    recommended_answer: str = Field(description="基于真实踩坑与架构权衡的标准应答思路")


class TailoredPackage(BaseModel):
    target_role_title: str = Field(description="从 JD 提取的目标岗位名称")
    detected_angle: str = Field(description="识别出的岗位核心侧重方向，如 fde_solution / ai_engineering")
    overall_match_score: int = Field(ge=0, le=100)
    match_rationale: str = Field(description="匹配度核心理由与短板提示")
    greeting_pitch: str = Field(description="80-120字高信噪比破冰招呼语，禁绝空洞AI套话")
    selected_skills: List[str] = Field(description="从硬性白名单中挑选的最契合技能列表")
    projects: List[TailoredProject]
    interview_cheat_sheet: List[CheatSheetItem]


class AuditViolation(BaseModel):
    layer: Literal["L1_DETERMINISTIC", "L2_SEMANTIC"]
    rule_code: str = Field(description="如 UNVERIFIED_NUMBER / SKILL_WHITELIST / SKILL_INFLATION / INVALID_CITATION / EXAGGERATION")
    detail: str
    offending_text: str


class AuditReport(BaseModel):
    passed: bool
    violations: List[AuditViolation] = Field(default_factory=list)
    checked_numbers: List[str] = Field(default_factory=list)
    checked_skills: List[str] = Field(default_factory=list)
```

---

## 2. YAML 持久化与版本快照规范 (`src/atomic_graph/storage.py`)

1. **存储路径**：默认读取和写入 `data/master_profile.yaml`。
2. **自动快照机制**：
   - 每次调用 `save_master_profile(profile: MasterProfile, path: Path)` 时：
     - 如果目标文件已存在，先将其原封不动复制到 `data/history/master_profile_{YYYYMMDD_HHMMSS}.yaml`。
     - 自动更新 `profile.updated_at` 为当前 ISO 时间戳。
     - 使用 `yaml.safe_dump(profile.model_dump(), f, allow_unicode=True, sort_keys=False)` 写入。
3. **黄金样本校验**：
   - `mocks/golden_master_profile.yaml` 必须能直接通过 `MasterProfile.model_validate(yaml.safe_load(...))` 验证，无任何报错。

---

## 3. 内置 Mock 数据集说明 (`mocks/`)

为了确保 Agent 在开发阶段无需依赖真实个人隐私数据即可完成全链路开发与自动化测试，本套件在 `mocks/` 目录下提供了 5 个完整数据文件：

| 文件路径 | 用途 | 关键测试点 |
| :--- | :--- | :--- |
| `mocks/mock_base_resume.txt` | 模拟旧版静态简历 | 提供基础骨架（姓名：林默，城市：武汉，公司：星辰企服咨询有限公司，学历及两段粗略项目描述）。 |
| `mocks/mock_raw_notes.txt` | 模拟非格式化开发笔记与复盘 | 包含未写入旧简历的真实量化指标（如单份尽调耗时从 16 小时降至 1.5 小时、Token 成本从 ¥1.85 降至 ¥0.24）、技术细节（PDF 跨页表格合并、120 份黄金评测集）及踩坑记录。 |
| `mocks/golden_master_profile.yaml` | 期望的标准原子经验库成品 | 已完整结构化的 `MasterProfile` 实例，供 `compiler`、`guardrails`、`renderer` 和 `ui` 直接加载测试。 |
| `mocks/mock_jd_fde.txt` | 测试 JD #1（AI 解决方案/FDE 岗） | 侧重“理解金融/咨询业务流、重构交付SOP、非标文档解析与客户价值落地”，用于验证系统优先选择 `fde_solution` 视角并前置尽调交付条目。 |
| `mocks/mock_jd_ai_eng.txt` | 测试 JD #2（AI 工程化与评测岗） | 侧重“Evals 评测基准搭建、数据清洗管道、防幻觉护栏与推理成本优化”，用于验证同一份原子库切换至 `ai_engineering` 视角并前置工程治理条目。 |
