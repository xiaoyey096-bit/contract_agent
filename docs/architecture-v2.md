# ContractMind V2 总架构图

> 琥珀色实线框表示 V2 已新增/重构并落地的链路；灰色实线框是首版已有组件或基础设施；绿色表示数据存储。此图与当前 V2 代码实现一致；其余企业级演进能力（如精排、Celery、MinIO、SSO、RBAC、Langfuse）见 ARCHITECTURE.md。

```mermaid
flowchart TB
    U["业务人员"] --> UI["Vue3 工作台 / CLI"]
    UI --> API["FastAPI 接口"]

    subgraph CONTEXT["① 状态与上下文"]
        STATE["结构化会话状态<br/>filters · exclude · last_task · pending"]
        SNAP["最近查询快照<br/>result_id · total · amount"]
        MEM["记忆管理<br/>最近 12 条 + 增量摘要"]
        CTX["上下文装载<br/>当前状态 / 任务指针 / 最近消息"]
    end

    STATE --> CTX
    SNAP --> CTX
    MEM --> CTX

    subgraph UNDERSTAND["② 查询理解 Query Understanding"]
        NORM["输入标准化<br/>纠错 · 补全省略 · 指代补全"]
        HYQE["HyQE 查询改写与扩展<br/>生成 1~3 条标准候选查询"]
        CONF{"业务字段/规则<br/>召回置信度低？"}
        HYDE["HyDE 假设业务描述<br/>只用于帮助召回"]
        RET["混合检索<br/>别名 + BM25 + pgvector"]
    end

    subgraph ROUTING["③ 意图与规则"]
        INTENT["意图与范围判定<br/>Action / Metric / Scope / Patch"]
        GATE{"规则闸门<br/>冲突 / 歧义 / 权限"}
        PEND["挂起 pending<br/>金额冲突等待确认"]
        REF["拒绝<br/>说明只读边界"]
    end

    subgraph EXECUTION["④ 执行与回答"]
        EXE["执行路由"]
        DSL["Query DSL<br/>→ 参数化 SQL"]
        AGG["全库统计<br/>count / sum_amount"]
        EXP["快照导出<br/>CSV / XLSX"]
        RULEQ["业务规则召回"]
        ANS["回答组装<br/>带范围标签的统计 / 说明"]
        VALID["事实校验<br/>数字 · 数量 · 范围一致"]
        SAVE["写回状态<br/>filters · snapshot · last_task · pending"]
    end

    subgraph STORAGE["⑤ 数据与模型"]
        PG[("PostgreSQL<br/>合同业务数据")]
        KB[("业务语义库<br/>字段 / 规则 / 向量")]
        REDIS[("Redis<br/>版本化缓存")]
        FILE["runtime/exports"]
        BGE["本地 BGE-M3"]
        MODEL["大模型服务<br/>DeepSeek 兼容接口"]
    end

    CTX --> NORM
    NORM --> HYQE
    HYQE --> CONF
    CONF -->|"否"| INTENT
    CONF -->|"是"| HYDE --> RET --> INTENT
    RET --> KB
    RET --> BGE

    INTENT --> GATE
    GATE -->|"歧义：两个口径都说明"| ANS
    GATE -->|"金额冲突待确认"| PEND --> API
    GATE -->|"写操作或越权"| REF --> API
    GATE -->|"校验通过"| EXE

    EXE -->|"筛选查询"| DSL --> PG
    DSL --> SNAP
    EXE -->|"全库统计，不覆盖快照"| AGG --> PG
    AGG --> ANS
    EXE -->|"当前结果统计"| SNAP --> ANS
    EXE -->|"明确导出"| EXP --> FILE
    EXP --> SNAP
    EXE -->|"业务解释，不改筛选"| RULEQ --> KB
    RULEQ --> ANS

    ANS --> VALID --> SAVE
    SAVE --> STATE
    STATE --- REDIS
    VALID --> API
    API --> UI

    NORM -.->|"调用"| MODEL
    HYQE -.->|"调用"| MODEL
    INTENT -.->|"调用"| MODEL
    HYDE -.->|"调用"| MODEL
    ANS -.->|"可选润色，不改数字"| MODEL

    classDef existing fill:#f1f5f9,stroke:#64748b,color:#0f172a;
    classDef v2impl fill:#fffbeb,stroke:#d97706,stroke-width:1.5px,color:#78350f;
    classDef store fill:#ecfdf5,stroke:#059669,color:#064e3b;

    class U,UI,API,CTX,STATE,SNAP,MEM,RET,EXE,DSL,EXP,SAVE,MODEL,BGE existing;
    class NORM,HYQE,HYDE,CONF,INTENT,GATE,PEND,REF,AGG,RULEQ,ANS,VALID v2impl;
    class PG,KB,REDIS,FILE store;
```

主链路一句话：**用户输入 → 状态装载 → HyQE 改写（必要时 HyDE 辅助召回）→ 意图与范围判定 → 规则闸门 → 受控 SQL / 快照统计 / 导出 → 事实校验与回答 → 状态写回。**

重点约束：

- 模型不计算最终数字，不直接执行 SQL；
- 数据库全库统计不覆盖当前筛选和结果快照；
- 条件冲突先确认，写操作直接拒绝；
- “把这些合同导出来”直接读取 `result_id` 快照，不依赖模型回忆历史；
- HyDE 只在字段或规则召回置信度低时触发，只影响知识召回，不影响事实真值。
