# ContractMind｜企业合同问数智能体 V1

面向业务人员的合同查询、筛选、统计与导出 Agent。项目重点不是让大模型记住全部历史，而是把准确记忆交给结构化状态，把海量业务知识交给按需检索，把查询和导出交给可验证的程序。

当前仓库交付可运行的第一版；企业目标架构与扩展设计见 [ARCHITECTURE.md](ARCHITECTURE.md)。

## 实际实现范围

| 已实现并验证 | 实现方式 |
|---|---|
| 多轮筛选 | LangGraph 状态图 + 增量 Patch；后端合并、冲突确认 |
| 有限上下文 | 12 条窗口、4000 字节触发、会话摘要游标、26624 字节输入预算 |
| 字段与规则按需召回 | 300 条元数据、100 条规则；本地 BGE-M3 ONNX + 关键词 + 别名 + RRF |
| 真实模型 | DeepSeek 兼容接口，支持增量抽取和增量摘要；离线规则模式可独立演示 |
| 受控查询 | 字段白名单、参数化 SQL、金额整数分、最多返回/导出 1000 条 |
| 快照导出 | 固定命中合同 ID；支持 CSV、Excel；核对文件实际合同编号 |
| 演示端 | FastAPI、命令行、Vue3 工作台、Playwright 浏览器测试 |
| 数据 | PostgreSQL 16 + pgvector、Redis 版本化缓存；固定种子 1000 份模拟合同 |

首版未实现精排模型、Celery、MinIO、SSO、Langfuse、生产级 RBAC 和独立多 Agent。不要把这些目标架构能力当作当前已上线能力。

## 运行架构

```mermaid
flowchart LR
  U[浏览器 / CLI] --> A[FastAPI]
  A --> G[LangGraph 单主图]
  G --> R[本地 BGE-M3 + 关键词/别名混合检索]
  G --> C[上下文预算与摘要]
  G --> M[DeepSeek 兼容接口 / 离线规则]
  G --> Q[DSL 条件合并 → 参数化查询]
  G --> E[查询快照 → CSV / Excel]
  R --> P[(PostgreSQL + pgvector)]
  Q --> P
  E --> P
  G --> S[(Redis 版本化缓存)]
  D[(PostgreSQL 模拟合同)] --> U
```

第二版目标架构（含 HyQE、可选 HyDE、意图/范围判定、规则闸门和事实校验）见 [docs/architecture-v2.md](docs/architecture-v2.md)。

## 目录

```text
app/                后端、LangGraph、检索、上下文、查询、导出
frontend/           Vue3 + TypeScript 工作台与 Playwright 测试
tests/              Python 集成与边界测试
docs/               实施计划
ARCHITECTURE.md     企业目标架构与首版边界
INTERVIEW.md        3～5 分钟口述稿与追问
bootstrap.py        生成本地数据库/缓存随机口令到忽略的 .env
compose.yaml        仅合同项目的 PostgreSQL、Redis 容器
cli.py              命令行多轮入口
```

## 依赖与首次初始化

前置：Python 3.11、[uv](https://docs.astral.sh/uv/)、Docker Desktop、Node.js 20+。本机 BGE-M3 默认目录为 `E:/ai_models/modelscope_cache/models/BAAI--bge-m3/snapshots/master/onnx`，可用环境变量 `BGE_DIR` 修改；在线模型配置默认从项目外的 `E:/work_document/model_key.txt` 读取，需包含 `llm_config` 的 `api_key`、`base_url`、`model`。**不要把该文件或 `.env` 提交到 Git。**

在 PowerShell 中执行：

```powershell
cd E:\work_document\contract_agent
uv sync --python 3.11
python bootstrap.py
docker compose up -d --wait
uv run python -m app.seed
uv run python -m app.retrieval
```

`seed` 幂等写入 1000 份模拟合同、300 条字段元数据、100 条业务规则。可执行字段只有 `year`、`terms`、`department`、`amount_cents`、`code`、`name`；其余 294 条字段只作为检索压力样本，不能查询。`retrieval` 用本地 BGE-M3 生成 1024 维向量并落库。

## 启动

### 离线规则模式（无模型调用）

```powershell
uv run uvicorn app.api:app --host 127.0.0.1 --port 8000
```

另开终端启动前端：

```powershell
cd E:\work_document\contract_agent\frontend
npm install
npm run dev -- --strictPort
```

打开 <http://127.0.0.1:5173>。命令行可直接运行 `uv run python cli.py`。

### 在线模型模式

```powershell
$env:LLM_MODE = "online"
uv run uvicorn app.api:app --host 127.0.0.1 --port 8000
```

在线模式每次条件解析调用模型；超过窗口的历史按批增量摘要；明确指代且无新条件的导出快速路径不调用模型。规则解析用于校对明确的金额、年份、账期和部门，避免模型算术漂移。

停止前端/后端用 `Ctrl+C`；停止数据服务用 `docker compose down`（保留 `runtime/pg` 数据）。端口约定：PostgreSQL `127.0.0.1:5433`、Redis `127.0.0.1:6380`、API `8000`、Vue `5173`。

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/sessions` | 创建会话，返回 `sid` |
| POST | `/api/chat` | JSON `{sid,text}`，返回回复、状态、筛选、统计、下载地址、执行 trace |
| GET | `/api/results/{result_id}?sid=&page=1` | 快照分页明细，每页 20 条 |
| GET | `/api/exports/{token}?sid=` | 下载该会话有效快照生成的 CSV/XLSX |

## 面试演示脚本

打开工作台，每次点击示例或输入一句话：

1. `查询2025年的合同` → 筛选状态记录签订年份 2025。
2. `只看30天账期` → 年份保留，新增付款条件 NET30。
3. `金额超过10万元` → 保留前两项，新增 `金额 ≥ 100000.01 元`。
4. `只要销售部` → 四个条件共同生效，查询结果 41 份（固定种子数据）。
5. `付款条件是什么意思？` → 展示右侧筛选未变化；解释不污染结构化状态。
6. 打开“调试信息”，说明每轮模型只收到窗口、摘要、召回项，而不是全部历史。
7. `把这些合同导出为Excel` → 直接按结构化条件对应的查询快照导出；浏览器下载文件；该快速路径 `model_calls = 0`。

百轮与边界演示：

- 长上下文：可用脚本或命令行重复提问，100 轮后实测 `cursor=194`、窗口 `12` 条、本轮完整请求估算 `3767` 字节，四个条件仍完整。相关集成测试 `tests/test_export.py` 会插入一份额外匹配合同，再比较 CSV/Excel 实际编号集合：仍是原查询的 41 份，不包含新合同，也不只导出第一页。
- 条件冲突：先 `金额超过10万元`，再 `金额低于5万` → 进入待确认，不覆盖原条件；`取消修改` 保持旧状态，`确认替换` 才生效。
- 条件缺失：新建会话直接 `把这些合同导出为Excel` → 返回错误，不导出全库。
- 跨会话隔离：新建会话后不会出现旧会话的下载入口；旧文件下载必须携带原 `sid` 且快照未过期。

## 自动化验证

后端（要求 Docker 数据服务、`seed`、`retrieval` 已执行）：

```powershell
uv run pytest -q
```

本次交付实测 `14 passed`，覆盖幂等种子、Redis 旧版本缓存不覆盖数据库、上下文预算与摘要失败保留游标、中文意图/单值数组归一化、金额硬规则校对、条件冲突、取消后保持原条件、改年后导出、清空、百轮后 CSV/Excel 成员一致性。

前端：

```powershell
cd E:\work_document\contract_agent\frontend
npm run build
npm test -- --timeout=11000
```

本次实测构建成功、`3 passed`：两条带路由 Mock 的 UI 测试，一条连接真实 FastAPI 的完整流程测试（需先启动后端；离线模式更快，在线模式会实际调用模型）。`frontend/live.spec.ts` 会实际翻页、触发冲突取消并下载 Excel。

## 上下文调度策略

1. **结构化条件**（`years/terms/department/min_cents/max_cents`）持久化在 `sessions.state`；模型只返回本轮 patch，由 `merge` 合并。PostgreSQL 是权威状态；Redis 键包含会话版本号，旧缓存不会覆盖新状态。
2. **业务元数据**：300 个字段、100 条规则都在 PostgreSQL；`retrieve` 用别名精确匹配、BM25 字符 n-gram 和 pgvector BGE-M3 向量，RRF 融合后最多给 8 个字段、5 条规则。硬约束（整数分、枚举、最大导出、SQL 参数化）由程序校验，不靠召回是否命中。
3. **原始历史**：消息完整落库，供后续摘要；进入模型最多最近 12 条或 4000 字节；更早整轮按批摘要生成不超过 1000 字节的摘要并推进游标；摘要失败保留原游标，且不会退回全量历史。
4. **工具结果**：模型默认不接收合同明细；前端分页直接读快照。导出读取 `result_id` 的合同 ID 集合，并逐行核对文件编号。明确的“把这些合同导出”走快速路径，0 次模型调用。

预算口径：`32768 - 4096 输出预留 - 2048 安全余量 = 26624 输入硬上限`。当前 `tokens` 是完整 JSON 的 UTF-8 字节上界（含模板），不是 DeepSeek 服务商精确 tokenizer 统计；生产接入应替换为匹配分词器并记录服务商 usage。摘要模型请求同样受上限约束。

## 已知边界

- 模拟合同、字段元数据、规则为演示数据；规则语料含相似干扰项，不代表真实企业数据。
- 单用户本地演示；会话 `sid` 充当访问凭据，未实现登录、RBAC、企业行级/字段级权限。
- 实体匹配为确定性演示例句：支持年份、四部门、NET30/NET60/PREPAID、人民币区间；更复杂自然语言依赖在线模型，无法确认会要求澄清或返回错误，不会猜测执行。
- 导出文件在 `runtime/exports/`；快照 30 分钟过期；单次上限 1000 条；未实现异步导出、断点续传、对象存储。
- 在线模型需要本机可访问配置网关；网关失败时返回明确错误，不伪造成功，也不会自动切换成离线结果而不告知。
- 浏览器端测试已实际运行；界面只做本地工作台展示，监听 `127.0.0.1`。
