"""Render tailored resume bundles: Markdown, print-ready HTML, Diff report, Cheat Sheet, JSON."""

from __future__ import annotations

import html
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Dict, Optional

from atomic_graph.schema import AuditReport, MasterProfile, TailoredPackage

_CHROME_CANDIDATES = (
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome",
    "google-chrome-stable",
    "chromium",
    "chromium-browser",
    "msedge",
)


def find_chrome_binary() -> Optional[str]:
    """Locate an installed Chrome/Chromium/Edge binary for headless PDF rendering."""
    for candidate in _CHROME_CANDIDATES:
        candidate_path = Path(candidate)
        if candidate_path.is_file():
            return str(candidate_path)
        found = shutil.which(candidate)
        if found:
            return found
    return None


def render_html_to_pdf_bytes(html_content: str, timeout_seconds: int = 30) -> bytes:
    """Convert an HTML document to A4 PDF bytes using headless Chrome/Chromium."""
    chrome = find_chrome_binary()
    if not chrome:
        raise RuntimeError(
            "未检测到本地 Chrome/Chromium 浏览器，无法直接生成服务端 PDF（请使用浏览器打印另存为 PDF）。"
        )

    with tempfile.TemporaryDirectory(prefix="atomic_graph_pdf_") as tmpdir:
        tmp_path = Path(tmpdir)
        html_file = tmp_path / "resume.html"
        pdf_file = tmp_path / "resume.pdf"
        html_file.write_text(html_content, encoding="utf-8")

        cmd = [
            chrome,
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_file}",
            html_file.as_uri(),
        ]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        if result.returncode != 0 or not pdf_file.exists():
            err_msg = (result.stderr or result.stdout or "unknown error").strip()
            raise RuntimeError(f"PDF 渲染失败：{err_msg[:300]}")

        pdf_bytes = pdf_file.read_bytes()
        if not pdf_bytes.startswith(b"%PDF"):
            raise RuntimeError("生成的 PDF 文件头校验失败。")
        return pdf_bytes


def export_pdf_resume(
    package: TailoredPackage,
    profile: MasterProfile,
    out_path: Optional[Path] = None,
) -> bytes:
    """Render the tailored resume as an A4 PDF and optionally save it to ``out_path``."""
    html_content = export_html_resume(package, profile)
    pdf_bytes = render_html_to_pdf_bytes(html_content)
    if out_path is not None:
        target = Path(out_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(pdf_bytes)
    return pdf_bytes


def export_markdown_resume(package: TailoredPackage, profile: MasterProfile) -> str:
    """Render a clean, ATS-friendly Markdown resume from TailoredPackage and MasterProfile."""
    hf = profile.hard_facts
    contact_parts = [p for p in [hf.city, hf.phone, hf.email] if p]
    contact_line = " | ".join(contact_parts)

    lines = [
        f"# {hf.name}",
        "",
        f"> **目标岗位**：{package.target_role_title}",
    ]
    if contact_line:
        lines.append(f"> **联系方式**：{contact_line}")
    lines.append("")

    # Skills
    lines.extend(
        [
            "## 核心技能",
            "",
            " · ".join(package.selected_skills),
            "",
        ]
    )

    # Experience / Projects
    lines.extend(["## 项目与工作经历", ""])
    for proj in package.projects:
        lines.append(f"### {proj.project_name}")
        lines.append(f"**{proj.company}** | {proj.role} | {proj.period}")
        lines.append("")
        if proj.tailored_summary:
            lines.append(f"{proj.tailored_summary}")
            lines.append("")
        for bullet in proj.bullets:
            lines.append(f"- {bullet.tailored_text}")
        lines.append("")

    # Education
    lines.extend(["## 教育背景", ""])
    for edu in hf.education:
        lines.append(f"- **{edu.school}** | {edu.major} | {edu.degree} | {edu.period}")
    lines.append("")

    return "\n".join(lines).strip() + "\n"


def export_html_resume(package: TailoredPackage, profile: MasterProfile) -> str:
    """Render a clean, modern, print-to-PDF ready single-page HTML resume."""
    hf = profile.hard_facts
    esc = html.escape

    contact_parts = [esc(p) for p in [hf.city, hf.phone, hf.email] if p]
    contact_html = " &nbsp;|&nbsp; ".join(contact_parts)

    skills_html = "".join(
        f'<span class="skill-pill">{esc(skill)}</span>' for skill in package.selected_skills
    )

    projects_html_parts = []
    for proj in package.projects:
        bullets_html = "".join(
            f"<li>{esc(b.tailored_text)}</li>" for b in proj.bullets
        )
        projects_html_parts.append(
            f"""
            <article class="project">
              <div class="project-header">
                <div class="project-title">{esc(proj.project_name)}</div>
                <div class="project-period">{esc(proj.period)}</div>
              </div>
              <div class="project-meta">{esc(proj.company)} · {esc(proj.role)}</div>
              <p class="project-summary">{esc(proj.tailored_summary)}</p>
              <ul class="bullet-list">{bullets_html}</ul>
            </article>
            """
        )

    edu_html = "".join(
        f"""
        <div class="edu-row">
          <div><strong>{esc(edu.school)}</strong> · {esc(edu.major)} ({esc(edu.degree)})</div>
          <div class="edu-period">{esc(edu.period)}</div>
        </div>
        """
        for edu in hf.education
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>{esc(hf.name)} - {esc(package.target_role_title)}</title>
  <style>
    @page {{
      size: A4;
      margin: 14mm 15mm;
    }}
    * {{
      box-sizing: border-box;
    }}
    body {{
      margin: 0;
      padding: 24px;
      background: #f1f5f9;
      color: #0f172a;
      font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Segoe UI", sans-serif;
      line-height: 1.55;
      font-size: 13.5px;
    }}
    .page {{
      max-width: 820px;
      margin: 0 auto;
      background: #ffffff;
      padding: 36px 42px;
      border-radius: 8px;
      box-shadow: 0 4px 20px rgba(15, 23, 42, 0.08);
    }}
    header {{
      border-bottom: 2px solid #0f172a;
      padding-bottom: 14px;
      margin-bottom: 18px;
      display: flex;
      justify-content: space-between;
      align-items: flex-end;
      gap: 16px;
      flex-wrap: wrap;
    }}
    .name {{
      font-size: 26px;
      font-weight: 700;
      letter-spacing: 0.5px;
      margin: 0;
    }}
    .target-role {{
      color: #2563eb;
      font-size: 14px;
      font-weight: 600;
      margin-top: 4px;
    }}
    .contact {{
      color: #475569;
      font-size: 12.5px;
      text-align: right;
    }}
    section {{
      margin-bottom: 18px;
    }}
    h2 {{
      font-size: 14.5px;
      font-weight: 700;
      color: #0f172a;
      text-transform: uppercase;
      letter-spacing: 0.6px;
      border-bottom: 1px solid #cbd5e1;
      padding-bottom: 4px;
      margin: 0 0 10px 0;
    }}
    .skills-wrap {{
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }}
    .skill-pill {{
      background: #eff6ff;
      color: #1e40af;
      border: 1px solid #bfdbfe;
      border-radius: 4px;
      padding: 2px 9px;
      font-size: 12px;
      font-weight: 500;
    }}
    .project {{
      margin-bottom: 14px;
      page-break-inside: avoid;
    }}
    .project-header {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      gap: 12px;
    }}
    .project-title {{
      font-size: 15px;
      font-weight: 700;
      color: #0f172a;
    }}
    .project-period, .edu-period {{
      font-size: 12.5px;
      color: #64748b;
      white-space: nowrap;
    }}
    .project-meta {{
      font-size: 12.5px;
      color: #334155;
      font-weight: 500;
      margin-top: 2px;
    }}
    .project-summary {{
      margin: 6px 0 6px 0;
      color: #334155;
    }}
    .bullet-list {{
      margin: 4px 0 0 0;
      padding-left: 18px;
    }}
    .bullet-list li {{
      margin-bottom: 5px;
      color: #1e293b;
    }}
    .edu-row {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      margin-bottom: 4px;
    }}
    @media print {{
      body {{
        background: #ffffff;
        padding: 0;
      }}
      .page {{
        box-shadow: none;
        border-radius: 0;
        padding: 0;
        max-width: none;
      }}
    }}
  </style>
</head>
<body>
  <main class="page">
    <header>
      <div>
        <h1 class="name">{esc(hf.name)}</h1>
        <div class="target-role">{esc(package.target_role_title)}</div>
      </div>
      <div class="contact">{contact_html}</div>
    </header>

    <section>
      <h2>核心技能</h2>
      <div class="skills-wrap">{skills_html}</div>
    </section>

    <section>
      <h2>项目与工作经历</h2>
      {"".join(projects_html_parts)}
    </section>

    <section>
      <h2>教育背景</h2>
      {edu_html}
    </section>
  </main>
</body>
</html>
"""


def export_diff_report(
    package: TailoredPackage,
    report: Optional[AuditReport] = None,
) -> str:
    """Render a bullet-by-bullet Diff & provenance report in Markdown."""
    lines = [
        f"# 简历靶向编译 Diff 审阅报告 — {package.target_role_title}",
        "",
        f"- **识别视角 (`detected_angle`)**：`{package.detected_angle}`",
        f"- **综合匹配评分**：**{package.overall_match_score} / 100**",
        f"- **匹配度说明**：{package.match_rationale}",
    ]

    if report is not None:
        status_label = "PASS — 零幻觉校验通过" if report.passed else f"FAIL — 发现 {len(report.violations)} 项违规"
        lines.append(f"- **防幻觉审计状态**：**{status_label}**")
        lines.append(
            f"- **已核验数字 ({len(report.checked_numbers)})**：`{', '.join(report.checked_numbers) or '无'}`"
        )
        lines.append(
            f"- **已核验技能 ({len(report.checked_skills)})**：`{', '.join(report.checked_skills) or '无'}`"
        )
        if report.violations:
            lines.extend(["", "## 审计违规明细", ""])
            for v in report.violations:
                lines.append(f"- **[{v.layer} / {v.rule_code}]** {v.detail}（违规片段：`{v.offending_text}`）")

    lines.extend(
        [
            "",
            "## 定制破冰招呼语",
            "",
            f"> {package.greeting_pitch}",
            "",
            "## 逐条改写 Diff 与溯源",
            "",
        ]
    )

    for proj in package.projects:
        lines.append(
            f"### {proj.project_name} (`{proj.source_card_id}`, 匹配度 {proj.relevance_score})"
        )
        lines.append(f"**{proj.company}** | {proj.role} | {proj.period}")
        lines.append("")
        for idx, bullet in enumerate(proj.bullets, start=1):
            citations = ", ".join(f"`{bid}`" for bid in bullet.source_bullet_ids)
            lines.extend(
                [
                    f"#### 条目 {idx}（溯源：{citations}）",
                    f"- **原始事实**：{bullet.original_text}",
                    f"- **对齐改写**：{bullet.tailored_text}",
                    f"- **对齐理由**：{bullet.alignment_reason}",
                    "",
                ]
            )

    return "\n".join(lines).strip() + "\n"


def export_cheat_sheet(package: TailoredPackage) -> str:
    """Render the companion 《面试防深挖小抄》 Markdown guide."""
    lines = [
        f"# 面试防深挖小抄 — {package.target_role_title}",
        "",
        f"> 视角：`{package.detected_angle}` | 匹配度：{package.overall_match_score}/100",
        "",
    ]
    if not package.interview_cheat_sheet:
        lines.append("当前入选项目卡片未关联踩坑记录（PitfallRecord）。")
        return "\n".join(lines) + "\n"

    for idx, item in enumerate(package.interview_cheat_sheet, start=1):
        lines.extend(
            [
                f"## Q{idx}（源自 `{item.source_pitfall_id}`）",
                "",
                f"**面试官可能追问**：{item.likely_question}",
                "",
                f"**基于真实踩坑与架构权衡的应答要点**：{item.recommended_answer}",
                "",
            ]
        )

    return "\n".join(lines).strip() + "\n"


def save_package_bundle(
    package: TailoredPackage,
    report: AuditReport,
    profile: MasterProfile,
    out_dir: Path,
) -> Dict[str, Path]:
    """Write all 5 deliverable files into ``out_dir`` using UTF-8 encoding."""
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    paths: Dict[str, Path] = {
        "tailored_resume_md": target_dir / "tailored_resume.md",
        "tailored_resume_html": target_dir / "tailored_resume.html",
        "diff_report_md": target_dir / "diff_report.md",
        "interview_cheat_sheet_md": target_dir / "interview_cheat_sheet.md",
        "tailored_package_json": target_dir / "tailored_package.json",
    }

    paths["tailored_resume_md"].write_text(
        export_markdown_resume(package, profile), encoding="utf-8"
    )
    paths["tailored_resume_html"].write_text(
        export_html_resume(package, profile), encoding="utf-8"
    )
    paths["diff_report_md"].write_text(
        export_diff_report(package, report), encoding="utf-8"
    )
    paths["interview_cheat_sheet_md"].write_text(
        export_cheat_sheet(package), encoding="utf-8"
    )

    bundle_payload = {
        "package": package.model_dump(),
        "audit_report": report.model_dump(),
    }
    paths["tailored_package_json"].write_text(
        json.dumps(bundle_payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return paths
