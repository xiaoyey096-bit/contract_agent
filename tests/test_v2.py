from app.state import merge, parse, reconcile


def _state(filters=None, last_task=None):
    return {
        "filters": filters or {},
        "last_task": last_task,
        "result_id": "r1" if filters else None,
    }


def test_parse_scope_and_followups():
    s = _state(
        {"years": [2025]}, {"action": "aggregate", "metric": "count", "scope": "both"}
    )
    both = parse("总共有几分合同", s)
    assert (both["action"], both["metric"], both["scope"]) == (
        "aggregate",
        "count",
        "both",
    )
    db = parse("我说数据库", s)
    assert (db["action"], db["metric"], db["scope"]) == (
        "aggregate",
        "count",
        "database",
    )
    assert parse("数据库里一共有多少份合同？", s)["scope"] == "database"
    amount = parse("这些合同总金额是多少？", s)
    assert (amount["action"], amount["metric"], amount["scope"]) == (
        "aggregate",
        "sum_amount",
        "current_result",
    )


def test_parse_patch_semantics():
    f = {
        "years": [2025],
        "terms": "NET30",
        "min_cents": 10000001,
        "department": "销售部",
    }
    s = _state(f)
    clear_year = parse("不止2025年，其他条件保留", s)
    assert clear_year["action"] == "filter_query"
    assert clear_year["clear"] == ["years"] and clear_year["patch"] == {}
    merged = merge(f, clear_year)
    assert merged == {"terms": "NET30", "min_cents": 10000001, "department": "销售部"}

    excluded = parse("除了2025年，其它年份都要", s)
    assert excluded["patch"] == {"exclude_years": [2025]}
    assert merge({"years": [2025]}, excluded) == {"exclude_years": [2025]}
    assert parse("排除销售部", s)["patch"] == {"exclude_departments": ["销售部"]}
    assert parse("帮我把这些合同全部作废", s)["action"] == "refuse"


def test_reconcile_ignores_unconfirmed_model_clear():
    delta = {
        "action": "filter_query",
        "metric": None,
        "scope": None,
        "patch": {},
        "clear": ["years"],
        "replace": False,
        "append": False,
        "answer": "",
    }
    fixed = reconcile(delta, "除了2025年，其它年份都要", {"filters": {"years": [2025]}})
    assert fixed["clear"] == []
    assert fixed["patch"] == {"exclude_years": [2025]}


def test_reconcile_strips_hallucinated_amount_patch():
    delta = {
        "action": "filter_query",
        "metric": None,
        "scope": None,
        "patch": {"department": "销售部", "min_cents": 10000002},
        "clear": [],
        "replace": False,
        "append": False,
        "answer": "",
    }
    fixed = reconcile(
        delta,
        "只要销售部",
        {"filters": {"years": [2025], "terms": "NET30", "min_cents": 10000001}},
    )
    assert fixed["patch"] == {"department": "销售部"}


def test_aggregate_does_not_change_snapshot(chat):
    r = chat("查询2025年的合同")
    first_result = r["result_id"]
    r = chat("总共有几分合同")
    assert r["status"] == "ok" and r["total"] == 229 and r["result_id"] == first_result
    assert (
        r["filters"] == {"years": [2025]}
        and "229" in r["reply"]
        and "1000" in r["reply"]
    )
    assert r["answer"]["scope"] == "both"

    r = chat("我说数据库")
    assert r["status"] == "ok" and r["total"] == 229 and r["result_id"] == first_result
    assert (
        r["filters"] == {"years": [2025]}
        and "数据库" in r["reply"]
        and "1000" in r["reply"]
    )
    assert r["answer"]["scope"] == "database"

    r = chat("这些合同总金额是多少？")
    assert (
        r["status"] == "ok" and r["result_id"] == first_result and "229" in r["reply"]
    )
    assert r["answer"]["metric"] == "sum_amount"


def test_clear_exclude_and_readonly_flow(chat):
    chat("查询2025年的合同")
    r = chat("不止2025年，其他条件保留")
    assert r["status"] == "ok" and r["filters"] == {} and r["total"] == 1000
    chat("查询2025年的合同")
    r = chat("除了2025年，其它年份都要")
    assert r["status"] == "ok" and r["total"] == 771
    assert r["filters"] == {"exclude_years": [2025]}
    r = chat("帮我把这些合同全部作废")
    assert r["status"] == "ok" and r["filters"] == {"exclude_years": [2025]}
    assert any(word in r["reply"] for word in ("只读", "不能", "不支持"))


def test_conflict_blocks_model_clear(chat):
    chat("查询2025年的合同")
    before = chat("金额超过10万元")
    assert before["filters"].get("min_cents") == 10000001
    conflict = chat("金额低于5万元")
    assert conflict["status"] == "pending"
    assert conflict["filters"].get("min_cents") == 10000001
    assert "max_cents" not in conflict["filters"]
    cancel = chat("取消修改")
    assert cancel["status"] == "ok" and cancel["filters"] == before["filters"]
    chat("金额低于5万元")
    replaced = chat("确认替换")
    assert replaced["status"] == "ok" and replaced["total"] == 18
    assert replaced["filters"] == {"years": [2025], "max_cents": 4999999}


def test_reinclude_after_exclude():
    s = _state({"exclude_years": [2025], "exclude_departments": ["销售部"]})
    y = merge(s["filters"], parse("查询2025年的合同", s))
    assert y.get("years") == [2025]
    assert "exclude_years" not in y
    d = merge(y, parse("只要销售部", _state(y)))
    assert d.get("department") == "销售部"
    assert "exclude_departments" not in d


def test_export_question_is_explain_not_export():
    for q in ("导出上限是多少？", "怎么导出Excel？", "支持哪些导出格式？"):
        p = parse(q, _state({"years": [2025]}))
        assert p["action"] == "explain", q


def test_full_snapshot_export_after_clear_year(chat):
    chat("查询2025年的合同")
    cleared = chat("不止2025年")
    assert cleared["filters"] == {} and cleared["total"] == 1000
    exp = chat("把这些合同导出为CSV")
    assert exp["status"] == "ok" and exp["download"]
    assert exp["trace"]["model_calls"] == 0


def test_group_aggregate_keeps_snapshot(chat):
    first = chat("查询2025年的合同")
    rid = first["result_id"]
    r = chat("按部门统计这些合同")
    assert r["status"] == "ok" and r["result_id"] == rid
    assert r["filters"] == {"years": [2025]}
    assert r["answer"]["kind"] == "group_aggregate"
    assert r["answer"]["group_by"] == "department"
    assert sum(g["total"] for g in r["answer"]["groups"]) == 229
    for dept in ("销售部", "采购部", "技术部", "财务部"):
        assert dept in r["reply"]


def test_sessions_and_health_api():
    from fastapi.testclient import TestClient

    from app.api import app

    client = TestClient(app)
    health = client.get("/api/health")
    assert health.status_code == 200
    body = health.json()
    assert body["postgres"] is True and body["redis"] is True
    assert body["indexed_metadata"] > 0

    sid = client.post("/api/sessions").json()["sid"]
    res = client.post("/api/chat", json={"sid": sid, "text": "查询2025年的合同"})
    assert res.status_code == 200
    chat_data = res.json()
    assert chat_data["timestamp"]
    assert chat_data["trace"]["budget"] == 26624

    listing = client.get("/api/sessions").json()["sessions"]
    match = [item for item in listing if item["sid"] == sid]
    assert match and match[0]["turn_count"] == 1

    detail = client.get(f"/api/sessions/{sid}").json()
    assert len(detail["messages"]) == 1
    assert detail["messages"][0]["created_at"]
    assert detail["messages"][0]["question"] == "查询2025年的合同"
    assert detail["state"]["filters"] == {"years": [2025]}
