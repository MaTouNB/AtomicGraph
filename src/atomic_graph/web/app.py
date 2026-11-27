"""FastAPI local visual workbench for AtomicGraph."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from atomic_graph.compiler import HallucinationAuditError, compile_tailored_resume
from atomic_graph.config import OUTPUT_DIR, PROFILE_PATH, get_settings, resolve_mocks_dir
from atomic_graph.llm_client import LLMClient
from atomic_graph.renderer import (
    export_cheat_sheet,
    export_diff_report,
    export_html_resume,
    export_markdown_resume,
    export_pdf_resume,
    save_package_bundle,
)
from atomic_graph.schema import AuditReport, TailoredPackage
from atomic_graph.storage import (
    find_missing_metrics,
    list_history_snapshots,
    load_master_profile,
)

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


class CompileRequest(BaseModel):
    jd_text: str = Field(min_length=5, description="目标岗位 JD 原文")
    max_retries: int = Field(default=2, ge=0, le=5)
    enable_llm_judge: bool = Field(default=True)


class ExportRequest(BaseModel):
    package: TailoredPackage
    audit_report: AuditReport


class ExportPdfRequest(BaseModel):
    package: TailoredPackage


def _load_sample_jds() -> List[Dict[str, str]]:
    mocks_dir = resolve_mocks_dir()
    samples: List[Dict[str, str]] = []
    candidates = [
        ("fde", "FDE / AI 解决方案架构师 JD", mocks_dir / "mock_jd_fde.txt"),
        ("ai_eng", "AI 工程化与 Evals 评测 JD", mocks_dir / "mock_jd_ai_eng.txt"),
    ]
    for key, label, path in candidates:
        if path.exists():
            samples.append(
                {
                    "key": key,
                    "label": label,
                    "content": path.read_text(encoding="utf-8"),
                }
            )
    return samples


def create_app(
    profile_path: Path = PROFILE_PATH,
    output_dir: Path = OUTPUT_DIR,
    llm_client: Optional[LLMClient] = None,
) -> FastAPI:
    """Create and configure the AtomicGraph FastAPI application."""
    web_app = FastAPI(
        title="AtomicGraph — 原子经验库与防幻觉简历编译工作台",
        version="0.1.0",
    )
    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    resolved_profile_path = Path(profile_path)
    resolved_output_dir = Path(output_dir)

    def _get_llm() -> LLMClient:
        if llm_client is not None:
            return llm_client
        settings = get_settings()
        return LLMClient.from_settings(settings=settings, allow_offline_demo=True)

    @web_app.get("/", response_class=HTMLResponse)
    async def index(request: Request) -> HTMLResponse:
        return templates.TemplateResponse(
            request=request,
            name="index.html",
            context={"title": "AtomicGraph — 原子经验库与防幻觉简历编译工作台"},
        )

    @web_app.get("/api/profile")
    async def get_profile() -> Dict[str, Any]:
        if not resolved_profile_path.exists():
            raise HTTPException(
                status_code=404,
                detail=f"未找到经验库文件 {resolved_profile_path}，请先运行 `atomic-graph init --use-mock`。",
            )
        profile = load_master_profile(resolved_profile_path)
        missing = find_missing_metrics(profile)
        history_count = len(list_history_snapshots(resolved_profile_path.parent / "history"))
        return {
            "profile": profile.model_dump(),
            "stats": {
                "version": profile.version,
                "updated_at": profile.updated_at,
                "card_count": len(profile.experiences),
                "bullet_count": sum(len(c.bullets) for c in profile.experiences),
                "pitfall_count": sum(len(c.pitfalls) for c in profile.experiences),
                "missing_metrics_count": len(missing),
                "history_count": history_count,
            },
            "missing_metrics": [
                {"card_id": c, "bullet_id": b, "metric": m} for c, b, m in missing
            ],
        }

    @web_app.get("/api/sample-jds")
    async def get_sample_jds() -> Dict[str, Any]:
        return {"samples": _load_sample_jds()}

    @web_app.post("/api/compile")
    async def compile_jd(payload: CompileRequest) -> Dict[str, Any]:
        if not resolved_profile_path.exists():
            raise HTTPException(
                status_code=404,
                detail=f"未找到经验库文件 {resolved_profile_path}，请先初始化经验库。",
            )
        profile = load_master_profile(resolved_profile_path)
        llm = _get_llm()
        engine_mode = "offline_demo" if llm.is_offline_demo else "live_llm"

        try:
            package, report = compile_tailored_resume(
                jd_text=payload.jd_text,
                profile=profile,
                llm=llm,
                max_retries=payload.max_retries,
                enable_llm_judge=payload.enable_llm_judge,
            )
        except HallucinationAuditError as exc:
            return {
                "passed": False,
                "engine_mode": engine_mode,
                "error": str(exc),
                "package": None,
                "audit_report": exc.report.model_dump(),
                "resume_html": "",
                "resume_md": "",
                "diff_md": "",
                "cheat_sheet_md": "",
            }

        return {
            "passed": report.passed,
            "engine_mode": engine_mode,
            "error": None,
            "package": package.model_dump(),
            "audit_report": report.model_dump(),
            "resume_html": export_html_resume(package, profile),
            "resume_md": export_markdown_resume(package, profile),
            "diff_md": export_diff_report(package, report),
            "cheat_sheet_md": export_cheat_sheet(package),
        }

    @web_app.post("/api/export")
    async def export_bundle(payload: ExportRequest) -> Dict[str, Any]:
        if not resolved_profile_path.exists():
            raise HTTPException(
                status_code=404,
                detail=f"未找到经验库文件 {resolved_profile_path}。",
            )
        profile = load_master_profile(resolved_profile_path)
        written = save_package_bundle(
            package=payload.package,
            report=payload.audit_report,
            profile=profile,
            out_dir=resolved_output_dir,
        )
        return {
            "status": "ok",
            "out_dir": str(resolved_output_dir),
            "files": {k: str(v) for k, v in written.items()},
        }

    @web_app.post("/api/export-pdf")
    async def export_pdf(payload: ExportPdfRequest) -> Response:
        if not resolved_profile_path.exists():
            raise HTTPException(
                status_code=404,
                detail=f"未找到经验库文件 {resolved_profile_path}。",
            )
        profile = load_master_profile(resolved_profile_path)
        pdf_out_path = resolved_output_dir / "tailored_resume.pdf"
        try:
            pdf_bytes = export_pdf_resume(
                package=payload.package,
                profile=profile,
                out_path=pdf_out_path,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        safe_role = re.sub(r'[\\/:*?"<>|\s]+', "_", payload.package.target_role_title).strip("_")[:40]
        filename = f"{profile.hard_facts.name}_{safe_role or '定制简历'}.pdf"
        encoded_filename = quote(filename)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f"attachment; filename=\"tailored_resume.pdf\"; filename*=UTF-8''{encoded_filename}"
            },
        )

    return web_app


app = create_app()
