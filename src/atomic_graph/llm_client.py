"""OpenAI-compatible LLM client with structured outputs, retries, and offline mock support."""

from __future__ import annotations

import json
import re
from typing import Any, Callable, Dict, List, Optional, Type, TypeVar

from openai import OpenAI
from pydantic import BaseModel, ValidationError

from atomic_graph.config import Settings, get_settings

T = TypeVar("T", bound=BaseModel)

StructuredMockHandler = Callable[[str, str, Type[BaseModel]], Any]
ChatMockHandler = Callable[[List[Dict[str, str]]], str]

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


def _extract_json_text(raw: str) -> str:
    """Strip optional markdown code fences and isolate a JSON object payload."""
    text = raw.strip()
    match = _JSON_FENCE_RE.search(text)
    if match:
        text = match.group(1).strip()
    if not text.startswith("{"):
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    return text


class LLMClient:
    """Thin OpenAI-compatible client supporting Pydantic structured outputs and mock injection."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        temperature: float = 0.15,
        mock_handler: Optional[StructuredMockHandler] = None,
        chat_mock_handler: Optional[ChatMockHandler] = None,
        max_retries: int = 2,
        is_offline_demo: bool = False,
    ) -> None:
        self.api_key = api_key or ""
        self.base_url = base_url or "https://api.openai.com/v1"
        self.model = model or "gpt-4o-mini"
        self.temperature = temperature
        self.mock_handler = mock_handler
        self.chat_mock_handler = chat_mock_handler
        self.max_retries = max_retries
        self.is_offline_demo = is_offline_demo
        self._client: Optional[OpenAI] = None

    @property
    def is_mock(self) -> bool:
        """Return True if this client uses a mock or offline demo handler."""
        return self.mock_handler is not None or self.is_offline_demo

    def _get_openai_client(self) -> OpenAI:
        if self._client is None:
            if not self.api_key.strip():
                raise ValueError(
                    "LLM_API_KEY is not configured. Set LLM_API_KEY in .env or environment, "
                    "or use an offline mock handler."
                )
            self._client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        return self._client

    def chat_structured(
        self,
        system_prompt: str,
        user_prompt: str,
        response_model: Type[T],
        temperature: Optional[float] = None,
    ) -> T:
        """Invoke the LLM and validate the JSON response into ``response_model``."""
        if self.mock_handler is not None:
            result = self.mock_handler(system_prompt, user_prompt, response_model)
            if isinstance(result, response_model):
                return result
            if isinstance(result, str):
                return response_model.model_validate_json(_extract_json_text(result))
            return response_model.model_validate(result)

        client = self._get_openai_client()
        temp = self.temperature if temperature is None else temperature
        schema_json = json.dumps(response_model.model_json_schema(), ensure_ascii=False)
        enriched_system = (
            f"{system_prompt}\n\n"
            "你必须严格只返回一个合法的 JSON 对象（不要输出额外解释或 Markdown 代码块），"
            f"并完全符合以下 JSON Schema：\n{schema_json}"
        )

        messages: List[Dict[str, str]] = [
            {"role": "system", "content": enriched_system},
            {"role": "user", "content": user_prompt},
        ]

        last_error: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            response = client.chat.completions.create(
                model=self.model,
                messages=messages,  # type: ignore[arg-type]
                temperature=temp,
                response_format={"type": "json_object"},
            )
            content = response.choices[0].message.content or ""
            cleaned = _extract_json_text(content)
            try:
                return response_model.model_validate_json(cleaned)
            except (ValidationError, ValueError) as exc:
                last_error = exc
                if attempt >= self.max_retries:
                    break
                messages.append({"role": "assistant", "content": content})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"你的 JSON 输出未通过 Schema 校验，错误如下：\n{exc}\n"
                            "请严格修复并仅输出合法的 JSON 对象。"
                        ),
                    }
                )

        raise RuntimeError(
            f"LLM structured output failed validation for {response_model.__name__}: {last_error}"
        ) from last_error

    def chat_text(
        self,
        messages: List[Dict[str, str]],
        temperature: Optional[float] = None,
    ) -> str:
        """Run a plain multi-turn text conversation (used for interactive interviews)."""
        if self.chat_mock_handler is not None:
            return self.chat_mock_handler(messages)

        client = self._get_openai_client()
        temp = self.temperature if temperature is None else temperature
        response = client.chat.completions.create(
            model=self.model,
            messages=messages,  # type: ignore[arg-type]
            temperature=temp,
        )
        return (response.choices[0].message.content or "").strip()

    @classmethod
    def from_settings(
        cls,
        settings: Optional[Settings] = None,
        allow_offline_demo: bool = False,
    ) -> "LLMClient":
        """Build an LLMClient from environment settings, with optional offline demo fallback."""
        cfg = settings or get_settings()
        if cfg.has_real_api_key:
            return cls(
                api_key=cfg.llm_api_key,
                base_url=cfg.llm_base_url,
                model=cfg.llm_model,
                temperature=cfg.llm_temperature,
            )

        if allow_offline_demo:
            return cls(
                model="offline-deterministic-demo",
                temperature=cfg.llm_temperature,
                mock_handler=_offline_demo_structured_handler,
                chat_mock_handler=_offline_demo_chat_handler,
                is_offline_demo=True,
            )

        return cls(
            api_key="",
            base_url=cfg.llm_base_url,
            model=cfg.llm_model,
            temperature=cfg.llm_temperature,
        )


# ==================== Offline Deterministic Demo Handlers ====================


def _extract_embedded_json(text: str, start_marker: str, end_marker: str) -> Optional[Dict[str, Any]]:
    start_idx = text.find(start_marker)
    if start_idx == -1:
        return None
    start_idx += len(start_marker)
    end_idx = text.find(end_marker, start_idx)
    block = text[start_idx:end_idx] if end_idx != -1 else text[start_idx:]
    try:
        return json.loads(_extract_json_text(block))
    except json.JSONDecodeError:
        return None


def _extract_section(text: str, start_marker: str, end_marker: str) -> str:
    start_idx = text.find(start_marker)
    if start_idx == -1:
        return ""
    start_idx += len(start_marker)
    end_idx = text.find(end_marker, start_idx)
    return (text[start_idx:end_idx] if end_idx != -1 else text[start_idx:]).strip()


def _detect_role_title(jd_text: str) -> str:
    for line in jd_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        for prefix in ("岗位名称：", "岗位名称:", "职位名称：", "职位名称:", "职位：", "Role:", "Title:"):
            if stripped.startswith(prefix):
                return stripped[len(prefix) :].strip()
        return stripped[:60]
    return "目标 AI 岗位"


def _detect_angle(jd_text: str) -> str:
    lower = jd_text.lower()
    ai_eng_keywords = ("evals", "评测", "guardrails", "护栏", "model routing", "分级路由", "成本优化", "清洗管道", "fastapi", "ai engineering")
    fde_keywords = ("fde", "forward deployed", "解决方案", "sop", "交付", "业务场景", "咨询", "尽调", "客户")
    ai_score = sum(1 for kw in ai_eng_keywords if kw in lower)
    fde_score = sum(1 for kw in fde_keywords if kw in lower)
    if ai_score > fde_score:
        return "ai_engineering"
    return "fde_solution"


def _offline_compile_tailored_package(user_prompt: str) -> Dict[str, Any]:
    from atomic_graph.schema import MasterProfile

    profile_dict = _extract_embedded_json(user_prompt, "<<<MASTER_PROFILE_JSON>>>", "<<<END_MASTER_PROFILE_JSON>>>")
    jd_text = _extract_section(user_prompt, "<<<TARGET_JD>>>", "<<<END_TARGET_JD>>>")

    if profile_dict is None:
        raise ValueError("Offline demo handler could not locate embedded MasterProfile JSON.")

    profile = MasterProfile.model_validate(profile_dict)
    hf = profile.hard_facts
    role_title = _detect_role_title(jd_text)
    angle = _detect_angle(jd_text)

    jd_lower = jd_text.lower()

    # Select skills strictly from the whitelist, prioritizing JD matches and core skills
    allowed_ordered = list(dict.fromkeys(hf.skills_core + hf.skills_familiar))
    selected_skills = [s for s in allowed_ordered if any(tok in jd_lower for tok in re.split(r"[/()（）\s]+", s.lower()) if len(tok) >= 2)]
    for core_skill in hf.skills_core:
        if core_skill not in selected_skills:
            selected_skills.append(core_skill)
    selected_skills = selected_skills[:8]

    # Rank experiences & bullets by JD angle and keyword overlap
    tailored_projects: List[Dict[str, Any]] = []
    cheat_sheet: List[Dict[str, Any]] = []

    for card in profile.experiences[:3]:
        def _bullet_score(b: Any) -> int:
            blob = f"{b.focus_tag} {b.action} {b.tech_detail} {b.metric}".lower()
            score = 0
            if angle == "fde_solution":
                for kw in ("sop", "业务", "交付", "链路", "尽调", "溯源", "16"):
                    if kw in blob:
                        score += 10
            else:
                for kw in ("evals", "评测", "guardrails", "护栏", "路由", "routing", "成本", "98.2", "87"):
                    if kw in blob:
                        score += 10
            for token in ("python", "fastapi", "schema", "pdf", "表格", "校验", "准确"):
                if token in jd_lower and token in blob:
                    score += 3
            return score

        ranked_bullets = sorted(card.bullets, key=_bullet_score, reverse=True)[:4]
        t_bullets: List[Dict[str, Any]] = []

        for b in ranked_bullets:
            original_summary = f"{b.action}；{b.tech_detail}；结果：{b.metric}"
            if angle == "fde_solution":
                tailored_text = f"面向垂直业务交付场景，{b.action}；通过{b.tech_detail}，{b.metric}。"
                reason = "结合 FDE/解决方案视角，前置业务 SOP 重构、合规可追溯与交付人效指标"
            else:
                tailored_text = f"围绕生产级 AI 工程化目标，{b.action}；基于{b.tech_detail}，{b.metric}。"
                reason = "结合 AI Engineering & Evals 视角，突出数据解析管道、评测护栏与推理成本工程指标"
            t_bullets.append(
                {
                    "source_bullet_ids": [b.bullet_id],
                    "original_text": original_summary,
                    "tailored_text": tailored_text,
                    "alignment_reason": reason,
                }
            )

        summary_hint = card.angle_hints.get(angle) or card.context.strip().splitlines()[0]
        tailored_summary = f"{card.context.strip()}"
        if angle == "fde_solution":
            tailored_summary = f"聚焦企业服务与强合规交付场景：{card.context.strip()}"
        elif angle == "ai_engineering":
            tailored_summary = f"聚焦生产级大模型工程落地与评测优化：{card.context.strip()}"
        _ = summary_hint

        tailored_projects.append(
            {
                "source_card_id": card.card_id,
                "project_name": card.project_name,
                "company": card.company,
                "role": card.role,
                "period": card.period,
                "relevance_score": 92 if angle == "fde_solution" else 90,
                "tailored_summary": tailored_summary,
                "bullets": t_bullets,
            }
        )

        for pitfall in card.pitfalls:
            cheat_sheet.append(
                {
                    "source_pitfall_id": pitfall.pitfall_id,
                    "likely_question": f"在「{card.project_name}」中，遇到“{pitfall.problem}”时你们具体是如何解决并做技术取舍的？",
                    "recommended_answer": f"解决路径：{pitfall.solution}。架构权衡：{pitfall.tradeoff}。",
                }
            )

    top_metric = ""
    if tailored_projects and tailored_projects[0]["bullets"]:
        first_bid = tailored_projects[0]["bullets"][0]["source_bullet_ids"][0]
        for b in profile.experiences[0].bullets:
            if b.bullet_id == first_bid:
                top_metric = b.metric
                break

    if angle == "fde_solution":
        greeting = (
            f"您好，看到贵司在招{role_title}，非常关注长文档非标业务流落地与防幻觉溯源。"
            f"我在星辰企服落地过企业投融资尽调自动化系统，{top_metric}，期待与您交流细节。"
        )
        rationale = (
            "候选人具备强合规金融/咨询场景的一线 SOP 拆解与非标文档自动化交付经验，"
            "与 FDE 岗位高度匹配；短板提示：Docker/Vue 仅为一般了解，面试中应聚焦 Python 与 AI 工作流核心能力。"
        )
    else:
        greeting = (
            f"您好，看到贵司在招{role_title}，很认同对 Evals、Guardrails 与成本治理的重视。"
            f"我在生产环境构建过评测基准与模型路由，{top_metric}，希望能进一步沟通。"
        )
        rationale = (
            "候选人在黄金测试集评测（Evals）、确定性校验护栏与模型分级降本方面具备完整生产实战，"
            "与 AI 工程化岗位高度契合；短板提示：Docker 仅为基础打包经验，不宜过度承诺云原生深度运维。"
        )

    return {
        "target_role_title": role_title,
        "detected_angle": angle,
        "overall_match_score": 91 if angle == "fde_solution" else 89,
        "match_rationale": rationale,
        "greeting_pitch": greeting,
        "selected_skills": selected_skills,
        "projects": tailored_projects,
        "interview_cheat_sheet": cheat_sheet,
    }


def _offline_demo_structured_handler(
    system_prompt: str,
    user_prompt: str,
    response_model: Type[BaseModel],
) -> Any:
    """Deterministic offline handler used when no LLM_API_KEY is configured."""
    model_name = response_model.__name__
    if model_name == "TailoredPackage":
        return _offline_compile_tailored_package(user_prompt)

    if model_name == "AuditReport":
        return {
            "passed": True,
            "violations": [],
            "checked_numbers": [],
            "checked_skills": [],
        }

    if model_name == "MasterProfile":
        from atomic_graph.config import MISSING_METRIC_MARKER

        existing = _extract_embedded_json(user_prompt, "<<<EXISTING_PROFILE_JSON>>>", "<<<END_EXISTING_PROFILE_JSON>>>")
        if existing is not None:
            notes = _extract_section(user_prompt, "<<<NEW_NOTES>>>", "<<<END_NEW_NOTES>>>")
            if existing.get("experiences"):
                card = existing["experiences"][0]
                next_idx = len(card.get("bullets", [])) + 1
                prefix = card["card_id"].replace("_", "")
                metric_val = f"{MISSING_METRIC_MARKER} {notes[:80].strip() or '新增工作实践记录'}"
                card["bullets"].append(
                    {
                        "bullet_id": f"{prefix}_b{next_idx}",
                        "focus_tag": "增量经验补充",
                        "action": "整理并沉淀新增项目实践细节",
                        "tech_detail": notes[:160].strip() or "补充工程方案细节",
                        "metric": metric_val,
                        "raw_evidence": notes[:240].strip() or "用户增量笔记",
                    }
                )
            return existing

        # Basic fallback extraction from raw resume + notes
        raw_notes = _extract_section(user_prompt, "<<<RAW_NOTES>>>", "<<<END_RAW_NOTES>>>")
        base_resume = _extract_section(user_prompt, "<<<BASE_RESUME>>>", "<<<END_BASE_RESUME>>>")
        first_line = next((ln.strip() for ln in base_resume.splitlines() if ln.strip()), "未命名候选人")
        has_16 = "16" in raw_notes and "1.5" in raw_notes
        metric_text = (
            "将单份初步尽调底稿耗时从 16 小时缩短至 1.5 小时"
            if has_16
            else f"{MISSING_METRIC_MARKER} 显著减少人工整理与核对工作量"
        )
        return {
            "version": "1.0.0",
            "updated_at": "",
            "hard_facts": {
                "name": first_line[:20],
                "city": "武汉" if "武汉" in base_resume else "未知",
                "phone": "",
                "email": "",
                "education": [
                    {
                        "school": "武汉理工大学" if "武汉理工大学" in base_resume else "待补充院校",
                        "degree": "本科",
                        "major": "软件工程" if "软件工程" in base_resume else "待补充专业",
                        "period": "2019.09 - 2023.06",
                    }
                ],
                "companies": ["星辰企服咨询有限公司" if "星辰企服咨询有限公司" in base_resume else "待补充公司"],
                "roles": ["AI开发工程师"],
                "skills_core": ["Python", "FastAPI"],
                "skills_familiar": ["LangChain", "SQL"],
                "skills_exposed": ["Docker", "Vue"],
            },
            "experiences": [
                {
                    "card_id": "exp_01",
                    "project_name": "AI 文档自动化处理工作流",
                    "company": "星辰企服咨询有限公司" if "星辰企服咨询有限公司" in base_resume else "待补充公司",
                    "role": "AI开发工程师",
                    "period": "2024.07 - 至今",
                    "domain_tags": ["AI工程化", "文档解析"],
                    "context": (base_resume[:140] or "离线模式提取的项目背景").replace("\n", " "),
                    "bullets": [
                        {
                            "bullet_id": "exp01_b1",
                            "focus_tag": "自动化工作流",
                            "action": "搭建基于大模型的非标文档解析与结构化信息抽取流程",
                            "tech_detail": "结合版面解析与强约束 JSON Schema 抽取核心字段",
                            "metric": metric_text,
                            "raw_evidence": (raw_notes[:200] or base_resume[:200]).replace("\n", " "),
                        }
                    ],
                    "pitfalls": [],
                    "angle_hints": {
                        "fde_solution": "突出业务流程拆解与交付提效",
                        "ai_engineering": "突出结构化抽取、评测与护栏机制",
                    },
                }
            ],
        }

    raise ValueError(f"Unsupported response_model for offline demo handler: {model_name}")


def _offline_demo_chat_handler(messages: List[Dict[str, str]]) -> str:
    user_turns = sum(1 for m in messages if m.get("role") == "user")
    if user_turns <= 1:
        return (
            "1. 在这个项目里，最棘手的数据或业务边界问题是什么？你们具体改了哪一步处理逻辑？\n"
            "2. 方案上线前后有哪些客观的耗时、准确率或成本变化（若无精确数字，可描述人工复核方式的变化）？"
        )
    if user_turns == 2:
        return (
            "1. 当时为什么选择这套技术方案，而没有采用更重或更轻的替代方案（核心 Tradeoff 是什么）？\n"
            "2. 如果信息已足够丰富，您可以输入 'done' 立即编译生成原子经验库，或继续补充其他项目。"
        )
    return "信息已足够丰富，您可以输入 'done' 立即编译生成原子经验库，或继续补充其他项目。"
