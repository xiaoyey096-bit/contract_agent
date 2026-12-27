def test_patch():
    from app.state import merge, parse

    f = {}
    for t in ["查询2025年的合同", "只看30天账期", "金额超过10万元", "只要销售部"]:
        f = merge(f, parse(t))
    assert f == dict(
        years=[2025], terms="NET30", min_cents=10000001, department="销售部"
    )
    assert merge(f, parse("2024年的也要"))["years"] == [2024, 2025]
    assert "min_cents" not in merge(f, parse("不限制金额了"))
    assert parse("只看45天账期")["action"] == "clarify"


def test_reconcile_overrides_model_arithmetic():
    from app.state import reconcile

    delta = {
        "action": "filter_query",
        "metric": None,
        "scope": None,
        "patch": {"min_cents": 1000001, "terms": "NET30"},
        "clear": [],
        "replace": False,
        "append": False,
        "answer": "",
    }
    fixed = reconcile(delta, "金额超过10万元")
    assert fixed["patch"]["min_cents"] == 10000001
    assert fixed["patch"]["terms"] == "NET30"


def test_conflict_and_change(chat):
    chat("查2025年合同")
    before = chat("金额超过10万")
    assert chat("金额低于5万")["status"] == "pending"
    assert chat("导出这些合同")["status"] == "pending"
    assert chat("取消修改")["filters"] == before["filters"]
    r = chat("改为2024年再导出")
    assert (
        r["filters"]["years"] == [2024]
        and r["download"]
        and r["result_id"] != before["result_id"]
    )
    assert chat("清空条件")["filters"] == {}
    assert not chat("导出这些合同")["download"]
