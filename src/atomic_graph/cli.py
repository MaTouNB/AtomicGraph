"""Typer CLI entry point for AtomicGraph."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from atomic_graph.compiler import HallucinationAuditError, compile_tailored_resume
from atomic_graph.config import OUTPUT_DIR, PROFILE_PATH, get_settings, resolve_mocks_dir
from atomic_graph.llm_client import LLMClient
from atomic_graph.miner import (
    compile_from_raw,
    merge_incremental_notes,
    run_interactive_interview,
)
from atomic_graph.renderer import save_package_bundle
from atomic_graph.schema import EducationItem, HardFacts, MasterProfile
from atomic_graph.storage import (
    find_missing_metrics,
    list_history_snapshots,
    load_master_profile,
    save_master_profile,
)

app = typer.Typer(
    name="atomic-graph",
    help="AtomicGraph — 本地优先的个人原子经验库与双层防幻觉靶向简历编译引擎",
    no_args_is_help=True,
)
console = Console()


def _build_llm(use_mock: bool = False) -> LLMClient:
    settings = get_settings()
    if use_mock or not settings.has_real_api_key:
        if not use_mock and not settings.has_real_api_key:
            console.print(
                "[yellow]提示：未检测到 LLM_API_KEY，已自动切换至离线确定性模拟引擎（可在 .env 中配置真实 Key）。[/yellow]"
            )
        return LLMClient.from_settings(settings=settings, allow_offline_demo=True)
    return LLMClient.from_settings(settings=settings, allow_offline_demo=False)


def _print_missing_metrics(profile: MasterProfile) -> None:
    missing = find_missing_metrics(profile)
    if not missing:
        console.print("[green]所有原子战绩条目均已具备真实量化指标，无待补充项。[/green]")
        return

    table = Table(title="待补充量化指标清单", border_style="yellow")
    table.add_column("卡片 ID", style="cyan")
    table.add_column("条目 ID", style="magenta")
    table.add_column("当前定性描述", style="yellow")
    for card_id, bullet_id, metric in missing:
        table.add_row(card_id, bullet_id, metric)
    console.print(table)


@app.command()
def init(
    use_mock: bool = typer.Option(
        False, "--use-mock", help="使用内置黄金样本 mocks/golden_master_profile.yaml 初始化经验库"
    ),
    profile: Path = typer.Option(PROFILE_PATH, "--profile", help="目标 master_profile.yaml 路径"),
) -> None:
    """初始化本地原子经验库 data/master_profile.yaml。"""
    if use_mock:
        golden_path = resolve_mocks_dir() / "golden_master_profile.yaml"
        loaded = load_master_profile(golden_path)
        saved_path = save_master_profile(loaded, profile)
        console.print(
            Panel.fit(
                f"[green]已使用黄金 Mock 样本初始化原子经验库！[/green]\n"
                f"路径：[bold]{saved_path}[/bold]\n"
                f"姓名：{loaded.hard_facts.name} | 经验卡片：{len(loaded.experiences)} 张 | "
                f"原子战绩：{sum(len(c.bullets) for c in loaded.experiences)} 条",
                title="AtomicGraph Init",
                border_style="green",
            )
        )
        return

    skeleton = MasterProfile(
        version="0.1.0",
        hard_facts=HardFacts(
            name="请填写姓名",
            city="请填写城市",
            phone="",
            email="",
            education=[
                EducationItem(
                    school="请填写学校",
                    degree="本科",
                    major="请填写专业",
                    period="2020.09 - 2024.06",
                )
            ],
            companies=["请填写公司全称"],
            roles=["请填写职位名称"],
            skills_core=["Python"],
            skills_familiar=[],
            skills_exposed=[],
        ),
        experiences=[],
    )
    saved_path = save_master_profile(skeleton, profile)
    console.print(
        f"[green]已创建空白原子经验库骨架：{saved_path}[/green]\n"
        "你可以通过 `atomic-graph mine` 或 `atomic-graph interview` 填充经验卡片。"
    )


@app.command()
def mine(
    resume: Path = typer.Option(..., "--resume", exists=True, readable=True, help="基础旧简历文本路径"),
    notes: Path = typer.Option(..., "--notes", exists=True, readable=True, help="非格式化笔记/复盘文本路径"),
    profile: Path = typer.Option(PROFILE_PATH, "--profile", help="输出 master_profile.yaml 路径"),
    mock: bool = typer.Option(False, "--mock", help="强制使用离线模拟引擎"),
) -> None:
    """从旧简历与非格式化工作笔记批量挖掘并编译原子经验库。"""
    base_resume_text = resume.read_text(encoding="utf-8")
    raw_notes_text = notes.read_text(encoding="utf-8")
    llm = _build_llm(use_mock=mock)

    with console.status("[cyan]正在挖掘并编译原子经验库...[/cyan]"):
        mined_profile = compile_from_raw(base_resume_text, raw_notes_text, llm)
        saved_path = save_master_profile(mined_profile, profile)

    console.print(
        f"[green]原子经验库编译完成并已保存至 {saved_path}[/green] "
        f"（卡片 {len(mined_profile.experiences)} 张，原子战绩 "
        f"{sum(len(c.bullets) for c in mined_profile.experiences)} 条）"
    )
    _print_missing_metrics(mined_profile)


@app.command()
def interview(
    initial: Optional[Path] = typer.Option(None, "--initial", help="可选初始项目草稿文件路径"),
    profile: Path = typer.Option(PROFILE_PATH, "--profile", help="目标 master_profile.yaml 路径"),
    mock: bool = typer.Option(False, "--mock", help="强制使用离线模拟引擎"),
) -> None:
    """启动资深技术面试官交互式追问，挖掘项目细节与踩坑权衡。"""
    existing = load_master_profile(profile) if profile.exists() else None
    initial_text = initial.read_text(encoding="utf-8") if initial and initial.exists() else ""
    if not initial_text and existing is not None:
        initial_text = (
            f"已有经验库候选人：{existing.hard_facts.name}，"
            f"已有项目：{', '.join(c.project_name for c in existing.experiences)}"
        )

    console.print(
        Panel.fit(
            "欢迎进入 AtomicGraph 交互式经验挖掘访谈。\n"
            "我会逐轮提出 1-2 个具体追问，随时输入 [bold cyan]done[/bold cyan] 结束访谈并自动编译入库。",
            title="Socratic Interview Miner",
            border_style="cyan",
        )
    )

    llm = _build_llm(use_mock=mock)
    updated_profile = run_interactive_interview(
        initial_text=initial_text,
        llm=llm,
        existing_profile=existing,
    )
    saved_path = save_master_profile(updated_profile, profile)
    console.print(f"\n[green]访谈结果已编译并保存至 {saved_path}（旧版本已自动快照备份）[/green]")
    _print_missing_metrics(updated_profile)


@app.command()
def merge(
    notes: Path = typer.Option(..., "--notes", exists=True, readable=True, help="新增项目复盘/工作笔记路径"),
    profile: Path = typer.Option(PROFILE_PATH, "--profile", help="现有 master_profile.yaml 路径"),
    mock: bool = typer.Option(False, "--mock", help="强制使用离线模拟引擎"),
) -> None:
    """将新增工作笔记增量合并至现有原子经验库（保留已有 ID 并自动快照）。"""
    existing = load_master_profile(profile)
    new_notes_text = notes.read_text(encoding="utf-8")
    llm = _build_llm(use_mock=mock)

    with console.status("[cyan]正在增量合并新笔记...[/cyan]"):
        merged = merge_incremental_notes(existing, new_notes_text, llm)
        saved_path = save_master_profile(merged, profile)

    console.print(
        f"[green]增量合并成功并保存至 {saved_path}（当前版本 v{merged.version}）[/green]"
    )
    _print_missing_metrics(merged)


@app.command("compile")
def compile_cmd(
    jd: Path = typer.Option(..., "--jd", exists=True, readable=True, help="目标岗位 JD 文本文件路径"),
    out_dir: Path = typer.Option(OUTPUT_DIR, "--out-dir", help="定制简历包输出目录"),
    profile: Path = typer.Option(PROFILE_PATH, "--profile", help="当前 master_profile.yaml 路径"),
    max_retries: int = typer.Option(2, "--max-retries", min=0, max=5, help="防幻觉审计未通过时的最大自动重试次数"),
    llm_judge: bool = typer.Option(True, "--llm-judge/--no-llm-judge", help="是否启用 Layer 2 语义蕴含审计"),
    mock: bool = typer.Option(False, "--mock", help="强制使用离线模拟引擎"),
) -> None:
    """根据目标 JD 编译定制简历并执行双层防幻觉审计。"""
    master = load_master_profile(profile)
    jd_text = jd.read_text(encoding="utf-8")
    llm = _build_llm(use_mock=mock)

    try:
        with console.status("[cyan]正在执行 JD 靶向编译与双层防幻觉审计...[/cyan]"):
            package, report = compile_tailored_resume(
                jd_text=jd_text,
                profile=master,
                llm=llm,
                max_retries=max_retries,
                enable_llm_judge=llm_judge,
            )
    except HallucinationAuditError as exc:
        console.print(Panel(f"[bold red]{exc}[/bold red]", title="防幻觉审计拦截", border_style="red"))
        for v in exc.report.violations:
            console.print(f"  [red]- [{v.layer} / {v.rule_code}] {v.detail}[/red]")
        raise typer.Exit(code=1) from exc

    written = save_package_bundle(package, report, master, out_dir)

    console.print(
        Panel(
            f"[bold green]PASS — 双层防幻觉审计通过[/bold green]\n"
            f"目标岗位：[bold]{package.target_role_title}[/bold]\n"
            f"识别视角：[cyan]{package.detected_angle}[/cyan] | 综合匹配度：[bold]{package.overall_match_score}/100[/bold]\n"
            f"已核验数字：{', '.join(report.checked_numbers) or '无'}\n"
            f"已核验技能：{', '.join(report.checked_skills) or '无'}",
            title="编译与防幻觉审计结果",
            border_style="green",
        )
    )

    console.print(
        Panel(package.greeting_pitch, title="破冰招呼语", border_style="blue")
    )

    diff_table = Table(title="逐条改写 Diff 对比", show_lines=True)
    diff_table.add_column("溯源 ID", style="cyan", width=12)
    diff_table.add_column("原始事实", style="dim")
    diff_table.add_column("JD 对齐改写", style="green")
    for proj in package.projects:
        for bullet in proj.bullets:
            diff_table.add_row(
                ", ".join(bullet.source_bullet_ids),
                bullet.original_text,
                bullet.tailored_text,
            )
    console.print(diff_table)

    console.print(f"\n[bold green]已导出 5 份交付文件至 {out_dir}：[/bold green]")
    for fpath in written.values():
        console.print(f"  - {fpath}")


@app.command()
def inspect(
    profile: Path = typer.Option(PROFILE_PATH, "--profile", help="当前 master_profile.yaml 路径"),
) -> None:
    """在终端以结构化表格查看当前原子经验库资产与待补充指标。"""
    master = load_master_profile(profile)
    hf = master.hard_facts
    history_count = len(list_history_snapshots(profile.parent / "history"))
    total_bullets = sum(len(c.bullets) for c in master.experiences)
    total_pitfalls = sum(len(c.pitfalls) for c in master.experiences)

    console.print(
        Panel(
            f"[bold]{hf.name}[/bold] ({hf.city}) | 版本：[cyan]v{master.version}[/cyan] | "
            f"更新时间：{master.updated_at or '未记录'}\n"
            f"任职公司：{', '.join(hf.companies)} | 经验卡片：{len(master.experiences)} 张 | "
            f"原子战绩：{total_bullets} 条 | 踩坑记录：{total_pitfalls} 条 | 历史快照：{history_count} 份",
            title="AtomicGraph 原子经验库概览",
            border_style="cyan",
        )
    )

    skill_table = Table(title="技能三级白名单矩阵", show_lines=True)
    skill_table.add_column("级别", style="bold", width=18)
    skill_table.add_column("技能清单")
    skill_table.add_row("[green]Core (主力深挖)[/green]", " · ".join(hf.skills_core) or "-")
    skill_table.add_row("[blue]Familiar (熟练)[/blue]", " · ".join(hf.skills_familiar) or "-")
    skill_table.add_row(
        "[yellow]Exposed (仅了解/防夸大)[/yellow]", " · ".join(hf.skills_exposed) or "-"
    )
    console.print(skill_table)

    card_table = Table(title="原子经验卡片明细", show_lines=True)
    card_table.add_column("卡片 ID", style="cyan", width=10)
    card_table.add_column("项目名称", style="bold")
    card_table.add_column("公司 / 时间")
    card_table.add_column("原子战绩 / 踩坑", justify="center", width=14)
    card_table.add_column("叙事视角")
    for card in master.experiences:
        card_table.add_row(
            card.card_id,
            card.project_name,
            f"{card.company}\n{card.period}",
            f"{len(card.bullets)} 条 / {len(card.pitfalls)} 坑",
            ", ".join(card.angle_hints.keys()) or "-",
        )
    console.print(card_table)

    _print_missing_metrics(master)


@app.command()
def ui(
    host: str = typer.Option("127.0.0.1", "--host", help="Web 服务监听地址"),
    port: int = typer.Option(8000, "--port", help="Web 服务端口"),
    profile: Path = typer.Option(PROFILE_PATH, "--profile", help="当前 master_profile.yaml 路径"),
) -> None:
    """启动本地 FastAPI Web 可视化工作台。"""
    import uvicorn

    from atomic_graph.web.app import create_app

    web_app = create_app(profile_path=profile)
    console.print(
        Panel.fit(
            f"[bold green]AtomicGraph 本地可视化工作台已启动[/bold green]\n"
            f"访问地址：[link=http://{host}:{port}]http://{host}:{port}[/link]\n"
            f"经验库路径：{profile}",
            title="AtomicGraph UI",
            border_style="green",
        )
    )
    uvicorn.run(web_app, host=host, port=port)


if __name__ == "__main__":
    app()
