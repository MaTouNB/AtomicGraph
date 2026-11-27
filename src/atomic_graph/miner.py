"""Experience miner: batch extraction, incremental merge, and interactive Socratic interview."""

from __future__ import annotations

import json
from typing import Callable, Dict, List, Optional

from atomic_graph.config import MISSING_METRIC_MARKER
from atomic_graph.guardrails import extract_numeric_values
from atomic_graph.llm_client import LLMClient
from atomic_graph.schema import MasterProfile

MINER_BATCH_SYSTEM_PROMPT = """你是一个严谨的资深技术架构师与个人经验资产编译专家。
你的任务是将用户提供的【基础旧简历】与【非格式化工作笔记/复盘】，融合编译为结构化的个人原子经验库（MasterProfile JSON）。

【核心编译原则】：
1. 事实绝对保真：公司名称、职位、起止时间、学历必须严格以基础简历为准，严禁修改或脑补。
2. 原子化拆解（MECE 原则）：每段项目经历拆解为多个独立的 AtomicBullet，每条只聚焦一个核心动作与对应的技术实现。
3. 严禁编造数字：如果笔记或简历中明确给出了量化指标（如“耗时从16小时降到1.5小时”、“准确率98.2%”），必须精确提取填入 metric 字段，并将原文片段放入 raw_evidence；如果某条经历没有给出精确数字，metric 字段必须以 "[待补充量化指标] " 开头，后接客观定性描述，绝对禁止模型自己估算或编造百分比！
4. 技能分级隔离：
   - skills_core：在项目中深度落地、解决过复杂问题的核心技术栈；
   - skills_familiar：熟练使用但非核心难点的工具；
   - skills_exposed：仅在边缘环节提及或简单了解的技术，严禁归入 core。
5. 踩坑复盘提取：从笔记的故障记录、Bug 排查或选型对比中，提炼出 PitfallRecord（problem / solution / tradeoff），作为后续面试防深挖素材。
6. 多视角叙事提示（angle_hints）：针对每张项目卡片，总结出至少两个求职方向的侧重点指令（如 fde_solution 侧重业务流重构与交付效率，ai_engineering 侧重脏数据清洗、Evals评测与成本优化）。"""

MINER_INTERVIEW_SYSTEM_PROMPT = """你是一个务实、敏锐的资深技术面试官。你的目标是通过多轮简洁对话，帮用户把模糊的项目经历挖掘出高价值的【技术细节、量化指标、踩坑与架构权衡】。

【对话铁律】：
1. 每次回复最多只问 1 到 2 个最关键的追问，问题必须具体、接地气（例如：“当时长篇财报表格跨页解析错行，你们具体改了哪一步解析逻辑？”、“上线前你们用多少条测试集做的准确率评估？”）。
2. 严禁诱导用户虚构数据。如果用户表示“当时没统计具体数据”，引导用户给出客观的业务变化事实（例如“原本需要3个实习生核对一下午，后来只需1个人复核异常项”）。
3. 追问覆盖四个维度后（业务痛点、技术方案细节、客观结果指标、踩坑权衡），主动提示用户：“信息已足够丰富，您可以输入 'done' 立即编译生成原子经验库，或继续补充其他项目。”"""

MINER_MERGE_SYSTEM_PROMPT = """你是一个严谨的个人原子经验库增量合并专家。
你将收到【现有的 MasterProfile JSON】与【新增工作复盘/项目笔记】。
你的任务是将新增事实增量合并到 MasterProfile 中，输出更新后的完整 MasterProfile JSON。

【核心合并原则】：
1. 保留历史 ID 不变：已有的 ExperienceCard.card_id、AtomicBullet.bullet_id、PitfallRecord.pitfall_id 必须原样保留，禁止删除或重命名已有条目。
2. 智能归类：若新增笔记属于已有项目，在对应卡片中追加新的 AtomicBullet 或 PitfallRecord（按序生成新的 bullet_id / pitfall_id）；若属于全新项目，则新增一张 ExperienceCard。
3. 严禁编造数字：如果新增笔记未提供精确量化指标，新条目的 metric 字段必须以 "[待补充量化指标] " 开头，后接客观定性描述。
4. 技能分级审慎更新：仅在笔记明确证明某项技能深度落地时才加入 skills_core，边缘了解的技术仅归入 skills_exposed。"""


def _enforce_missing_metric_markers(profile: MasterProfile) -> MasterProfile:
    """Deterministically tag bullets lacking numeric metrics with [待补充量化指标]."""
    for card in profile.experiences:
        for bullet in card.bullets:
            metric = bullet.metric.strip()
            if not metric:
                bullet.metric = f"{MISSING_METRIC_MARKER} 待补充客观结果描述"
            elif MISSING_METRIC_MARKER not in metric and not extract_numeric_values(metric):
                bullet.metric = f"{MISSING_METRIC_MARKER} {metric}"
    return profile


def _bump_patch_version(version: str) -> str:
    parts = version.strip().split(".")
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        return f"{parts[0]}.{parts[1]}.{int(parts[2]) + 1}"
    return version


def compile_from_raw(
    base_resume: str,
    raw_notes: str,
    llm: LLMClient,
) -> MasterProfile:
    """Fuse an old resume and unstructured work notes into a structured MasterProfile."""
    user_prompt = (
        "请将以下【基础旧简历】与【非格式化工作笔记/复盘】融合编译为 MasterProfile JSON：\n\n"
        "<<<BASE_RESUME>>>\n"
        f"{base_resume.strip()}\n"
        "<<<END_BASE_RESUME>>>\n\n"
        "<<<RAW_NOTES>>>\n"
        f"{raw_notes.strip()}\n"
        "<<<END_RAW_NOTES>>>"
    )
    profile = llm.chat_structured(
        system_prompt=MINER_BATCH_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_model=MasterProfile,
        temperature=0.15,
    )
    return _enforce_missing_metric_markers(profile)


def merge_incremental_notes(
    existing_profile: MasterProfile,
    new_notes: str,
    llm: LLMClient,
) -> MasterProfile:
    """Incrementally merge new work notes into an existing MasterProfile while preserving IDs."""
    user_prompt = (
        "请将以下【新增工作笔记】增量合并至【现有 MasterProfile JSON】，"
        "务必保留所有已有 card_id 和 bullet_id 不变：\n\n"
        "<<<EXISTING_PROFILE_JSON>>>\n"
        f"{json.dumps(existing_profile.model_dump(), ensure_ascii=False, indent=2)}\n"
        "<<<END_EXISTING_PROFILE_JSON>>>\n\n"
        "<<<NEW_NOTES>>>\n"
        f"{new_notes.strip()}\n"
        "<<<END_NEW_NOTES>>>"
    )
    merged = llm.chat_structured(
        system_prompt=MINER_MERGE_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        response_model=MasterProfile,
        temperature=0.15,
    )

    # Safeguard: ensure no previously existing experience cards were dropped
    merged_card_ids = {c.card_id for c in merged.experiences}
    for old_card in existing_profile.experiences:
        if old_card.card_id not in merged_card_ids:
            merged.experiences.append(old_card.model_copy(deep=True))
        else:
            # Ensure existing bullets in matching card were not dropped
            target_card = next(c for c in merged.experiences if c.card_id == old_card.card_id)
            existing_bids = {b.bullet_id for b in target_card.bullets}
            for old_bullet in old_card.bullets:
                if old_bullet.bullet_id not in existing_bids:
                    target_card.bullets.insert(0, old_bullet.model_copy(deep=True))

    if merged.version == existing_profile.version:
        merged.version = _bump_patch_version(existing_profile.version)

    return _enforce_missing_metric_markers(merged)


def run_interactive_interview(
    initial_text: str,
    llm: LLMClient,
    input_fn: Callable[[str], str] = input,
    output_fn: Callable[[str], None] = print,
    existing_profile: Optional[MasterProfile] = None,
    max_turns: int = 12,
) -> MasterProfile:
    """Run a multi-turn CLI Socratic interview and compile the transcript on 'done'."""
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": MINER_INTERVIEW_SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                "以下是我目前整理的项目背景/初稿，请作为资深技术面试官开始追问：\n\n"
                f"{initial_text.strip() or '我近期负责过一个大模型业务落地项目，希望梳理成原子经验库。'}"
            ),
        },
    ]

    transcript_lines: List[str] = [f"[初始素材]\n{initial_text.strip()}"]

    for _turn in range(max_turns):
        question = llm.chat_text(messages, temperature=0.2)
        messages.append({"role": "assistant", "content": question})
        output_fn(f"\n[面试官] {question}\n")
        transcript_lines.append(f"[面试官] {question}")

        try:
            user_reply = input_fn("[你的回答 (输入 done 结束并编译)] > ").strip()
        except EOFError:
            user_reply = "done"

        if user_reply.lower() in {"done", "exit", "quit", "完成"}:
            break

        if not user_reply:
            continue

        messages.append({"role": "user", "content": user_reply})
        transcript_lines.append(f"[候选人] {user_reply}")

    full_notes = "\n\n".join(transcript_lines)
    if existing_profile is not None:
        return merge_incremental_notes(existing_profile, full_notes, llm)
    return compile_from_raw(base_resume=initial_text, raw_notes=full_notes, llm=llm)
