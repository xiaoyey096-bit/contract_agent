# ContractMind V1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在百轮问答后，业务员仍能用“把这些合同导出来”下载之前筛选的同一批模拟合同。

**Architecture:** 单个 LangGraph 主图控制分支。PostgreSQL 持有业务事实，Redis 只缓存版本化状态。模型只提供增量操作，程序执行查询和导出。

**Tech Stack:** Python 3.11、uv、FastAPI、Pydantic、LangGraph、SQLAlchemy Core、PostgreSQL 16 + pgvector、Redis、本地 BGE-M3、DeepSeek 兼容接口、Vue 3 + TypeScript、openpyxl、pytest。

**Spec:** `../../../ARCHITECTURE.md`；用户确认的首版配置优先于目标架构中的可选项。

## Global Constraints

- 项目根目录 E:/work_document/contract_agent。仅引用外部模型和凭据，不复制、不打印、不提交；仅向已确认网关发送必要模拟上下文。运行文件写入忽略目录 runtime/。
- 本地绑定 127.0.0.1，端口 PostgreSQL 5433、Redis 6380、API 8000、Vue 5173；PowerShell 操作独立 Compose 项目，不触碰已有容器。没有可用 Docker 时报告阻塞，不用 SQLite 冒充集成测试。
- 32,768 总预算，输出 4,096，安全余量 2,048，输入最多 26,624；窗口 12 条或 4,000 Token，摘要最多 1,000 Token。估算与服务商实测分列。
- 首版不接精排、Celery、MinIO、SSO、监控集群。仅模拟单用户本地演示，不声称生产隔离。每个任务先运行失败用例，再实现、复测。首次绑定前复查远端；仅在明确授权的这个项目初始化 main，远端非空则核对历史。各可运行版本检查状态、显式暂存、审查秘密与大文件、中文提交并推送；拒绝、冲突、疑似密钥立即停止。

## Review Focus

- Redis 旧版本不能覆盖数据库新状态（任务 1）。
- 摘要超时不能推进游标或使请求重新携带全部历史（任务 2）。
- “改为 2024 年再导出”不能命中旧快照（任务 3）。
- 插入新合同后，导出原集合而不是最新集合或第一页（任务 4）。
- 切换会话后，旧响应与下载链接不能显示在新会话（任务 5）。

---

### 任务 1：本机环境和可复现数据

**Files:** `compose.yaml`, `.gitignore`, `pyproject.toml`, `uv.lock`, `app/db.py`, `app/seed.py`, `tests/test_db.py`。

**Interfaces:** `seed() -> None`，`load_state(sid: str) -> dict`；测试夹具 `db` 使用独立测试 schema，提供 `db.seed()`、`db.count(table)`、`db.cache(sid, version)`、`db.save(sid, version)`、`db.load(sid)`。

- [ ] 添加以下验收测试，执行 `uv run pytest tests/test_db.py -q`，初次应因夹具缺失失败。

```python
def test_seed_and_cache(db):
    db.seed(); db.seed()
    assert [db.count(t) for t in ('contracts','fields','rules')] == [1000,300,100]
    db.save('a', 2); db.cache('a', 1)
    assert db.load('a')['version'] == 2
```

- [ ] 检查 Docker 引擎、端口、远端、现有目录；仅启动独立 PostgreSQL 和 Redis。生成本地随机凭据并忽略 runtime、导出、日志、虚拟环境和依赖目录。以 `Random(42)` 生成 1,000 份模拟合同，预留至少 25 份命中主线的合同；初始化 300 个字段、100 条规则，检索样本不可执行。持久化消息、状态、摘要游标与结果快照，缓存按数据库版本读取。
- [ ] `docker compose ps` 确认两项健康；`uv run python -m app.seed` 后复跑上述测试，期望通过。版本提交说明：`建立独立合同演示环境与可复现数据`。

### 任务 2：检索、模型与有界记忆

**Files:** `app/retrieval.py`, `app/context.py`, `app/model.py`, `tests/test_context.py`。

**Interfaces:** `retrieve(text: str) -> dict` 返回字段及规则；`build(text: str, history: list[str], cursor: int, summarize) -> dict` 返回预算、窗口、游标及请求；`Model.patch(request: dict) -> dict`，`Model.summarize(messages: list[str]) -> str`。

- [ ] `uv run pytest tests/test_context.py -q` 先观察新模块缺失，再实现以下契约。

```python
from app.context import build
from app.retrieval import retrieve

def test_budget_and_failure():
    def fail(messages):
        raise TimeoutError
    result = build('只看30天账期', ['首轮原文'] + ['解释付款条件'] * 199, 0, fail)
    assert result['cursor'] == 0 and result['input_budget_used'] <= 26624
    assert len(result['window']) <= 12 and '首轮原文' not in str(result['request'])
    hits = retrieve('账期30天')
    assert 'payment_terms' in hits['fields'] and len(hits['fields']) <= 8
    assert len(hits['rules']) <= 5
```

- [ ] 本地加载 BGE-M3 1024 维，按内容版本批量建索引；别名、关键词与 pgvector 召回后 RRF 融合。组装完整请求，无法精确计数时用保守字节预算并标注；不可裁剪输入超限时拒绝。摘要只在持久化成功后推进游标。离线规则与真实模型分开标记，配置从项目外读取，不记录请求头。
- [ ] 重跑用例；以单条模拟输入分别验证网关结构化响应和摘要，记录是否成功。提交说明：`按需召回合同知识并限制模型上下文`。

### 任务 3：状态图、增量条件与查询

**Files:** `app/state.py`, `app/query.py`, `app/graph.py`, `cli.py`, `tests/test_graph.py`。

**Interfaces:** `turn(sid: str, text: str) -> dict` 返回 `filters, status, result_id, total, trace`；测试夹具 `chat` 绑定独立会话和确定性解析器。`trace.export_year` 由导出路由选中的有效查询计划产生。

- [ ] 写入测试，`uv run pytest tests/test_graph.py -q` 应先因图入口缺失失败。

```python
def test_patch_and_route(chat):
    chat('查询2025年的合同'); chat('只看30天账期')
    before = chat('金额超过10万')
    assert chat('金额还要低于5万')['status'] == 'pending'
    assert chat('导出这些合同')['status'] == 'pending'
    assert chat('取消修改')['filters'] == before['filters']
    assert chat('改为2024年再导出')['trace']['export_year'] == 2024
```

- [ ] 通过 StateGraph 注册加载、意图、检索、解析、合并、澄清、查询、导出路由和记忆节点。只接收白名单补丁，金额整数分，明确替换与区间交集分开。知识问答和统计不覆盖明细引用。以 SQLAlchemy 参数化表达式执行，校验成功后事务提交状态及完整快照。命令行支持连续问答与查看执行统计。
- [ ] 复跑并检查空会话、未知条件、区间冲突和重置。提交说明：`实现多轮合同筛选与受控查询状态图`。

### 任务 4：导出与百轮端到端验证

**Files:** `app/export.py`, `app/api.py`, `tests/test_export.py`, `tests/conftest.py`。

**Interfaces:** `export(sid: str, result_id: str, fmt: str) -> Path`；`POST /api/sessions`、`POST /api/chat`、`GET /api/results/{id}`、`GET /api/exports/{id}`。`db.baseline_ids()` 通过独立 SQL 查询四个条件；`read_ids` 从实际文件读取编号。

- [ ] 在 `tests/test_export.py` 写入并执行 `uv run pytest tests/test_export.py -q`，预期缺少导出能力。

```python
def test_long_session(chat, db, read_ids):
    for text in ['查询2025年合同','只看30天账期','金额超过10万元','只要销售部']:
        chat(text)
    ids = db.baseline_ids()
    assert len(ids) > 20
    for _ in range(100):
        chat('付款条件是什么意思？')
    db.insert_matching_contract()
    for fmt in ['CSV','Excel']:
        result = chat('把这些合同导出为' + fmt)
        rows = read_ids(result['path'])
        assert set(rows) == set(ids) and len(rows) == len(ids)
        assert result['trace']['model_calls'] == 0
```

- [ ] 实现成员快照导出、归属及版本校验、过期阻断、随机文件编号、公式文本保护和下载。校验实际导出成员及行数。API 不暴露本地路径，测试内部工具返回路径。重复运行上述测试和 `uv run pytest -q`，期望全部通过。提交说明：`验证百轮追问后快照导出与下载一致性`。

### 任务 5：演示工作台、文档和发布核对

**Files:** `frontend/package.json`, `frontend/package-lock.json`, `frontend/index.html`, `frontend/vite.config.ts`, `frontend/src/main.ts`, `frontend/src/App.vue`, `frontend/src/style.css`, `frontend/tests/session.spec.ts`, `README.md`, `INTERVIEW.md`。

**Interfaces:** Vue 通过本地 Vite 代理消费任务 4 接口；页面提供标记 `data-testid=download`，展示状态变化、模型模式、召回量、预算、摘要覆盖范围。

- [ ] 使用 Playwright 创建会话隔离测试，`npx playwright test tests/session.spec.ts` 初次应因页面尚未实现失败。

```ts
import {test, expect} from '@playwright/test'
test('新会话不展示旧下载', async ({page}) => {
  await page.goto('http://127.0.0.1:5173')
  for (const q of ['查询2025年合同','导出这些合同']) {
    await page.getByRole('textbox').fill(q)
    await page.getByRole('textbox').press('Enter')
    await expect(page.getByText(q,{exact:true})).toBeVisible()
  }
  await expect(page.getByTestId('download')).toBeVisible()
  await page.getByRole('button',{name:'新建会话'}).click()
  await expect(page.getByTestId('download')).toHaveCount(0)
})
```

- [ ] 实现对话、条件、表格分页、下载和折叠调试面板。按会话及请求标识丢弃过期响应。启动前后端，浏览器实测查询、追问、冲突、下载、新建会话；复跑浏览器测试和 `npm run build`。用真实命令与实测结果编写 README 和 3～5 分钟口述稿，标明未验证的能力。
- [ ] 复核 `git status`、暂存差异、敏感信息、远端分支，提交说明 `交付合同问数工作台与面试演示脚本`。推送成功后核对本地和远端提交号，失败则保留本地提交并报告，不强推。
