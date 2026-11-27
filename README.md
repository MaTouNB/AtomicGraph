# AtomicGraph — 原子经验库与双层防幻觉简历编译引擎

本地优先（Local-First）的个人原子经验资产管理、JD 靶向组装与双层防幻觉审计系统。

## 核心特性

- **单一事实来源（Single Source of Truth）**：所有下游简历、破冰招呼语、面试防深挖小抄均严格溯源至 `data/master_profile.yaml` 中的具体字段与 `bullet_id`。
- **非破坏性版本快照**：每次更新 `data/master_profile.yaml` 前自动备份历史版本至 `data/history/master_profile_v{N}_{YYYYMMDD_HHMMSS}.yaml`。
- **双层防幻觉护栏（Dual-Layer Guardrails）**：
  - **Layer 1 确定性代码护栏（< 10ms，零 Token）**：正则数字提取与差集校验（豁免 2010–2030 年份）、技能白名单检查、`skills_exposed` 夸大词窗口拦截、`source_bullet_ids` 溯源与公司/时间硬事实核验。
  - **Layer 2 语义蕴含审计**：独立 Reviewer 审查职责拔高、熟练度注水、场景编造与指标偷换，未通过时自动携带违规明细重试修正（`max_retries=2`）。
- **多模式经验挖掘器**：支持旧简历 + 非格式化笔记批量编译（`mine`）、命令行面试官交互追问（`interview`）与增量笔记合并（`merge`），缺失数字自动标记 `[待补充量化指标]`。
- **开箱即用本地 Web 工作台**：FastAPI + Jinja2 + Tailwind CDN，零前端构建依赖，支持在线 JD 编译、审计徽章查看、逐条 Diff 对比、面试小抄与一键导出 5 份交付文件。

## 快速开始

### 1. 安装依赖

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

### 2. （可选）配置大模型 API

复制 `.env.example` 为 `.env` 并填写任意 OpenAI 兼容接口（OpenAI / DeepSeek / Qwen / Ollama）：

```bash
cp .env.example .env
```

> 若暂未配置 `LLM_API_KEY`，CLI 与 Web 工作台会自动切换至内置的离线确定性模拟引擎，并继续执行完整的 Layer 1 防幻觉护栏校验，开箱即可体验全流程。

### 3. 三步体验完整流程

```bash
# 1. 用内置黄金 Mock 样本初始化经验库
atomic-graph init --use-mock

# 2. 在终端查看结构化经验卡片与技能三级白名单
atomic-graph inspect

# 3. 针对目标 JD 编译定制简历并导出 5 份交付文件至 data/outputs/
atomic-graph compile --jd mocks/mock_jd_fde.txt

# 4. 启动本地 Web 可视化工作台（浏览器访问 http://127.0.0.1:8000）
atomic-graph ui --port 8000
```

## CLI 命令总览

| 命令 | 说明 |
| :--- | :--- |
| `atomic-graph init --use-mock` | 使用黄金样本初始化 `data/master_profile.yaml` |
| `atomic-graph mine --resume <file> --notes <file>` | 融合旧简历与非格式化笔记编译原子经验库 |
| `atomic-graph interview` | 启动交互式资深面试官追问并编译入库 |
| `atomic-graph merge --notes <file>` | 增量合并新项目复盘并保留已有 ID |
| `atomic-graph compile --jd <file> [--out-dir data/outputs]` | JD 靶向编译、双层防幻觉审计并导出 5 份文件 |
| `atomic-graph inspect` | 查看经验库概览、技能分级与待补充指标清单 |
| `atomic-graph ui [--port 8000]` | 启动本地 FastAPI 可视化工作台 |

## 运行测试

```bash
pytest -v
```
