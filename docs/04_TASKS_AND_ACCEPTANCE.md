# 04 — 里程碑任务拆解与自动化验收标准（Implementation Plan）

请 AI Coding Agent 严格按照以下 4 个 Milestone 顺序开发，**每个 Milestone 必须编写并跑通对应的 `pytest` 测试用例**。

---

## Milestone 1：工程骨架、Pydantic 模型与版本化 YAML 存储

### 任务清单
1. 创建 `pyproject.toml`，配置项目名 `atomic-graph`，声明依赖（`pydantic>=2.7`, `pyyaml>=6.0`, `openai>=1.30`, `typer>=0.12`, `rich>=13.7`, `fastapi>=0.111`, `uvicorn>=0.30`, `jinja2>=3.1`, `pytest>=8.0`）以及 CLI 入口 `atomic-graph = "atomic_graph.cli:app"`。
2. 实现 `src/atomic_graph/config.py`：定义默认路径（`DATA_DIR = Path("data")`, `PROFILE_PATH = DATA_DIR / "master_profile.yaml"`, `HISTORY_DIR = DATA_DIR / "history"`, `OUTPUT_DIR = DATA_DIR / "outputs"`）及环境变量读取。
3. 实现 `src/atomic_graph/schema.py`：完整实现 `02_SCHEMA_AND_MOCK_SPEC.md` 中的所有 Pydantic v2 模型。
4. 实现 `src/atomic_graph/storage.py`：
   - `load_master_profile(path: Path) -> MasterProfile`
   - `save_master_profile(profile: MasterProfile, path: Path) -> Path`（写入前自动将旧文件快照备份到 `history/` 目录）
   - `find_missing_metrics(profile: MasterProfile) -> List[tuple[str, str, str]]`（扫描所有包含 `"[待补充量化指标]"` 的条目）

### 验收标准 (`tests/test_schema_storage.py`)
- [ ] `mocks/golden_master_profile.yaml` 能被 `load_master_profile` 无报错加载并校验通过。
- [ ] 连续两次调用 `save_master_profile` 修改并保存文件，`data/history/` 目录下必须正确生成带时间戳的历史快照文件。
- [ ] 当传入缺少 `hard_facts.companies` 或 `bullet_id` 格式错误的数据时，Pydantic 抛出 `ValidationError`。

---

## Milestone 2：双层防幻觉护栏与 JD 靶向编译器

### 任务清单
1. 实现 `src/atomic_graph/llm_client.py`：
   - 封装 `LLMClient` 类，支持 `chat_structured(system_prompt, user_prompt, response_model: Type[BaseModel], temperature: float)`。
   - 支持注入自定义/Mock 生成器，方便单元测试离线运行。
2. 实现 `src/atomic_graph/guardrails.py`：
   - 实现 Layer 1 确定性审计（`audit_layer1_deterministic`）：数字提取与差集校验、技能白名单校验、`skills_exposed` 夸大词窗口检测、`source_bullet_ids` 溯源校验、公司名校验。
   - 实现 Layer 2 语义蕴含审计（`audit_layer2_semantic`）：调用 `REVIEWER_ENTAILMENT_SYSTEM_PROMPT` 返回 `AuditReport`。
   - 实现 `run_full_audit(profile, package, enable_llm_judge=True) -> AuditReport`。
3. 实现 `src/atomic_graph/compiler.py`：
   - 实现 `compile_tailored_resume(jd_text: str, profile: MasterProfile, llm: LLMClient, max_retries: int = 2) -> tuple[TailoredPackage, AuditReport]`，内置违规反馈自动重试闭环。

### 验收标准 (`tests/test_guardrails.py` & `tests/test_compiler_e2e.py`)
- [ ] **防数字幻觉测试**：构造一个包含 `"将准确率提升至 99.99%"`（`golden_master_profile.yaml` 中不存在 `99.99`）的 `TailoredPackage`，`audit_layer1_deterministic` 必须返回 `passed=False` 且包含 `UNVERIFIED_NUMBER`。
- [ ] **防技能越权测试**：在 `selected_skills` 中加入 `"Kubernetes"`（不在白名单），必须触发 `SKILL_WHITELIST`；在正文写 `"精通 Docker"`（`Docker` 在 `skills_exposed` 中），必须触发 `SKILL_INFLATION`。
- [ ] **自动重试自愈测试**：模拟 Compiler 第一次输出包含虚构数字、第二次修正为真实数字，验证 `compile_tailored_resume` 能自动拦截第一次并在第二次成功返回 `passed=True`。
- [ ] **多视角编译测试**：分别使用 `mocks/mock_jd_fde.txt` 和 `mocks/mock_jd_ai_eng.txt` 编译，验证两次输出的 `detected_angle` 与选中条目的侧重点明显不同。

---

## Milestone 3：经验挖掘器（Batch + Interview）、渲染器与 CLI 闭环

### 任务清单
1. 实现 `src/atomic_graph/miner.py`：
   - `compile_from_raw(base_resume: str, raw_notes: str, llm: LLMClient) -> MasterProfile`
   - `merge_incremental_notes(existing_profile: MasterProfile, new_notes: str, llm: LLMClient) -> MasterProfile`
   - `run_interactive_interview(initial_text: str, llm: LLMClient) -> MasterProfile`（终端多轮追问 + 输入 `done` 触发结构化编译）。
2. 实现 `src/atomic_graph/renderer.py`：
   - `export_markdown_resume(package: TailoredPackage, profile: MasterProfile) -> str`
   - `export_html_resume(package: TailoredPackage, profile: MasterProfile) -> str`（生成简洁、现代、可直接浏览器 `Ctrl+P` 导出干净 PDF 的单页 HTML 简历）
   - `export_diff_report(package: TailoredPackage) -> str`（逐条展示 `original_text` vs `tailored_text`、引用 `source_bullet_ids` 及对齐理由）
   - `save_package_bundle(package: TailoredPackage, report: AuditReport, profile: MasterProfile, out_dir: Path)`（一次性写出 `tailored_resume.md`、`tailored_resume.html`、`diff_report.md`、`interview_cheat_sheet.md`、`tailored_package.json`）。
3. 实现 `src/atomic_graph/cli.py`：完成 `init`、`mine`、`interview`、`merge`、`compile`、`inspect` 六个命令，使用 `rich` 美化终端输出。

### 验收标准 (`tests/test_miner.py` & CLI 冒烟测试)
- [ ] 运行 `atomic-graph init --use-mock` 能成功初始化 `data/master_profile.yaml`。
- [ ] 运行 `atomic-graph inspect` 能正常打印当前经验库卡片与待补充指标。
- [ ] 运行 `atomic-graph compile --jd mocks/mock_jd_fde.txt` 能在 `data/outputs/` 下生成完整的 5 个交付文件。

---

## Milestone 4：本地 Web 可视化工作台 (`web/app.py`)

### 任务清单
1. 实现 `src/atomic_graph/web/app.py` 与 `src/atomic_graph/web/templates/index.html`：
   - 使用 Tailwind CSS CDN + 原生 Fetch API，零前端构建依赖。
   - **页面布局**：
     - 顶部导航栏：显示当前 `master_profile.yaml` 版本号、卡片总数、原子战绩总数、待补充指标数量。
     - **视图 1（原子经验资产库）**：展示个人硬性事实白名单、技能三级标签矩阵（Core / Familiar / Exposed），以及每张 `ExperienceCard` 的可折叠详情（Bullets + 溯源依据 + Pitfalls）。
     - **视图 2（JD 靶向编译工作台）**：左侧输入目标岗位 JD 文本框 + “开始编译与防幻觉审计”按钮；右侧展示：
       1. 审计状态徽章（绿色 `PASS — 零幻觉校验通过` 或红色详细违规列表）；
       2. 匹配度评分与定制破冰招呼语（附“一键复制”按钮）；
       3. 逐条简历改写 Diff 对比卡片（标注引用的 `bullet_id`）；
       4. 《面试防深挖小抄》折叠面板；
       5. “导出全套简历文件包”按钮（直接下载/保存到 `data/outputs/`）。
2. 在 `cli.py` 中绑定 `atomic-graph ui --port 8000`。

### 验收标准
- [ ] 使用 FastAPI `TestClient` 测试 `GET /`、`GET /api/profile`、`POST /api/compile` 接口均返回 HTTP 200 且结构正确。
