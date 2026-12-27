import os
import re

from langgraph.graph import END, START, StateGraph

from app import context, db, model
from app.export import export
from app.query import query
from app.retrieval import retrieve
from app.state import merge, parse, reconcile

FAST = re.compile(
    r"(?:请|帮我|请帮我)?(?:把|将)?(?:这些|刚才的|当前|上面这批)?(?:合同|结果|数据|合同明细)?导出(?:来)?(?:为|成)?(?:csv|excel|xlsx)?[。！! ]*",
    re.IGNORECASE,
)


def route(x):
    s = x["state"]
    t = x["text"]
    if s["pending"]:
        if t == "取消修改":
            s["pending"] = None
            x["reply"] = "已保留原筛选条件。"
        elif t == "确认替换":
            s["filters"] = s["pending"]
            s["pending"] = None
            x["next"] = "query"
        else:
            x["reply"] = "条件冲突，请先确认替换或取消修改。"
    elif FAST.fullmatch(t):
        x["next"] = "export"
    else:
        x["next"] = "retrieve"


def recall(x):
    hits = retrieve(x["text"])
    x["trace"].update(fields=hits["fields"], rules=hits["rules"])
    s = x["state"]
    ctx = context.prepare(
        dict(s, history=db.history(x["sid"])), x["text"], hits, x["online"]
    )
    s.update(summary=ctx["summary"], cursor=ctx["cursor"])
    x["trace"].update(
        tokens=ctx["tokens"], window=len(ctx["window"]), model_calls=ctx["model_calls"]
    )
    if x["online"]:
        x["trace"]["model_calls"] += 1
        x["delta"] = reconcile(model.extract(ctx["request"]), x["text"])
    else:
        x["delta"] = parse(x["text"])
    x["next"] = "merge"


def apply(x):
    s = x["state"]
    d = x["delta"]
    intent = d["intent"]
    f = s["filters"]
    if intent == "unknown":
        raise ValueError("无法确定条件，请指定签订年份、账期、金额或部门。")
    if intent == "explain":
        x["reply"] = d["answer"] or "请具体说明要了解的付款条件。"
        return
    if intent == "reset":
        s.update(filters={}, result_id=None, total=0, amount_cents=0)
        x["reply"] = "筛选条件已清空。"
        return
    if not d["patch"] and not d["remove"]:
        if intent == "count" and s["result_id"]:
            x["reply"] = stats(s)
            return
        raise ValueError("请明确筛选条件或要导出的结果。")
    candidate = merge(f, d)
    if candidate.get("min_cents", 0) > candidate.get("max_cents", 10**16):
        revised = merge(f, dict(d, replace=True))
        if revised.get("min_cents", 0) > revised.get("max_cents", 10**16):
            raise ValueError("本轮金额上下限矛盾，请重新输入")
        s["pending"] = revised
        x["reply"] = "新金额条件与原条件冲突，是否用本轮金额范围替换原范围？"
        return
    s["filters"] = candidate
    if not candidate:
        s.update(result_id=None, total=0, amount_cents=0)
        x["reply"] = "筛选条件已清空。"
        return
    x["next"] = "query"


def stats(s):
    return f"共 {s['total']} 份合同，合计 ¥{s['amount_cents'] / 100:,.2f}。"


def run_query(x):
    s = x["state"]
    query(x["sid"], s)
    x["reply"] = stats(s)
    if "导出" in x["text"] and s["total"]:
        x["next"] = "export"


def download(x):
    fmt = "csv" if "csv" in x["text"].lower() else "xlsx"
    x["download"] = export(x["sid"], x["state"], fmt)
    x["reply"] = f"已导出 {x['state']['total']} 份合同（{fmt.upper()}）。"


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
    ("export", download),
]:
    g.add_node(name, node(name, fn))
    g.add_conditional_edges(name, lambda x: x["next"])
g.add_edge(START, "route")
graph = g.compile()


def turn(sid, text, online=None):
    if online is None:
        online = os.getenv("LLM_MODE", "offline") == "online"
    s = db.load_state(sid)
    text = text.strip()
    trace = dict(
        mode="DeepSeek" if online else "离线规则",
        tokens=0,
        window=0,
        model_calls=0,
        fields=[],
        rules=[],
        nodes=[],
    )
    try:
        if not text or len(text.encode()) > 6000:
            raise ValueError("请提供有效问题，最多 6000 字节")
        x = graph.invoke(dict(sid=sid, state=s, text=text, online=online, trace=trace))
        reply = x["reply"]
        db.save(sid, s, text, reply)
        status = "pending" if s["pending"] else "ok"
        url = x.get("download")
    except ValueError as exc:
        s = db.load_state(sid)
        status = "error"
        reply = str(exc)
        url = None
    trace.update(summary=s["summary"], cursor=s["cursor"])
    return dict(
        status=status,
        reply=reply,
        download=url,
        trace=trace,
        **{k: s[k] for k in ["filters", "result_id", "total", "amount_cents"]},
    )
