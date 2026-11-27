"""Milestone 3 tests: Miner (batch, merge, interview), Renderer, and CLI smoke tests."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Type

from pydantic import BaseModel
from typer.testing import CliRunner

from atomic_graph.cli import app
from atomic_graph.compiler import compile_tailored_resume
from atomic_graph.config import MISSING_METRIC_MARKER
from atomic_graph.llm_client import LLMClient
from atomic_graph.miner import (
    compile_from_raw,
    merge_incremental_notes,
    run_interactive_interview,
)
from atomic_graph.renderer import (
    export_cheat_sheet,
    export_diff_report,
    export_html_resume,
    export_markdown_resume,
    save_package_bundle,
)
from atomic_graph.schema import AtomicBullet, MasterProfile
from atomic_graph.storage import find_missing_metrics, load_master_profile

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLDEN_PROFILE_PATH = REPO_ROOT / "mocks" / "golden_master_profile.yaml"
MOCK_BASE_RESUME_PATH = REPO_ROOT / "mocks" / "mock_base_resume.txt"
MOCK_RAW_NOTES_PATH = REPO_ROOT / "mocks" / "mock_raw_notes.txt"
MOCK_JD_FDE_PATH = REPO_ROOT / "mocks" / "mock_jd_fde.txt"


def test_compile_from_raw_marks_missing_metrics() -> None:
    """Bullets without numeric metrics must be auto-tagged with [待补充量化指标]."""
    base_resume = MOCK_BASE_RESUME_PATH.read_text(encoding="utf-8")
    raw_notes = MOCK_RAW_NOTES_PATH.read_text(encoding="utf-8")
    golden = load_master_profile(GOLDEN_PROFILE_PATH)

    def mock_miner(system_prompt: str, user_prompt: str, response_model: Type[BaseModel]) -> Any:
        assert response_model is MasterProfile
        assert "星辰企服咨询有限公司" in user_prompt
        result = golden.model_copy(deep=True)
        # Simulate one bullet where model returned only a qualitative description without numbers
        result.experiences[0].bullets.append(
            AtomicBullet(
                bullet_id="exp01_b4",
                focus_tag="知识库检索",
                action="搭建内部知识库检索系统",
                tech_detail="结合文档切片与向量检索提升召回质量",
                metric="显著改善了顾问检索历史项目资料的效率",
                raw_evidence="参与搭建内部知识库检索系统，解决文档格式复杂导致的内容提取不准问题",
            )
        )
        return result

    llm = LLMClient(mock_handler=mock_miner)
    mined = compile_from_raw(base_resume, raw_notes, llm)

    missing = find_missing_metrics(mined)
    assert len(missing) == 1
    assert missing[0][1] == "exp01_b4"
    assert missing[0][2].startswith(MISSING_METRIC_MARKER)


def test_merge_incremental_notes_preserves_existing_ids() -> None:
    """merge_incremental_notes preserves existing card_id/bullet_id and appends new items."""
    existing = load_master_profile(GOLDEN_PROFILE_PATH)
    llm = LLMClient.from_settings(allow_offline_demo=True)

    new_notes = "新增复盘：为投融资报告增加了 PDF 原文高亮定位功能，顾问复核异常字段更加顺手。"
    merged = merge_incremental_notes(existing, new_notes, llm)

    assert merged.version != existing.version
    assert merged.experiences[0].card_id == "exp_01"
    merged_bids = [b.bullet_id for b in merged.experiences[0].bullets]
    for old_b in existing.experiences[0].bullets:
        assert old_b.bullet_id in merged_bids
    assert len(merged_bids) == len(existing.experiences[0].bullets) + 1


def test_interactive_interview_multi_turn_and_compile() -> None:
    """run_interactive_interview conducts multi-turn Q&A and compiles on 'done'."""
    existing = load_master_profile(GOLDEN_PROFILE_PATH)
    answers = iter(
        [
            "我们针对跨页财报做了表头继承，把异常字段全部标红给顾问复核。",
            "没统计具体百分比，但原来 3 个人核对一下午现在 1 个人复核异常项即可。",
            "done",
        ]
    )
    outputs: List[str] = []

    def fake_chat(messages: List[Dict[str, str]]) -> str:
        user_turns = sum(1 for m in messages if m["role"] == "user")
        if user_turns == 1:
            return "跨页表格解析你们具体改了哪一步？"
        return "上线前有没有量化指标？如果没有，可以描述人工复核变化，或输入 done 结束。"

    def fake_structured(system_prompt: str, user_prompt: str, response_model: Type[BaseModel]) -> Any:
        assert response_model is MasterProfile
        assert "3 个人核对一下午" in user_prompt
        updated = existing.model_copy(deep=True)
        updated.experiences[0].bullets.append(
            AtomicBullet(
                bullet_id="exp01_b4",
                focus_tag="异常复核提效",
                action="建立异常字段标红与人工复核机制",
                tech_detail="结合规则校验标记低置信度财务指标",
                metric="原本需要 3 人核对一下午，现仅需 1 人复核异常项",
                raw_evidence="原来 3 个人核对一下午现在 1 个人复核异常项即可",
            )
        )
        return updated

    llm = LLMClient(mock_handler=fake_structured, chat_mock_handler=fake_chat)
    result = run_interactive_interview(
        initial_text="我负责企业投融资尽调 AI 工具开发。",
        llm=llm,
        input_fn=lambda _prompt: next(answers),
        output_fn=outputs.append,
        existing_profile=existing,
    )

    assert len(outputs) >= 2
    assert any(b.bullet_id == "exp01_b4" for b in result.experiences[0].bullets)


def test_renderer_exports_five_deliverables(tmp_path: Path) -> None:
    """save_package_bundle writes all 5 UTF-8 files cleanly."""
    profile = load_master_profile(GOLDEN_PROFILE_PATH)
    jd_text = MOCK_JD_FDE_PATH.read_text(encoding="utf-8")
    llm = LLMClient.from_settings(allow_offline_demo=True)

    package, report = compile_tailored_resume(jd_text, profile, llm)
    out_dir = tmp_path / "outputs"
    written = save_package_bundle(package, report, profile, out_dir)

    expected_files = {
        "tailored_resume.md",
        "tailored_resume.html",
        "diff_report.md",
        "interview_cheat_sheet.md",
        "tailored_package.json",
    }
    assert {p.name for p in written.values()} == expected_files
    for p in written.values():
        assert p.exists() and p.stat().st_size > 0

    md_text = export_markdown_resume(package, profile)
    html_text = export_html_resume(package, profile)
    diff_text = export_diff_report(package, report)
    cheat_text = export_cheat_sheet(package)

    assert "林默" in md_text
    assert "@media print" in html_text
    assert "exp01_b1" in diff_text
    assert "exp01_p1" in cheat_text

    parsed_json = json.loads((out_dir / "tailored_package.json").read_text(encoding="utf-8"))
    assert parsed_json["audit_report"]["passed"] is True
    assert parsed_json["package"]["detected_angle"] == "fde_solution"


def test_cli_smoke_init_inspect_compile(tmp_path: Path) -> None:
    """CLI smoke test for init --use-mock, inspect, and compile."""
    runner = CliRunner()
    profile_path = tmp_path / "data" / "master_profile.yaml"
    out_dir = tmp_path / "data" / "outputs"

    res_init = runner.invoke(app, ["init", "--use-mock", "--profile", str(profile_path)])
    assert res_init.exit_code == 0, res_init.output
    assert profile_path.exists()

    res_inspect = runner.invoke(app, ["inspect", "--profile", str(profile_path)])
    assert res_inspect.exit_code == 0, res_inspect.output
    assert "林默" in res_inspect.output
    assert "exp_01" in res_inspect.output

    res_compile = runner.invoke(
        app,
        [
            "compile",
            "--jd",
            str(MOCK_JD_FDE_PATH),
            "--profile",
            str(profile_path),
            "--out-dir",
            str(out_dir),
            "--mock",
        ],
    )
    assert res_compile.exit_code == 0, res_compile.output
    assert "PASS" in res_compile.output
    for fname in (
        "tailored_resume.md",
        "tailored_resume.html",
        "diff_report.md",
        "interview_cheat_sheet.md",
        "tailored_package.json",
    ):
        assert (out_dir / fname).exists()
