# 01 — 产品需求文档与系统架构设计（PRD & Architecture）

## 1. 产品定位与核心痛点

### 1.1 背景与痛点
求职者在维护简历和针对不同岗位定制简历时存在三大结构性痛点：
1. **静态简历失真与割裂**：一份固定 PDF 无法同时兼顾不同侧重点的岗位（例如同一段 AI 工程经历，投“AI 解决方案/FDE”需要突出业务流重构与交付效率，投“AI 工程化/Evals”需要突出数据清洗、评测基准与推理成本）。
2. **原始素材散乱难复用**：真实的项目细节、数据指标和踩坑复盘散落在旧简历、周报、技术笔记和聊天记录中，每次手工整理极其耗时。
3. **直接用大模型改简历的“幻觉灾难”**：将杂乱素材和 JD 直接丢给 LLM 生成简历，极易出现**无中生有的量化指标（如编造 99.9% 准确率）**或**技术栈越权夸大（把仅了解的工具写成精通）**，导致面试被深挖时当场露馅。

### 1.2 核心解决方案：原子经验库（Master Experience Graph）
将个人职业经历重构为**“先离线编译为结构化零件库，再在线按 JD 靶向组装，最后经确定性护栏审计”**的工程化流水线：
- **原子化存储**：每段项目经历被拆解为 `业务背景 (Context)` + `独立战绩原子 (AtomicBullets)` + `踩坑与权衡 (Pitfalls)` + `叙事视角提示 (AngleHints)`，并绑定不可篡改的 `硬性事实白名单 (HardFacts)`。
- **双层防幻觉**：结合 **Python 代码级确定性规则校验**（数字提取比对、技能分级白名单、引用 ID 溯源）与 **独立 LLM 语义蕴含审计**，确保生成的每一句话 100% 忠于原始事实。
- **伴生面试防御指南**：在生成定制简历的同时，自动抽取所选项目关联的 `PitfallRecord`，生成针对该岗位的《面试防深挖小抄》。

---

## 2. 系统架构与数据流图

```text
================================================================================
                        阶段一：离线挖掘与版本沉淀 (Miner)
================================================================================
  [基础旧简历 base_resume.txt]  ──┐
  [非格式化笔记 raw_notes.txt]  ──┼──► [Miner Agent (批量抽取 / 面试官追问)]
  [增量新复盘 new_notes.txt]    ──┘               │
                                                  ▼
                                 [Pydantic Schema 强校验]
                                                  │
                                                  ▼
                         ┌─────────────────────────────────┐
                         │   data/master_profile.yaml      │◄── 自动快照备份
                         │  (Single Source of Truth 唯一底座) │    data/history/
                         └─────────────────────────────────┘
                                                  │
==================================================│=============================
                        阶段二：在线靶向编译与护栏审计 (Compiler & Guardrails)
==================================================│=============================
                                                  ▼
  [目标岗位 JD target_jd.txt] ────────► [Compiler Agent]
                                        ├─ 1. 卡片路由筛选 (Top 2-3 Cards)
                                        ├─ 2. 原子条目勾选 (Top 2-4 Bullets/Card)
                                        ├─ 3. JD 术语对齐改写 (不改事实与指标)
                                        └─ 4. 生成破冰招呼语 + 面试防深挖小抄
                                                  │
                                                  ▼
                                   [Dual-Layer Guardrails]
                                   ├─ Layer 1: Python 正则数字 & 白名单硬校验
                                   └─ Layer 2: 独立 Reviewer 语义蕴含审计
                                         │               │
                                    [未通过]          [通过]
                                         │               │
                             (携带违规原因自动重写 ≤2次)  ▼
                                        [Renderer 渲染输出]
                                        ├─ tailored_resume.md   (Markdown 简历)
                                        ├─ tailored_resume.html (排版可打印简历)
                                        ├─ diff_report.md       (改写前后逐条对比)
                                        └─ tailored_package.json(完整结构化结果包)
```

---

## 3. 核心功能模块详细规格

### 3.1 模块 A：经验挖掘器 (`miner.py`)
支持三种运行模式：
1. **Batch 编译模式 (`mine --resume ... --notes ...`)**：
   - 将基础简历（提供公司、时间线、学历等骨架）与非格式化笔记（提供技术细节、数据指标、踩坑记录）融合。
   - **缺失指标保护机制**：若某条战绩缺少量化数据且原文未提及，严禁模型猜测数字，必须填入 `"[待补充量化指标] <客观定性描述>"`，并在终端列出待补充清单提醒用户。
2. **Socratic 交互式访谈模式 (`interview`)**：
   - 读取现有草稿或 `master_profile.yaml`，作为“资深技术面试官”发起多轮对话，每次只提 1–2 个高价值追问（聚焦业务痛点、技术选型权衡、真实指标与线上故障），用户输入 `done` 后自动编译并更新 YAML。
3. **增量追加模式 (`merge --notes ...`)**：
   - 读取已有的 `master_profile.yaml` 和新增的一段笔记，智能判断是归入已有 `ExperienceCard`（追加 `AtomicBullet` 或 `PitfallRecord`）还是新建卡片，保留已有 `card_id` 和 `bullet_id` 不变。

### 3.2 模块 B：靶向编译器 (`compiler.py`)
输入 `master_profile.yaml` 与目标 `target_jd.txt`，输出 `TailoredPackage`：
1. **岗位画像拆解**：提取 JD 的核心方向标签（如 `FDE_Solution` 业务交付型 vs `AI_Engineering` 工程架构型）、硬性技能要求与核心业务痛点。
2. **图谱路由与筛选**：
   - 计算每张 `ExperienceCard` 与 JD 的相关性，挑选最匹配的 2–3 张卡片，并按匹配度降序排列。
   - 从每张入选卡片的 `bullets` 中勾选最契合的 2–4 条，并参考卡片内 `angle_hints` 决定叙事侧重点。
3. **受限术语对齐（Constrained Alignment）**：
   - 将原始描述中的口语化或通用表述对齐到 JD 的专业词汇（如将“写脚本检查结果”对齐为“搭建自动化评测基准与输出校验护栏”），但保持核心动作、技术组件与数字指标原封不动。
   - 每条输出必须绑定 `source_bullet_ids: List[str]`，实现像素级溯源。
4. **伴生产物生成**：
   - `greeting_pitch`：80–120 字的高信噪比破冰招呼语（痛点切入 + 最硬核对口战绩），强制过滤空洞 AI 套话。
   - `interview_cheat_sheet`：提取入选卡片的 `pitfalls`，转化为“面试官可能的深挖问题 + 基于真实踩坑的应答要点”。

### 3.3 模块 C：双层防幻觉护栏 (`guardrails.py`)
任何 `TailoredPackage` 在对外输出前，必须通过以下两道关卡：
1. **Layer 1 — 确定性规则审计（Deterministic Code Guardrails）**：
   - **数字零新增检查**：正则提取生成简历与招呼语中的所有数字/百分比/倍数（排除 2020–2030 年份），核对每一个数字是否均存在于 `master_profile.yaml` 的对应源文本中。
   - **技能白名单与分级检查**：`selected_skills` 必须是 `skills_core ∪ skills_familiar ∪ skills_exposed` 的子集；若生成的简历文本中将 `skills_exposed` 中的技能搭配了“精通”、“主导”、“深入掌握”、“expert”等高熟练度修饰词，直接判定为 `SKILL_INFLATION` 违规。
   - **硬事实一致性检查**：公司名称、起止时间、职位名称必须与 `HardFacts` 完全一致。
   - **引用有效性检查**：所有 `source_bullet_ids` 必须真实存在于对应的 `ExperienceCard` 中，禁止空引用。
2. **Layer 2 — 语义蕴含审计（Semantic Entailment Reviewer）**：
   - 调用独立 Prompt 审查每一条 `tailored_bullet` 与其引用的原始 `AtomicBullet`（`action` + `tech_detail` + `metric` + `raw_evidence`），判断是否存在**职责拔高**（如把“参与协助”改写为“独立主导架构设计”）或**效果夸大**。

### 3.4 模块 D：CLI 与本地 Web 看板 (`cli.py` & `web/app.py`)
1. **CLI 命令集（`atomic-graph`）**：
   - `atomic-graph init --use-mock`：用 `mocks/golden_master_profile.yaml` 初始化 `data/master_profile.yaml`。
   - `atomic-graph mine --resume <path> --notes <path>`：从非结构化文本编译经验库。
   - `atomic-graph interview`：启动交互式经验挖掘访谈。
   - `atomic-graph merge --notes <path>`：增量合并新笔记到现有经验库。
   - `atomic-graph compile --jd <path> [--out-dir <dir>]`：针对指定 JD 编译定制简历并执行防幻觉审计。
   - `atomic-graph inspect`：在终端以结构化表格查看当前经验库统计、卡片列表与缺失指标项。
   - `atomic-graph ui [--port 8000]`：启动本地 FastAPI Web 可视化看板。
2. **本地 Web 看板（单页应用，无前端构建步骤）**：
   - **Tab 1（经验库资产图谱）**：卡片式展示 `master_profile.yaml` 中的所有 `ExperienceCard`、技能分级标签与待补充指标提醒。
   - **Tab 2（JD 靶向编译器）**：左侧粘贴 JD 文本点击“编译”，右侧实时展示匹配度评分、防幻觉审计徽章（Pass/Fail 及具体规则校验明细）、定制破冰语、逐条 Diff 对比、HTML 简历预览及《面试防深挖小抄》。
