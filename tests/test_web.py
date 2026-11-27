"""Milestone 4 tests: FastAPI local Web workbench endpoints via TestClient."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from atomic_graph.llm_client import LLMClient
from atomic_graph.storage import load_master_profile, save_master_profile
from atomic_graph.web.app import create_app

REPO_ROOT = Path(__file__).resolve().parents[1]
GOLDEN_PROFILE_PATH = REPO_ROOT / "mocks" / "golden_master_profile.yaml"
MOCK_JD_FDE_PATH = REPO_ROOT / "mocks" / "mock_jd_fde.txt"
MOCK_JD_AI_ENG_PATH = REPO_ROOT / "mocks" / "mock_jd_ai_eng.txt"


def test_web_workbench_endpoints(tmp_path: Path) -> None:
    """GET /, GET /api/profile, POST /api/compile, POST /api/export must all return HTTP 200."""
    profile_path = tmp_path / "data" / "master_profile.yaml"
    out_dir = tmp_path / "data" / "outputs"
    save_master_profile(load_master_profile(GOLDEN_PROFILE_PATH), profile_path)

    llm = LLMClient.from_settings(allow_offline_demo=True)
    web_app = create_app(profile_path=profile_path, output_dir=out_dir, llm_client=llm)
    client = TestClient(web_app)

    # 1. GET /
    resp_home = client.get("/")
    assert resp_home.status_code == 200
    assert "AtomicGraph" in resp_home.text
    assert "原子经验卡片库" in resp_home.text
    assert "导出 PDF" in resp_home.text

    # 2. GET /api/profile
    resp_profile = client.get("/api/profile")
    assert resp_profile.status_code == 200
    profile_payload = resp_profile.json()
    assert profile_payload["profile"]["hard_facts"]["name"] == "林默"
    assert profile_payload["stats"]["card_count"] == 1
    assert profile_payload["stats"]["bullet_count"] == 3
    assert profile_payload["stats"]["missing_metrics_count"] == 0

    # 3. GET /api/sample-jds
    resp_samples = client.get("/api/sample-jds")
    assert resp_samples.status_code == 200
    assert len(resp_samples.json()["samples"]) == 2

    # 4. POST /api/compile (FDE JD)
    jd_fde = MOCK_JD_FDE_PATH.read_text(encoding="utf-8")
    resp_compile = client.post("/api/compile", json={"jd_text": jd_fde})
    assert resp_compile.status_code == 200
    compiled = resp_compile.json()
    assert compiled["passed"] is True
    assert compiled["package"]["detected_angle"] == "fde_solution"
    assert compiled["audit_report"]["passed"] is True
    assert "<html" in compiled["resume_html"]
    assert "林默" in compiled["resume_md"]

    # 5. POST /api/export
    resp_export = client.post(
        "/api/export",
        json={
            "package": compiled["package"],
            "audit_report": compiled["audit_report"],
        },
    )
    assert resp_export.status_code == 200
    exported = resp_export.json()
    assert exported["status"] == "ok"
    assert len(exported["files"]) == 5
    for fpath in exported["files"].values():
        assert Path(fpath).exists()

    # 6. POST /api/compile (AI Eng JD) switches angle cleanly
    jd_ai = MOCK_JD_AI_ENG_PATH.read_text(encoding="utf-8")
    resp_ai = client.post("/api/compile", json={"jd_text": jd_ai})
    assert resp_ai.status_code == 200
    assert resp_ai.json()["passed"] is True
    assert resp_ai.json()["package"]["detected_angle"] == "ai_engineering"


def test_web_export_pdf_endpoint(tmp_path: Path, monkeypatch) -> None:
    """POST /api/export-pdf returns application/pdf bytes and saves tailored_resume.pdf."""
    profile_path = tmp_path / "data" / "master_profile.yaml"
    out_dir = tmp_path / "data" / "outputs"
    save_master_profile(load_master_profile(GOLDEN_PROFILE_PATH), profile_path)

    fake_pdf = b"%PDF-1.4\n%AtomicGraph mock PDF\n%%EOF"
    monkeypatch.setattr("atomic_graph.renderer.render_html_to_pdf_bytes", lambda _html: fake_pdf)

    llm = LLMClient.from_settings(allow_offline_demo=True)
    web_app = create_app(profile_path=profile_path, output_dir=out_dir, llm_client=llm)
    client = TestClient(web_app)

    jd_fde = MOCK_JD_FDE_PATH.read_text(encoding="utf-8")
    compiled = client.post("/api/compile", json={"jd_text": jd_fde}).json()

    resp_pdf = client.post("/api/export-pdf", json={"package": compiled["package"]})
    assert resp_pdf.status_code == 200
    assert resp_pdf.headers["content-type"] == "application/pdf"
    assert resp_pdf.content.startswith(b"%PDF-1.4")
    assert (out_dir / "tailored_resume.pdf").exists()
