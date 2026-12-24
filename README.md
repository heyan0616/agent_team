# Nexus — AI Virtual Team OS

> Phase 2A（LangGraph runtime）、2B（Deep Agents harness）、2C（React Flow workflow canvas）、
> 2D（身份/工作空间、Webhook、MCP、HTTP 连接器）、2E（PostgreSQL、持久队列、独立 worker）、
> 2F（高级 HIVE 拓扑、跨 Run 记忆、评测与质量门）与 2G（Docker Compose 交付、部署/恢复
> runbook、部署拓扑图与最终回归）均已完成并通过自测，见 [Phase 2 roadmap](docs/PHASE2_ROADMAP.md)。

Nexus 是一个本地优先的 AI 虚拟团队平台：把 **Agent、Skill、Tool、Workflow、HIVE** 做成可编辑、可校验、可观察、可审批的资产，并通过统一的 Run 生命周期与事件流驱动前端。默认完全离线可运行，内置的 **Studio Demo Engine** 会明确标注为演示引擎，不会伪装成真实模型。

- 后端：FastAPI + Pydantic v2 + APScheduler + LangGraph（Workflow runtime）
- 前端：React 18 + TypeScript + Vite（自定义设计令牌样式，字体与图标全部本地打包）
- 存储：默认使用可读 YAML/JSON 与本地工作区；可选 PostgreSQL 存储定义与 Run/事件，可选 SQLite/PostgreSQL/Redis 持久队列与独立 `nexus worker`；默认仍不连接 PostgreSQL。详见 [扩容与持久执行](docs/SCALE_OUT.md)
- 实时：全局 WebSocket（Run 事件按 `sequence` 可重放）+ 会话 WebSocket
- 控制面与集成：可选 Bearer Token 认证、用户/角色/工作空间与审计；HMAC Webhook 触发/订阅；MCP（stdio + Streamable HTTP）客户端与只读服务端；声明式 HTTP Tool 连接器

更完整的架构、领域模型、API 与存储说明见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)、[docs/DOMAIN_MODEL.md](docs/DOMAIN_MODEL.md)、[docs/API.md](docs/API.md)、[docs/STORAGE.md](docs/STORAGE.md)、[docs/CONFIGURATION.md](docs/CONFIGURATION.md)。GitHub/Jira 配方见 [docs/CONNECTORS.md](docs/CONNECTORS.md)；容器部署与运维见 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)；分阶段任务与验收证据在 [BACKLOG.md](BACKLOG.md)。

## 界面预览

![Nexus Command Center — desktop](docs/screenshots/mission-control-dashboard-dark.png)

![HIVE 蜂巢画布 — 悬停 Agent 档案](docs/screenshots/mission-control-hive-hover-dark.png)

更多当前界面截图：[Dashboard 浅色](docs/screenshots/mission-control-dashboard-light.png)、[HIVE 蜂巢画布（4 成员）](docs/screenshots/mission-control-hive-canvas-4-dark.png)、[HIVE 蜂巢画布（10 成员）](docs/screenshots/mission-control-hive-canvas-10-dark.png)、[HIVE 蜂巢画布（19 成员）](docs/screenshots/mission-control-hive-canvas-19-dark.png)、[添加成员](docs/screenshots/mission-control-hive-canvas-add-dark.png)、[移动端 Dashboard](docs/screenshots/mission-control-dashboard-390-dark.png)、[移动端 HIVE 画布](docs/screenshots/mission-control-hive-canvas-390-dark.png)。部署拓扑见 [nexus-deployment.svg](docs/diagrams/nexus-deployment.svg)。

![Skill Studio — Files](docs/screenshots/skill-studio-files-1440-dark.png)

Skill Studio 的更多画面：[Basics](docs/screenshots/skill-studio-basics-1440-dark.png)、[Execution](docs/screenshots/skill-studio-execution-1440-dark.png)、[Try it](docs/screenshots/skill-studio-test-1440-dark.png)。

![Skill Studio — XLSX preview](docs/screenshots/skill-file-preview-xlsx-1440-dark.png)

Skill Studio 的文件预览：[Markdown](docs/screenshots/skill-file-preview-markdown-1440-dark.png)、[Python](docs/screenshots/skill-file-preview-python-1440-dark.png)、[CSV](docs/screenshots/skill-file-preview-csv-1440-dark.png)、[JSON](docs/screenshots/skill-file-preview-json-1440-dark.png)、[浅色 Markdown](docs/screenshots/skill-file-preview-markdown-1440-light.png)、[390px JSON](docs/screenshots/skill-file-preview-json-390-dark.png)、[无效 JSON 回退](docs/screenshots/skill-file-preview-invalid-json-1440-light.png)。

![Tools editor — searchable Builtin handler picker](docs/screenshots/tools-editor-handler-picker-1440-dark.png)

Tools editor 按实现方式显示专用配置：[Builtin handler](docs/screenshots/tools-editor-builtin-1440-dark.png)、[HTTP request](docs/screenshots/tools-editor-http-1440-dark.png)、[Python](docs/screenshots/tools-editor-python-1440-dark.png)、[MCP](docs/screenshots/tools-editor-mcp-1440-dark.png)；[390px 移动端](docs/screenshots/tools-editor-handler-picker-390-dark.png)，以及[对齐后的 skills 卡片](docs/screenshots/library-skills-aligned-1440-dark.png)。

## 快速开始

环境要求：Python 3.11+、Node.js 20+、npm；`uv` 可选但推荐。

```bash
# 1. 安装后端（任选其一）
uv venv .venv
uv pip install --python .venv/bin/python -e ".[dev]"
# 或：python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
# 可选：启用 Deep Agents harness
uv pip install --python .venv/bin/python -e ".[deepagents]"
# 可选：启用 MCP 客户端（stdio / Streamable HTTP）
uv pip install --python .venv/bin/python -e ".[integrations]"
# 可选：启用 PostgreSQL 存储/队列，或 Redis 队列
uv pip install --python .venv/bin/python -e ".[postgres]"
uv pip install --python .venv/bin/python -e ".[redis]"

# 2. 安装并构建前端（构建产物由后端一起托管）
cd frontend && npm install && npm run build && cd ..

# 3. 启动（默认 http://127.0.0.1:8000）
.venv/bin/nexus serve
```

首次启动会自动写入一组可直接体验的演示资产：8 个 Agent、17 个 Skill（含 5 个 Skills 2.0 示例，覆盖 prompt-only、Inline Python 与三个 Handler）、6 个 Tool、4 个 Workflow、3 个 HIVE、12 个模板（覆盖 Product、Engineering、Content、Research、Game、Video、Investment、Learning、General 场景），并保留到 `workspace/`。如果希望从空白工作区开始：

```bash
.venv/bin/nexus serve --no-seed --workspace ./my-workspace
```

端口被占用时可以换端口；后端会同时托管 `/api/v1`、WebSocket 与构建后的 SPA，因此换端口后不需要改前端配置：

```bash
.venv/bin/nexus serve --port 8010
```

### 开发模式

```bash
# 终端 A：后端
.venv/bin/nexus serve --reload
# 终端 B：前端 Vite 开发服务器（默认 5173，/api 代理到 8000）
cd frontend && npm run dev
```

如果开发端口不是 8000，请在 `frontend/vite.config.ts` 中同步代理目标，或用 `VITE_API_BASE` 显式指定后端；生产构建默认使用同源 `/api/v1`，适合由 `nexus serve` 一体化托管。

### Docker Compose（可选）

需要 Docker Engine 与 Compose v2。基础栈只需要 Docker：它启动 API 和独立 worker，使用文件系统中的工作区数据与 SQLite 持久队列，**不需要 PostgreSQL 或 Redis**。

```bash
cp .env.compose.example .env   # 可按需修改 NEXUS_PORT，默认 8000
docker compose up -d --build
docker compose ps
```

打开 <http://127.0.0.1:8000>。API 容器同时托管 `/api/v1`、WebSocket 与构建后的 SPA；工作区数据保存在命名卷 `nexus_data`（容器内 `/data`）。如果 8000 已被占用，可先在 `.env` 设置 `NEXUS_PORT=18000`，再执行上面的 `docker compose up -d --build`。

PostgreSQL 与 Redis 是**可选的扩容/持久化组合**，不是 Docker 模式运行所必需。只在需要对应后端时叠加 overlay：

| 目标 | 启动命令 | 存储 | 队列 |
|---|---|---|---|
| 基础栈（无需额外服务） | `docker compose up -d --build` | 文件系统（`nexus_data`） | SQLite |
| + PostgreSQL | `docker compose -f docker-compose.yml -f docker-compose.postgres.yml up -d --build` | PostgreSQL | PostgreSQL |
| + Redis | `docker compose -f docker-compose.yml -f docker-compose.redis.yml up -d --build` | 文件系统（`nexus_data`） | Redis |
| + 两者 | `docker compose -f docker-compose.yml -f docker-compose.postgres.yml -f docker-compose.redis.yml up -d --build` | PostgreSQL | Redis |

`docker compose stop` 停止容器但保留数据；`docker compose down` 删除容器与网络但保留命名卷；**`docker compose down -v` 会删除数据卷**。备份、恢复、故障排查及环境变量说明见 [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)。

## 主要能力

- **Command Center / Dashboard**：查看资产、Run 状态与实时活动概览。
- **Agents、Skills、Tools、Templates**：可视化浏览、创建、编辑、校验、删除；Tool 支持声明 JSON Schema、权限策略与测试调用，并按实现方式显示专用配置：Builtin handler 从可搜索的 `/tools/handlers` 注册表选择，HTTP 配置 URL / Headers / Query / Body，Python 使用受限 inline sandbox，MCP 配置 Server 并 Discover remote tools。
- **Skills 2.0 / Skill Studio**：按 Agent Skills 包结构编辑 discovery（name / description / tags / license / compatibility / metadata / allowed tools）、playbook、`scripts/`、`references/` 与 `assets/` 文件；Files 默认使用带语法高亮 / Markdown / JSON / CSV / XLSX / 图片 / 二进制 hex 的类型化预览，可切回文本编辑；支持 prompt-only、受限 inline Python 子进程与可信 backend handler 三种执行模式，并可上传 / 保存二进制 base64 资产。可在未保存时校验与试运行；保存后的可执行 Skill 会作为 `skill__<slug>` 工具提供给 Agent，并以 tool Step 记录结果。Library 内置 5 个 `example-*` 示例，描述里写明各自包含的文件与执行模式（见 [Skills 2.0](docs/SKILLS.md#built-in-skills-20-examples)）。
- **Workflow Builder**：DAG 画布/列表双视图、节点配置、连线、校验；支持 `agent`、`tool`、`condition`、`parallel`、`join`、`human_approval`、`subflow`、`transform`、`delay` 等节点。
- **LangGraph runtime**：默认 `runtime.workflow_runtime=langgraph`；Workflow 通过编译后的 LangGraph `StateGraph` 执行，SQLite checkpointer 支持进程重启后从上次检查点恢复。
- **Deep Agents harness**：Agent 可选 `harness: deep_agents`（默认 `native`）；通过真实的 `deepagents.create_deep_agent` 运行，Nexus 的工具有效范围、预算、步骤与事件仍由平台记录与约束；Studio 离线引擎与 OpenAI-compatible 模型均可用。
- **HIVE Builder**：coordinator / parallel specialist / review-debate / tournament / consensus / market 六种拓扑，成员选择、预算、轮次、交付物契约；高级拓扑由 LangGraph 状态图驱动并有界重规划。运行后展示任务板、协作消息、审查与最终报告。
- **Run Center 与 Run Control Room**：实时状态与事件时间线、节点/Agent 轨迹、工具与审批、Artifact 内容、暂停/继续/取消/重试、审批决策；WebSocket 断线后按 `sequence` 回放，界面明确显示连接状态。
- **Chat**：与团队顾问对话，生成团队 Blueprint 并应用到资产库；可讨论并创建新的 Workflow/HIVE 草案。
- **Schedules**：间隔/固定时间/Cron 三类触发器，时区、并发/失败/错过策略，立即运行与启用/禁用。
- **Settings**：运行参数在线更新（并发数、演示节奏、主题/动效偏好），模型/存储/安全配置只读展示，敏感信息永不回传。
- **Control plane & integrations（2D）**：用户/角色/工作空间/Membership、Bearer Token（仅存哈希、可过期/撤销）、作用域与审计；签名入站 Webhook 触发 Agent/Workflow/HIVE，订阅出站运行事件；MCP stdio/Streamable HTTP 发现并导入工具，另可把 Nexus 以只读 MCP 服务端暴露；HTTP Tool 支持 `${ENV_VAR}` 凭据引用与域白名单。详见 [API](docs/API.md) 与 [连接器配方](docs/CONNECTORS.md)。
- **Durability & scale-out（2E）**：可选 PostgreSQL 存储定义、Run 与事件；SQLite/PostgreSQL/Redis 原子 claim/lease 队列，支持重试、幂等键与心跳续租；`nexus worker` 可独立执行，支持优雅 drain。队列模式下暂停/取消/审批/输入跨进程生效，Worker 丢失后 LangGraph Workflow 从 checkpoint 恢复，非可恢复 Run 明确失败。配置与限制见 [扩容与持久执行](docs/SCALE_OUT.md)。
- **Intelligence & evaluation（2F）**：Agent 可选择加入带显式命名空间与保留上限的跨 Run 记忆；模型 profile 可配置价格，Run 记录估算成本/延迟与 fallback；质量门支持必含词、任一关键词、禁用短语与最小长度，并可反馈重试；`/evaluations` 对离线确定性黄金任务执行 rubric 评分、成本/延迟统计、历史回归比较和 JSONL 导出。

界面支持深浅主题、响应式布局与降低动效偏好；所有状态与数字来自服务端实际响应，不使用伪造进度。

## 测试与验证

```bash
# 后端测试（默认不连接 PostgreSQL；隔离工作区）
.venv/bin/python -m pytest

# 静态检查
.venv/bin/ruff check backend pyproject.toml

# 校验当前工作区的定义与引用
.venv/bin/nexus validate

# PostgreSQL：默认只生成导入计划，不连接、不修改数据库
.venv/bin/nexus migrate-postgres --dry-run

# 独立执行 durable queue 中的 Run（需先启用 runtime.queue 并关闭 embedded_worker）
.venv/bin/nexus worker --workspace ./workspace
```

完整的接口与操作路径见 `docs/API.md`；自动化验证记录见 `BACKLOG.md` 的分阶段验收证据。

2026-12-24 最新实测：后端 `96 passed, 3 skipped`（跳过项为默认不连接的 PostgreSQL 集成测试；`test_skills.py` 覆盖 Skills 2.0、5 个内置示例与文件预览的二进制往返；`test_tools.py` 覆盖 handler 注册表、Python tool sandbox 与上下文相关的实现方式校验）；
设置 `NEXUS_TEST_DATABASE_URL` 后 `backend/tests/test_queue.py` 为 `8 passed`，全量 PostgreSQL
smoke 通过；`ruff check backend pyproject.toml` 通过；前端 `npm run build` 通过。Phase 2F 的
记忆/评测/质量门/fallback 与高级 HIVE 拓扑由 `test_phase2f.py` + `test_phase2f_hive.py` 覆盖；
浏览器冒烟中 `/evaluations` 离线运行 5 个黄金任务得到 5/5、平均 457 ms、估算成本 $0.001608，
评测历史与 HIVE 拓扑选择器正常，0 console/network 错误。Phase 2G 的 Docker Compose 验证覆盖 base
与 PostgreSQL+Redis overlay：API、worker、PostgreSQL、Redis 均 healthy；最近两条队列 Run
（`run_d273a8ac83`、`run_1d3bc81dd0`）均为 `COMPLETED`，重启 API/worker 后仍可读；
`/system/status` 报告 storage=postgres、queue=redis；`test_deployment.py`（3）覆盖部署配置与系统状态报告。
Phase 1 的 Headless Chrome 端到端冒烟覆盖 Dashboard、Workflow/HIVE 运行、
Workflow Builder 与 390 px 移动端，0 console/network 警告或错误，13 个主路由
无页面级横向溢出；截图见 `docs/screenshots/`，部署拓扑见
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) 与 [部署拓扑图](docs/diagrams/nexus-deployment.svg)。
Phase 2 的 17 个桌面 + 17 个移动端路由检查为 0 problems（见 `.tmp/phase2g-browser-report.json`）；
Phase 2A–2G 的自动化与浏览器证据见 `docs/PHASE2_ROADMAP.md`；完整证据见 `BACKLOG.md`。

## 可选：接入真实模型

默认的 `studio` provider 是离线的 **Studio Demo Engine**，会在界面上明确标示。要使用任意 OpenAI-compatible `/chat/completions` 服务：

1. 在环境变量或 `.env` 中设置 `LLM_API_KEY`（此时不会被写进配置或通过 API 返回）。
2. 在 `configs/models.yaml` 中把想使用的模型 profile 的 `provider` 改为 `openai`，`model` 改为你自己的模型名（或 `${LLM_MODEL}`）。
3. 重启 `nexus serve`。

密钥只按环境变量名引用；缺失时对应模型显示为不可用，不会导致平台启动失败。

`harness: deep_agents` 的 Agent 也使用同一组 model profile：Studio profile 走
LangChain ChatModel 离线适配器；OpenAI-compatible profile 走真实
`ChatOpenAI`。Deep Agents 是可选的 `.[deepagents]` 安装项；缺失时会返回明确的
`deep_agents_unavailable` 错误，不会静默回退到 native harness。

## 存储、PostgreSQL 与持久队列（2E）

- 定义与日程：`workspace/{agents,skills,tools,workflows,hives,schedules,templates}`，人工可读、原子写入、版本递增。
- 运行：`workspace/runs/<run_id>/run.json` 与 `events.jsonl`；会话：`workspace/conversations/<id>/`；产物：`workspace/artifacts/<run_id>/`。
- LangGraph checkpoint：`workspace/checkpoints/langgraph.sqlite`（`thread_id` 为 Run ID）。Workflow 运行在默认配置下会从最后一个 checkpoint 恢复；在途节点按 at-least-once 语义可能重新执行。HIVE、显式选择 legacy runtime 或 `storage.checkpoints.backend=memory` 的 Run 无法恢复，会以明确原因失败。
- 控制面/集成状态：`workspace/security/{state.json,audit.jsonl}`、`workspace/webhooks/{state.json,secrets.json,deliveries.json}`、`workspace/mcp/state.json`。Token 只保存哈希；Webhook secret 与 MCP 环境值不进入 Run 快照或 API 列表。
- PostgreSQL（可选，默认关闭）：安装 `.[postgres]` 并设置 `DATABASE_URL`，先用
  `.venv/bin/nexus migrate-postgres --dsn ...` 导入本地定义/模板/日程，再在
  `configs/storage.yaml` 打开 `postgres.enabled`。`PostgresDefinitionStore` 与
  `PostgresRunRepository` 会接管定义、Run 与事件；迁移 SQL 位于
  `migrations/postgres/`（001 初始 + 002 Phase 2E），启动时按顺序幂等应用。
- 持久队列（可选，默认关闭）：`configs/runtime.yaml` 的 `runtime.queue.enabled`
  可切换 SQLite（默认）、PostgreSQL 或 Redis；`embedded_worker: false` 时用
  `.venv/bin/nexus worker` 独立消费。支持原子 claim/lease、心跳续租、重试、
  workspace 级幂等键与优雅 drain。队列模式下跨进程审批/输入/取消生效；worker
  丢失后仅 LangGraph Workflow 可从 checkpoint 恢复，HIVE/Agent 等会明确失败。
  调度器仍只在 API 进程内运行且无 leader 选举；会话、Artifact、checkpoint 与
  安全/集成状态仍在本地工作区文件系统。完整配置与操作见 [docs/SCALE_OUT.md](docs/SCALE_OUT.md)。

## 记忆、质量门与评测（2F）

- **跨 Run 记忆**：Agent 的 `memory_policy` 控制 `enabled`、`namespace`、`retention`（默认 20，上限 200）、`max_chars`（默认 4000）和 `recall_limit`（默认 5，上限 50）。只有设置了非空 `namespace` 且 `enabled` 不为 `false` 的成功输出才会被记住，Recall 在字符预算内按新近度选取，同一 Run/Agent 的旧条目会被覆盖。记忆文件在 `workspace/memory/`，命名空间彼此隔离；可用 `/api/v1/memory/*` 查看、召回和清理。
- **质量门与 fallback**：Agent 的 `quality_gate` 可要求 `required_terms` 全部出现、`required_any` 任一出现、`must_not_contain` 不出现，以及 `min_words`/`min_chars`/`max_attempts`。失败时把缺失项反馈给下一轮（最多 `max_attempts` 次），否则以 `quality_gate_failed` 明确失败。`fallback_profiles` 仅在主 profile 调用失败或超时（`AppError`/timeout）时按顺序尝试，记录 `model.fallback` 事件与 `budget_usage.fallbacks`。
- **评测基准**：`/api/v1/evaluations` 提供黄金任务集、评测运行、历史列表、单条报告和 JSONL 导出；`/evaluations` 页面可针对 Agent 运行选定任务并查看平均分、通过率、延迟、估算成本、Token、记忆召回、基线差值与每任务 rubric 明细。黄金任务在 `workspace/evaluations/corpus.json`，历史报告在 `workspace/evaluations/runs/`。
- **成本/延迟**：模型 profile 的 `pricing.input_per_1k_usd` / `pricing.output_per_1k_usd` 用于估算每次调用的成本；Run 与 Eval 报告显示估算值，不是供应商账单。

## 备份、恢复与故障排查

- **备份**：停止后端后，复制 `workspace/`（定义、日程、Run 历史、会话、Artifact、checkpoint）与 `configs/`、`.env`（如果使用真实模型）即可完成备份。`workspace/runs/<id>/run.json` 是恢复查看历史 Run 快照的入口，`events.jsonl` 是可重放的事件日志；会话在 `workspace/conversations/<id>/`。
- **恢复**：把备份放回原路径并重启。非队列模式下 Workflow 会从 `workspace/checkpoints/langgraph.sqlite` 恢复；队列模式下由重新 claim 到期租约的 worker 恢复并触发 `run.recovered`。无法恢复的未完成 Run（例如 HIVE）标为 `FAILED`（附可读原因），不伪造续跑。PostgreSQL 模式需要同时备份数据库。
- **重置演示数据**：先备份，然后删除 `workspace/` 再启动；首次启动会自动重写演示 Agent/Skill/Tool/Workflow/HIVE/模板。`workspace/preferences.json` 与日程也会被一并重置。
- **页面空白 / 只有 API**：确认已经 `cd frontend && npm run build` 生成 `frontend/dist`；一体化的 `nexus serve` 会托管该目录。开发模式检查 Vite 代理目标与后端端口是否一致。
- **端口被占用**：`nexus serve --port 8010`；前端生产构建同源访问，无需改代理。
- **真实模型不可用**：检查 `LLM_API_KEY` 是否在当前进程/`.env` 中、`configs/models.yaml` 的 profile 是否把 `provider` 改为 `openai`，以及 `LLM_BASE_URL` 是否包含 `/v1`；缺少密钥时系统仍可用，但会明确显示 provider 不可用并保留 Studio Demo Engine。
- **日程没有触发**：调度器仅在后端进程存活期间工作，停止期间错过的一次性/间隔触发不会补跑；查看 `/api/v1/system/status` 的 scheduler 状态与最近一次触发错误。
- **定义校验失败**：`.venv/bin/nexus validate` 会列出缺失引用或非法 Workflow/HIVE 配置；修复对应 YAML 或把 `?force=true` 只用于明确要删除的资产。

## 当前边界

- 调度器是进程内的且没有 leader 选举；请只运行一个开启 scheduler 的 API 进程。
  服务停止期间错过的触发不会在重启后补跑。
- 默认仍是单进程直执行；可启用持久队列与独立 worker。SQLite 队列仅限单机；
  PostgreSQL 模式共享定义/Run/事件，Redis 可做跨 worker 的并发限制，但 checkpoint、
  Artifact、会话与安全状态仍需共享同一工作区文件系统。
- Workflow 支持重启续跑（at-least-once 在途节点）；HIVE 的暂停、取消、审批是协作式检查点，重启时仍按明确原因失败。
- `subflow` 节点已开放执行；工作流和 HIVE 的节点/编排契约保持一致。
- Deep Agents harness 需要可选依赖 `.[deepagents]`，当前仅用于 Agent 定义，不会绕过平台预算、工具有效范围与事件记录。
- 控制面认证默认关闭（`configs/security.yaml: security.auth_enabled: false`，启用后需 `Authorization: Bearer` 或 CLI 引导 Token）；角色/工作空间/Token/Webhook/MCP 的管理目前通过 API/CLI，Settings 页面仍是只读配置展示。MCP 客户端依赖可选的 `.[integrations]`。
- Phase 2G 已完成：多阶段 Dockerfile、base Compose（API + worker）与 PostgreSQL/Redis overlays、部署/恢复 runbook 和部署拓扑图均已验证。容器化交付面向单台 Docker host；调度器仍是单 API 进程且无 leader 选举，Redis/PostgreSQL 队列的 checkpoint、Artifact、会话与安全状态仍需共享同一工作区。
- 默认演示引擎产出确定性的角色化示例内容，不代表真实调研或外部事实。

## Phase 2 技术进展

- **LangGraph（已完成 2A）**：Workflow 默认通过 `LangGraphWorkflowEngine` 驱动真实编译的
  `StateGraph`，`AsyncSqliteSaver` 为每个 Run 保存可恢复 checkpoint。节点执行、审批、
  工具/Agent 调用仍复用平台契约；框架对象不会出现在 API 或业务服务中。HIVE 继续使用
  平台自有引擎。`runtime.workflow_runtime=legacy` 可回退到原有 DAG 循环。
- **Deep Agents（已完成 2B）**：Agent 定义新增 `harness: native | deep_agents`（默认
  `native`）。Deep Agents 路径调用真实 `create_deep_agent`，并通过工具桥复用
  `ToolRuntime`；模型调用、步骤、预算与事件仍由 `AgentExecutor`/`RunManager` 统一记录。
- **React Flow（已完成 2C）**：WorkflowEditor 画布已迁移到 `@xyflow/react` 13；节点拖拽
  结果随原 Workflow 契约持久化，保留节点面板、连线、检查器、校验、JSON/表单视图与
  test-run。桌面与 390px 浏览器审计通过，无 console error。
- **控制面与集成（已完成 2D）**：SecurityService 提供用户/工作空间/角色/Token/审计，
  认证按配置 opt-in；Run/Definition/会话/日程等按工作空间隔离。WebhookService 提供
  HMAC 入站触发和出站事件订阅，`WebhookDelivery` 持久化投递结果。McpService 支持
  stdio 与 Streamable HTTP 的服务端注册、发现和导入，导入工具复用 ToolRuntime 的
  允许列表、审批与事件约定；`nexus mcp-server` 暴露只读的 Nexus 查询工具。
  HTTP Tool 支持 `${ENV}` 凭据解析与精确域名白名单，GitHub/Jira 配方使用同一机制。
- **Durability & scale-out（已完成 2E）**：可选 PostgreSQL 存储定义与 Run/事件；
  `SQLiteJobQueue`/`PostgresJobQueue`/`RedisJobQueue` 提供原子 claim/lease、重试、
  幂等与心跳；`QueueWorker` 可由 API 内嵌或 `nexus worker` 独立运行。`RunManager`
  在队列模式支持跨进程控制与 lease 丢失恢复。实测见 [docs/SCALE_OUT.md](docs/SCALE_OUT.md)
  与 [Phase 2 证据](docs/PHASE2_ROADMAP.md)。
- **Intelligence & quality（已完成 2F）**：`MemoryService` 提供命名空间隔离、保留上限和
  字符预算内的跨 Run 召回；`EvaluationService` 为每个黄金任务创建普通 Agent Run 并做本地
  rubric 评分、成本/延迟汇总和历史回归比较；`AgentExecutor` 支持质量门反馈重试、模型
  fallback 与价格估算。`tournament`/`consensus`/`market` HIVE 拓扑由 LangGraph 状态图驱动，
  受 `collaboration.max_rounds` 约束。实测与截图见 [Phase 2 证据](docs/PHASE2_ROADMAP.md)。
- **Delivery（已完成 2G）**：多阶段 `Dockerfile`（`node:22-alpine` 构建前端 →
  `python:3.13-slim` 运行后端）、`docker/entrypoint.sh`、base Compose（API + worker，文件系统 +
  SQLite 队列）以及 `docker-compose.postgres.yml` / `docker-compose.redis.yml` overlays；
  `AVT_STORAGE_TYPE`、`AVT_QUEUE_BACKEND`、`AVT_QUEUE_ENABLED` 等部署环境变量可覆盖配置。
  `docs/DEPLOYMENT.md` 包含部署、扩缩容、备份恢复与故障排查；部署拓扑由 Archify 校验并导出为
  [docs/diagrams/nexus-deployment.svg](docs/diagrams/nexus-deployment.svg)。

---

设计目标、领域模型和验收清单来自仓库中的 Phase 1 实施方案。当前界面设计系统与复用指南见 [docs/UI_DESIGN_SYSTEM.md](docs/UI_DESIGN_SYSTEM.md)（Blueprint Console · Mission Control；`design-system/nexus-virtual-team/MASTER.md` 已废弃）。Mission Control 的静态参照在 [docs/mockups/dashboard-proposed.html](docs/mockups/dashboard-proposed.html)。
