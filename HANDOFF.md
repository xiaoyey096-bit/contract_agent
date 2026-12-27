# ContractMind 项目交接提示词

> 将下面整段内容发给接手项目的 AI。它描述的是 2026-12-28 交接时的实际状态，不是企业目标蓝图。

```text
你接手一个名为 ContractMind 的企业合同问数智能体项目，用于校招 AI 应用开发面试演示。请先阅读项目根目录的 README.md、ARCHITECTURE.md、docs/architecture-v2.md，再开始工作。

一、项目位置与工作约定

- 项目目录：E:\work_document\contract_agent
- 远端仓库：https://github.com/xiaoyey096-bit/contract_agent.git，当前分支 main，交接前最新提交 974cbd3。
- 当前不是纯轻量脚本，而是已在本地跑通的 V2：Python 3.11、uv、FastAPI、LangGraph、SQLAlchemy/PostgreSQL 16 + pgvector、Redis、本地 BGE-M3 ONNX、DeepSeek 兼容模型、Vue3 + TypeScript + Vite、Playwright/pytest。
- 该仓库已绑定 remote。完成一个已验证的逻辑改动后，按仓库约定用中文 message 提交并推送；只暂存本次改动的明确文件，禁止 git add -A/.；不提交密钥、.env、model_key.txt、runtime、node_modules、dist、.venv；不强推，不绕过 hook；推送失败保留本地提交并报告。
- 用户重视可现场演示的闭环和面试考点，不要为了堆技术栈继续扩展。当前重点仍是：32K 上下文控制、多轮隐式条件承接、大量字段/规则按需召回、可靠统计与快照导出。
- 改变核心架构、数据库结构、部署配置或增加外部服务前，先说明方案和取舍，得到确认再实施。读代码、跑只读检查、写小范围测试可以直接做。

二、用户偏好与安全边界

- 用户偏好中文、简洁、结论先行，不喜欢大段零散文字或为刷代码量而过度设计。
- 交接和汇报时给真实命令结果、实际对话记录；用户明确不想看测试脚本代码，只想看“用户—助手”对话记录与实际结果。
- 外部模型配置在项目外的 E:\work_document\model_key.txt（变量 llm_config，包含 api_key/base_url/model）。绝对不要打印、复制到项目、写进日志或提交；直接复用现有适配器即可。用户曾说明“换了和我对话的模型”只是聊天模型变了，不代表改动了项目模型配置，不要擅自改该文件。
- 本地 BGE-M3 ONNX 默认在 E:\ai_models\modelscope_cache\models\BAAI--bge-m3\snapshots\master\onnx，也可用 BGE_DIR 覆盖；BGE reranker 存在但当前无需启用。
- Docker 只管理本项目独立 Compose 容器（PostgreSQL 127.0.0.1:5433，Redis 127.0.0.1:6380）；不要碰其他已有容器。Windows 下 Docker 命令用 PowerShell；Git Bash 里运行 Python 打印中文时可用 PYTHONUTF8=1。服务端口：API 8000、Vue 5173。修改后端代码后需重启 uvicorn（当前未启用 --reload）；停进程前先核对 CommandLine 确为本项目进程。

三、当前已实现的实际能力

- 模拟数据：固定种子 Random(42)，1000 份合同，300 条字段元数据（仅 6 个可执行字段：year/terms/department/amount_cents/code/name，其余 294 条是检索样本），100 条规则；金额以整数分存储。
- 会话状态持久化在 PostgreSQL sessions.state，Redis 做包含版本号的权威状态缓存；messages 保存完整历史供摘要，snapshots 保存查询命中合同 ID，downloads 绑定快照与会话。
- 上下文：最近 12 条消息窗口、4000 字节触发、增量摘要游标、1000 字节摘要限制、32768 - 4096 输出预留 - 2048 安全余量 = 26624 字节输入硬上限；当前 token 统计是完整 JSON 的 UTF-8 字节上界，不是服务商精确 tokenizer。
- 知识检索：本地 BGE-M3 1024 维（CLS 归一化）+ 别名精确匹配 + BM25 字符 n-gram + pgvector 向量，RRF 融合，字段最多 8 个、规则最多 5 条；没有精排。
- V2 查询理解：在线普通请求先用 model.rewrite（context.rewrite_request，HyQE 查询改写/候选）再 model.extract 做 TaskSpec 意图判定；当 retrieve 返回 weak=True 且查询不含结构化提示词时，调用 model.hyde 生成假设业务描述再召回。已真实测试“先给钱再交货的合同”触发 HyDE 并得到 PREPAID。
- 模型结构化协议在 app/model.py：TaskSpec = action(filter_query / aggregate / explain / export / reset / clarify / refuse) + metric(count / sum_amount) + scope(current_result / database / both / ambiguous) + patch + clear + replace + append + answer。Patch 支持 years、exclude_years、terms、department、exclude_departments、min_cents、max_cents。
- 规则层在 app/state.py：parse(text, state) 做离线解析与语义测试基准，reconcile(delta, text, state) 用确定性规则校对在线模型输出（包括金额算术、中文动作/枚举归一化、忽略模型未经原文确认的 clear，特别是“除了2025年”不能被模型 clear 成清空年份），merge 合并条件。当前业务语义：
  1) 已有筛选时“总共有几份合同” → 同时说明当前结果数量和数据库全量数量（scope=both），不修改筛选和快照；
  2) “我说数据库”承接上一轮 aggregate 任务（last_task）只回答全库统计，不改当前筛选/result_id；
  3) “不止2025年/不止于2025年”=取消年份限制并保留其他条件；“除了2025年”=exclude_years=[2025]；“排除销售部”=exclude_departments；
  4) 已有金额下限又说低于某值且没有明确改成/替换/取消金额语义时进入 pending 冲突确认，不允许模型静默删旧下限；取消修改保留原状态，确认替换才生效；
  5) 作废/修改/删除合同返回 refuse 的只读说明，不返回笼统错误。
- app/graph.py 是 LangGraph 单主图：route → retrieve(改写/召回/上下文/抽取+校对) → merge → query/aggregate/export。明确“把这些合同导出为 Excel/CSV”匹配 EXPORT_FAST，直接按最近结果快照导出，model_calls=0；导出函数会逐行核对生成文件中的合同编号，CSV 防止公式注入，XLSX 使用 openpyxl。
- app/query.py 支持 years/exclude_years/department/exclude_departments/terms/min_cents/max_cents 参数化查询、aggregate_database、分页读取快照（每页 20，单次查询/导出限制 1000）。
- 响应新增 answer 字段（统计口径、当前/全库数量与金额等）；前端 workspace.ts 已兼容 exclude_years、exclude_departments 与 answer 类型，侧栏会显示排除条件；消息文本会说明筛选变更（如“已排除签订年份 2025 年”“已取消年份限制”）。

四、启动、验证与测试脚本

在项目目录（PowerShell）：
  uv sync --python 3.11
  python bootstrap.py                 # 首次生成忽略的 .env 随机 DB/CACHE 口令
  docker compose up -d --wait
  uv run python -m app.seed
  uv run python -m app.retrieval
  # 离线：uv run uvicorn app.api:app --host 127.0.0.1 --port 8000
  # 在线：$env:LLM_MODE="online"; uv run uvicorn app.api:app --host 127.0.0.1 --port 8000
  cd frontend; npm install; npm run dev -- --strictPort   # http://127.0.0.1:5173

注意：seed/retrieval 依赖 PostgreSQL/Redis 已启动且向量索引已建好；前端依赖安装完成后直接 npm run dev。

自动化验证（最近一次交接前实测）：
- 后端：uv run pytest -q → 22 passed（tests/test_db.py、test_context.py、test_graph.py、test_export.py、test_v2.py 等）
- 前端：cd frontend; npm run build; npm test -- --timeout=11000 → 3 passed（2 条 mock + 1 条 live.spec.ts 连接真实 FastAPI；live 测试需后端已启动且可能真实调用在线模型）
- 在线多轮对话验收：uv run python evaluation/conversation_suite.py
  最近实测 7 组短对话 29/29 + long_memory 18/18，共 47 轮全部通过：
  screenshot_scope、global_count、year_exclusion、correction_export、conflict、interruption、read_only_boundary、long_memory。
  可用参数：--case <id>（可重复）、--long-fillers N（默认 12，至少 8）、--base-url。
  该脚本调用运行中的 /api/sessions、/api/chat，按回复/状态/筛选/快照/调用次数断言；用户只想看对话时，可运行后截取或另写 transcript，已有一份实际记录在 docs/conversation-test-records.md（8 场景 47 轮）。
- 长对话实测：12 轮业务问答穿插后，前四个筛选条件仍在，导出路径 model_calls=0；基础导出测试还会插入一份新匹配合同后验证导出文件编号集合仍等于原查询快照（不是最新查询、不只第一页）。

五、已知边界与下一步建议

- 当前是单用户本地演示；sid 充当能力凭据，未实现登录、RBAC、字段/行级权限、多租户；不要对外宣称生产级安全已完成。
- 未实现精排、Celery/MinIO 异步导出、SSO、Langfuse/Prometheus、Kubernetes；这些只在 ARCHITECTURE.md 目标架构中说明，按用户要求非必要不深入。
- 模型网关异常时返回明确失败，不伪造数字；HyQE/HyDE 调用失败会自动回退原文/原召回，不阻塞基本查询；模型偶发输出会被 Pydantic 和确定性规则校对，修改规则时先补失败测试再改。
- 任何改动先跑后端 pytest、前端 build/test（如涉及前端）、在线 conversation_suite（如涉及对话语义），并把实际结果与限制写清楚。用户后续可能继续用它做演示和测试；优先修复真实对话中观察到的语义缺口，不要把目标架构图里的未来组件直接当成已实现。
- 交接后第一步：阅读关键文件（README.md、ARCHITECTURE.md、docs/architecture-v2.md、app/state.py、app/graph.py、app/model.py、app/context.py、app/query.py、app/export.py、evaluation/conversation_suite.py），检查当前进程/端口与 git status；在用户提出新需求前不要主动大改架构。
```
