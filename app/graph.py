import json
import logging
import os
import re
import time
from uuid import uuid4

from langgraph.graph import END, START, StateGraph

from app import context, db, model
from app.export import export
from app.query import aggregate_database, group_aggregate, query
from app.retrieval import retrieve
from app.state import merge, parse, reconcile

logger = logging.getLogger("contractmind.graph")

EXPORT_FAST = re.compile(
    r"(?:请|帮我|请帮我)?\s*(?:"
    r"(?:把|将)?(?:这些|刚才的|刚才那些|当前|上面这批)?(?:合同|结果|数据|合同明细)?导出"
    r"|导出(?:这些|刚才的|刚才那些|当前|上面这批)?(?:合同|结果|数据|合同明细)?"
    r")(?:来|出来)?(?:为|成)?\s*(?:csv|excel|xlsx)?[。！! ]*",
    re.IGNORECASE,
)


def route(x):
    s = x["state"]
    t = x["text"]
    if s.get("pending"):
        if t == "取消修改":
            s["pending"] = None
            x["reply"] = "已保留原筛选条件。"
        elif t == "确认替换":
            s["filters"] = s["pending"]
            s["pending"] = None
            x["next"] = "query"
        else:
            x["reply"] = "条件冲突，请先确认替换或取消修改。"
        return
    if EXPORT_FAST.fullmatch(t):
        x["next"] = "export"
    else:
        x["next"] = "retrieve"


def recall(x):
    s = x["state"]
    text = x["text"]
    history = db.history(x["sid"])
    query_text = text
    if x["online"]:
        try:
            rewritten = model.rewrite(context.rewrite_request(text, s, history))
            x["trace"]["model_calls"] += 1
            query_text = rewritten["canonical_query"]
            x["trace"]["rewritten"] = query_text
            x["trace"]["candidates"] = rewritten["candidates"]
        except ValueError:
            x["trace"]["rewritten"] = text
            x["trace"]["rewrite"] = "fallback"
    hits = retrieve(query_text)
    if (
        x["online"]
        and hits.get("weak")
        and parse(text, s)["action"] not in ("reset", "refuse", "export")
    ):
        try:
            hypothetical = model.hyde(context.hyde_request(query_text))
            x["trace"]["model_calls"] += 1
            x["trace"]["hyde"] = True
            hits = retrieve(hypothetical + " " + query_text)
        except ValueError:
            x["trace"]["hyde_failed"] = True
    x["trace"].update(fields=hits["fields"], rules=hits["rules"])
    ctx = context.prepare(dict(s, history=history), query_text, hits, x["online"])
    s.update(summary=ctx["summary"], cursor=ctx["cursor"])
    x["trace"].update(
        tokens=ctx["tokens"],
        window=len(ctx["window"]),
    )
    x["trace"]["model_calls"] += ctx["model_calls"]
    if x["online"]:
        x["trace"]["model_calls"] += 1
        raw = model.extract(ctx["request"])
        x["delta"] = reconcile(raw, text, s)
    else:
        x["delta"] = parse(text, s)
    x["trace"]["action"] = x["delta"]["action"]
    x["next"] = "merge"


def apply(x):
    s = x["state"]
    d = x["delta"]
    action = d["action"]
    x["answer"] = None

    if action == "refuse":
        x["reply"] = (
            d.get("answer")
            or "当前是只读问数助手，只支持查询、统计和导出，不能修改或作废合同。"
        )
        return
    if action == "clarify":
        x["reply"] = (
            d.get("answer")
            or "请说明想查看哪些合同，或想统计当前筛选结果还是数据库全量。"
        )
        return
    if action == "explain":
        x["reply"] = (
            d.get("answer")
            or "请具体说明要了解的业务概念，例如付款条件、账期或付款状态。"
        )
        return
    if action == "reset":
        s.update(filters={}, pending=None, result_id=None, total=0, amount_cents=0)
        s["last_task"] = {"action": "reset"}
        x["reply"] = "筛选条件已清空。"
        return

    changes = bool(d.get("patch") or d.get("clear"))
    if action == "aggregate" and not changes:
        x["next"] = "aggregate"
        return
    if action == "export" and not changes:
        x["next"] = "export"
        return
    if action == "filter_query" and not changes:
        x["reply"] = "请说明具体要修改的筛选条件，或直接提出查询问题。"
        return

    candidate = merge(s["filters"], d)
    if candidate.get("min_cents", 0) > candidate.get("max_cents", 10**16):
        proposed_delta = dict(d, replace=True)
        proposal = merge(s["filters"], proposed_delta)
        if proposal.get("min_cents", 0) > proposal.get("max_cents", 10**16):
            x["reply"] = "本轮金额下限高于上限，请重新输入金额范围。"
            return
        s["pending"] = proposal
        x["reply"] = "新金额条件与原金额范围冲突，是否用本轮金额范围替换原条件？"
        return

    s["filters"] = candidate
    x["after_query"] = (
        "export"
        if action == "export"
        else ("aggregate" if action == "aggregate" else None)
    )
    x["next"] = "query"


def stats(s):
    return f"共 {s['total']} 份合同，合计 ¥{s['amount_cents'] / 100:,.2f}。"


def change_note(d):
    if not d:
        return "已按确认后的条件更新筛选"
    parts = []
    clear = set(d.get("clear") or [])
    patch = d.get("patch") or {}
    if "years" in clear:
        parts.append("已取消年份限制（查看所有年份）")
    if "department" in clear:
        parts.append("已取消部门限制")
    if "terms" in clear:
        parts.append("已取消付款条件限制")
    if {"min_cents", "max_cents"}.issubset(clear):
        parts.append("已取消金额限制")
    elif "min_cents" in clear:
        parts.append("已取消金额下限")
    elif "max_cents" in clear:
        parts.append("已取消金额上限")
    if "exclude_years" in patch:
        years = "、".join(str(x) for x in patch["exclude_years"])
        parts.append(f"已排除签订年份 {years} 年")
    if "exclude_departments" in patch:
        parts.append(f"已排除部门 {'、'.join(patch['exclude_departments'])}")
    if "years" in patch and "years" not in clear:
        years = "、".join(str(x) for x in patch["years"])
        parts.append(
            ("已追加签订年份 " if d.get("append") else "已限定签订年份 ")
            + years
            + " 年"
        )
    if "department" in patch and "department" not in clear:
        parts.append(f"所属部门设为 {patch['department']}")
    if "terms" in patch and "terms" not in clear:
        parts.append(f"付款条件设为 {patch['terms']}")
    if "min_cents" in patch:
        parts.append(f"金额下限设为 ¥{patch['min_cents'] / 100:,.2f}")
    if "max_cents" in patch:
        parts.append(f"金额上限设为 ¥{patch['max_cents'] / 100:,.2f}")
    return "；".join(parts)


def run_query(x):
    s = x["state"]
    query(x["sid"], s)
    s["last_task"] = {"action": "filter_query", "result_id": s["result_id"]}
    note = change_note(x.get("delta"))
    x["reply"] = f"{note}。{stats(s)}" if note else stats(s)
    after = x.get("after_query")
    if after:
        x["next"] = after


def answer_aggregate(x):
    s = x["state"]
    d = x["delta"]
    metric = d.get("metric") or "count"
    scope = d.get("scope") or "ambiguous"
    gb = d.get("group_by")
    has_current = bool(s.get("result_id"))
    if gb:
        target_scope = (
            "current_result"
            if (scope in ("current_result", "both") and has_current)
            else "database"
        )
        if scope == "ambiguous":
            target_scope = "current_result" if has_current else "database"
        groups = group_aggregate(x["sid"], s, gb, target_scope)
        label_map = {"department": "部门", "year": "年份", "terms": "账期"}
        scope_label = "当前筛选结果" if target_scope == "current_result" else "数据库全量"
        if not groups:
            reply = f"{scope_label}暂无匹配合同，无法按{label_map[gb]}分组统计。"
        else:
            lines = [
                f"按{label_map[gb]}分组统计（{scope_label}）："
            ]
            for item in groups:
                key_label = f"{item['key']} 年" if gb == "year" else item["key"]
                lines.append(
                    f"- {key_label}：{item['total']} 份，合计 ¥{item['amount_cents'] / 100:,.2f}"
                )
            reply = "\n".join(lines)
        x["reply"] = reply
        x["answer"] = {
            "kind": "group_aggregate",
            "group_by": gb,
            "scope": target_scope,
            "groups": groups,
        }
        s["last_task"] = {
            "action": "aggregate",
            "metric": metric,
            "scope": target_scope,
            "group_by": gb,
        }
        return
    if scope == "ambiguous":
        scope = (
            ("both" if has_current else "database")
            if metric == "count"
            else ("current_result" if has_current else "database")
        )
    if scope == "both" and not has_current:
        scope = "database"
    if scope == "current_result" and not has_current:
        x["reply"] = "当前还没有可统计的查询结果，请先筛选合同。"
        x["answer"] = {"kind": "clarify"}
        return

    database_stats = aggregate_database() if scope in ("database", "both") else None
    current_count = s["total"]
    current_amount = s["amount_cents"]
    db_count = database_stats["total"] if database_stats else None
    db_amount = database_stats["amount_cents"] if database_stats else None

    if metric == "count":
        if scope == "current_result":
            reply = f"当前筛选命中 {current_count} 份合同，合计 ¥{current_amount / 100:,.2f}。"
        elif scope == "database":
            reply = f"数据库全量共有 {db_count} 份合同，合计 ¥{db_amount / 100:,.2f}。"
        else:
            reply = f"当前筛选命中 {current_count} 份合同；数据库全量共有 {db_count} 份合同。"
    else:
        if scope == "current_result":
            reply = f"当前筛选命中 {current_count} 份合同，总金额 ¥{current_amount / 100:,.2f}。"
        elif scope == "database":
            reply = (
                f"数据库全量共有 {db_count} 份合同，总金额 ¥{db_amount / 100:,.2f}。"
            )
        else:
            reply = (
                f"当前筛选命中 {current_count} 份，总金额 ¥{current_amount / 100:,.2f}；"
                f"数据库全量共有 {db_count} 份，总金额 ¥{db_amount / 100:,.2f}。"
            )
    answer = {"kind": "aggregate", "metric": metric, "scope": scope}
    if scope in ("current_result", "both"):
        answer["current_result"] = current_count
        answer["current_amount_cents"] = current_amount
    if scope in ("database", "both"):
        answer["database"] = db_count
        answer["database_amount_cents"] = db_amount
    x["reply"] = reply
    x["answer"] = answer
    s["last_task"] = {"action": "aggregate", "metric": metric, "scope": scope}


def download(x):
    fmt = "csv" if "csv" in x["text"].lower() else "xlsx"
    x["download"] = export(x["sid"], x["state"], fmt)
    x["answer"] = {
        "kind": "export",
        "result_id": x["state"]["result_id"],
        "total": x["state"]["total"],
    }
    x["reply"] = f"已导出 {x['state']['total']} 份合同（{fmt.upper()}）。"
    x["state"]["last_task"] = {"action": "export", "result_id": x["state"]["result_id"]}


def node(name, fn):
    def step(x):
        x["trace"]["nodes"].append(name)
        x["next"] = END
        fn(x)
        return x

    return step


g = StateGraph(dict)
for name, fn in [
    ("route", route),
    ("retrieve", recall),
    ("merge", apply),
    ("query", run_query),
    ("aggregate", answer_aggregate),
    ("export", download),
]:
    g.add_node(name, node(name, fn))
    g.add_conditional_edges(name, lambda x: x["next"])
g.add_edge(START, "route")
graph = g.compile()


def turn(sid, text, online=None):
    if online is None:
        online = os.getenv("LLM_MODE", "offline") == "online"
    request_id = uuid4().hex[:12]
    started = time.perf_counter()
    model.reset_usage()
    s = db.load_state(sid)
    s.setdefault("last_task", None)
    text = text.strip()
    trace = {
        "request_id": request_id,
        "mode": "DeepSeek" if online else "离线规则",
        "tokens": 0,
        "budget": model.BUDGET,
        "usage": model.get_usage(),
        "window": 0,
        "model_calls": 0,
        "elapsed_ms": 0,
        "fields": [],
        "rules": [],
        "nodes": [],
        "rewritten": "",
        "candidates": [],
        "hyde": False,
        "action": "",
    }
    answer = None
    timestamp = ""
    try:
        if not text or len(text.encode()) > 6000:
            raise ValueError("请提供有效问题，最多 6000 字节")
        x = graph.invoke(dict(sid=sid, state=s, text=text, online=online, trace=trace))
        reply = x["reply"]
        timestamp = db.save(sid, s, text, reply)
        status = "pending" if s.get("pending") else "ok"
        url = x.get("download")
        answer = x.get("answer")
    except ValueError as exc:
        s = db.load_state(sid)
        s.setdefault("last_task", None)
        status = "error"
        reply = str(exc)
        url = None
    elapsed_ms = int((time.perf_counter() - started) * 1000)
    usage = model.get_usage()
    trace.update(
        summary=s["summary"],
        cursor=s["cursor"],
        usage=usage,
        elapsed_ms=elapsed_ms,
    )
    logger.info(
        json.dumps(
            {
                "event": "chat_turn",
                "request_id": request_id,
                "sid": sid[:8],
                "status": status,
                "action": trace.get("action"),
                "model_calls": trace.get("model_calls"),
                "tokens": trace.get("tokens"),
                "usage": usage,
                "elapsed_ms": elapsed_ms,
                "nodes": trace.get("nodes"),
            },
            ensure_ascii=False,
        )
    )
    return {
        "status": status,
        "reply": reply,
        "timestamp": timestamp,
        "download": url,
        "answer": answer,
        "trace": trace,
        **{
            k: s.get(k, default)
            for k, default in [
                ("filters", {}),
                ("result_id", None),
                ("total", 0),
                ("amount_cents", 0),
            ]
        },
    }
