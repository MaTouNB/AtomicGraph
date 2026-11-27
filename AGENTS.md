# AGENTS.md — AtomicGraph (原子经验库与防幻觉简历编译引擎) 开发执行规范

> **致 AI Coding Agent（Cursor / Claude Code / Windsurf / Cline）**：
> 本仓库包含一套完整的商业级开发规范与 Mock 测试数据。你的任务是从零构建 **AtomicGraph**——一个本地优先（Local-First）、严格防幻觉的“个人原子经验库与靶向简历编译系统”。
> **严格范围边界**：本项目 **仅包含** 个人经验挖掘、结构化原子经验库管理、JD 靶向组装、双层防幻觉审计及本地展示/导出功能。**严禁**开发任何招聘网站爬虫、浏览器自动化投递、账号模拟登录等模块。

---

## 1. 文档导航（请按顺序阅读）

1. `docs/01_PRD_AND_ARCHITECTURE.md` — 产品需求、系统数据流、核心模块职责与 CLI/Web 接口契约。
2. `docs/02_SCHEMA_AND_MOCK_SPEC.md` — Pydantic v2 数据模型完整定义、YAML 存储与版本快照规范、Mock 数据说明。
3. `docs/03_PROMPTS_AND_GUARDRAILS.md` — 生产级 System Prompts（挖掘器/编译器/审阅器）与确定性 Python 防幻觉护栏算法。
4. `docs/04_TASKS_AND_ACCEPTANCE.md` — 4 个里程碑（Milestone 1–4）的原子任务清单与 `pytest` 自动化验收标准。
5. `mocks/` — 开箱即用的 Mock 原始简历、非结构化笔记、两份对比 JD 及标准 Golden YAML 文件。

---

## 2. 技术栈与工程铁律

### 2.1 强制技术栈
- **Python**: `>= 3.11`
- **数据校验与序列化**: `pydantic >= 2.7`, `pyyaml >= 6.0`
- **LLM 客户端**: `openai >= 1.30`（统一使用 OpenAI Compatible SDK，通过环境变量 `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL` 配置，支持 DeepSeek / Qwen / OpenAI / 本地 Ollama）
- **CLI 框架**: `typer >= 0.12`, `rich >= 13.7`（终端彩色 Diff 与结构化表格输出）
- **本地 Web 看板**: `fastapi >= 0.111`, `uvicorn >= 0.30`, `jinja2 >= 3.1`（单页轻量 HTML/Tailwind，无需 Node.js 编译链）
- **测试框架**: `pytest >= 8.0`, `pytest-mock`

### 2.2 编码与架构铁律（不可违背）
1. **单一事实来源（Single Source of Truth）**：`data/master_profile.yaml` 是整个系统的唯一事实底座。任何下游输出（定制简历、招呼语、面试小抄）中的每一个数字、公司名、时间段、技术名词，都必须能追溯到 `master_profile.yaml` 中的具体字段或 `bullet_id`。
2. **确定性护栏优先**：防幻觉审计必须包含 **Layer 1 确定性 Python 规则校验**（正则数字比对、技能白名单检查、引用 ID 校验），不能只依赖大模型自我检查。
3. **LLM 接口可 Mock 测试**：所有调用大模型的代码必须封装在 `LLMClient` 适配器中，确保在没有配置真实 API Key 的环境下，`pytest` 可以通过 Mock 响应 100% 跑通所有单元测试与端到端流水线测试。
4. **类型注解与中文友好**：所有函数必须具备完整 Python Type Hints；所有 YAML/JSON 读写必须显式指定 `encoding="utf-8"` 且 `yaml.dump(..., allow_unicode=True, sort_keys=False)`。
5. **非破坏性更新**：每次修改 `master_profile.yaml` 前，必须自动将旧版本备份至 `data/history/master_profile_v{N}_{YYYYMMDD_HHMMSS}.yaml`。

---

## 3. 目标工程目录结构

```text
atomic-graph/
├── pyproject.toml                  # 依赖管理与 CLI 入口 (atomic-graph)
├── .env.example                    # LLM_API_KEY / LLM_BASE_URL / LLM_MODEL 模板
├── README.md                       # 快速启动与使用说明
├── data/                           # 运行时数据目录（加入 .gitignore）
│   ├── master_profile.yaml         # 当前生效的原子经验库
│   ├── history/                    # 自动版本快照备份
│   └── outputs/                    # 生成的定制简历包 (MD / HTML / JSON)
├── src/
│   └── atomic_graph/
│       ├── __init__.py
│       ├── config.py               # 环境变量与路径配置
│       ├── schema.py               # Pydantic v2 核心数据模型
│       ├── storage.py              # YAML 读写、版本快照、增量合并与 Diff 工具
│       ├── llm_client.py           # OpenAI 兼容客户端（支持 Structured Outputs 与重试）
│       ├── miner.py                # 经验挖掘器（batch 批量编译 + interview 交互式追问）
│       ├── compiler.py             # JD 解析、卡片路由筛选、术语对齐与面试小抄生成
│       ├── guardrails.py           # 双层防幻觉审计（Layer1 代码硬校验 + Layer2 语义蕴含审阅）
│       ├── renderer.py             # 输出 Markdown / HTML 简历与侧边对比 Diff 报告
│       ├── cli.py                  # Typer 命令行入口
│       └── web/
│           ├── app.py              # FastAPI 本地 Web 看板
│           └── templates/
│               └── index.html      # 单页可视化工作台（卡片浏览 + JD 编译 + Diff 审阅）
└── tests/
    ├── test_schema_storage.py
    ├── test_guardrails.py
    ├── test_miner.py
    └── test_compiler_e2e.py
```

---

## 4. Agent 执行工作流指令

当你收到开发指令时，请严格按以下步骤推进，**每完成一个 Milestone 必须运行 `pytest` 验证通过后再进入下一个**：

1. **初始化工程**：创建 `pyproject.toml` 与目录结构，复制 `mocks/` 目录以便测试使用。
2. **执行 Milestone 1**：实现 `config.py`、`schema.py`、`storage.py` 及 `tests/test_schema_storage.py`，使用 `mocks/golden_master_profile.yaml` 验证模型校验与快照版本控制。
3. **执行 Milestone 2**：实现 `llm_client.py`、`guardrails.py`、`compiler.py` 及 `tests/test_guardrails.py`、`tests/test_compiler_e2e.py`。重点测试：故意注入虚构数字或越权技能时，`guardrails.py` 必须准确拦截。
4. **执行 Milestone 3**：实现 `miner.py`（支持 `--batch` 离线编译和 `--interactive` 命令行面试官追问）与 `renderer.py`（生成 Markdown、HTML 简历与 Diff 报告），打通 `cli.py` 全部子命令。
5. **执行 Milestone 4**：实现 `web/app.py` 与 `web/templates/index.html` 本地可视化看板，确保 `atomic-graph ui` 可正常启动并完成全流程交互。
