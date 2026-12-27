import json
from pathlib import Path

import pytest

from app import model
from app.context import prepare

HITS = {"fields": ["years"], "rules": ["默认签订年份"], "definitions": ["签订年份"]}


def state(n=0):
    return dict(
        history=[f"消息{i}" for i in range(n)],
        summary="",
        cursor=0,
        filters={"department": "销售部"},
    )


@pytest.mark.parametrize("n", [100, 200])
def test_offline_incremental(n, monkeypatch):
    monkeypatch.setattr(Path, "read_text", lambda *a, **k: pytest.fail("读取文件"))
    s = state(n)
    r = prepare(s, "统计", HITS, False)
    assert r == prepare(s, "统计", HITS, False)
    assert r["cursor"] == n - 12 and r["window"] == s["history"][-12:]
    assert r["model_calls"] == 0 and 0 < len(r["summary"].encode()) <= 1000
    raw = json.dumps(r["request"], ensure_ascii=False)
    assert "消息0" not in raw and "销售部" in raw
    assert len(raw.encode()) <= r["tokens"] <= 26624
    assert s["cursor"] == 0
    s.update(cursor=r["cursor"], summary=r["summary"])
    assert prepare(s, "统计", HITS, True)["model_calls"] == 0


def test_incremental_batches(monkeypatch):
    s = state(64)
    s.update(cursor=2, summary="前情")
    s["history"][2:] = [str(i) + "中" * 450 for i in range(2, 64)]
    seen = []

    def fake(request):
        assert len(json.dumps(request, ensure_ascii=False).encode()) <= 26624
        data = json.loads(request["messages"][-1]["content"])
        assert data["summary"] == ("续" if seen else "前情")
        assert len(data["history"]) % 2 == 0
        seen.extend(data["history"])
        return {"summary": "续"}

    monkeypatch.setattr(model, "_chat", fake)
    r = prepare(s, "查询", HITS, True)
    assert r["window"] == s["history"][-2:] and r["cursor"] == 62
    assert seen == s["history"][2:62] and r["model_calls"] > 1


def test_failure_keeps_cursor(monkeypatch):
    s = state(30)
    s.update(cursor=4, summary="保留")
    monkeypatch.setattr(model, "_chat", lambda r: {"summary": ""})
    r = prepare(s, "统计", HITS, True)
    assert (r["summary"], r["cursor"], r["model_calls"]) == ("保留", 4, 1)
    assert r["window"] == s["history"][-12:]


def test_budget_includes_template_and_escaping():
    for text in ["a" * 26500, "\x00" * 5000]:
        with pytest.raises(ValueError):
            prepare(state(), text, HITS, False)
    with pytest.raises(ValueError):
        prepare(state(), "查", dict(HITS, definitions=["大" * 10000]), False)


def test_strict_delta(monkeypatch):
    result = dict(
        intent="query",
        patch={"min_cents": 10000001},
        remove=[],
        replace=False,
        append=False,
        answer="",
    )
    monkeypatch.setattr(model, "_chat", lambda r: result)
    assert model.extract({}) == result
    for patch in [
        {"years": ["2025"]},
        {"terms": "bad"},
        {"sql": "private"},
        {"min_cents": True},
    ]:
        result["patch"] = patch
        with pytest.raises(ValueError) as exc:
            model.extract({})
        assert "private" not in str(exc.value)


def test_singleton_enum_list_is_normalized(monkeypatch):
    result = {
        "intent": "query",
        "patch": {"terms": ["net30"], "department": ["销售部"]},
        "remove": [],
        "replace": False,
        "append": False,
        "answer": "",
    }
    monkeypatch.setattr(model, "_chat", lambda r: result)
    assert model.extract({})["patch"] == {"terms": "NET30", "department": "销售部"}


def test_chinese_intent_synonym_is_normalized(monkeypatch):
    result = {
        "intent": "修改",
        "patch": {"department": "销售部"},
        "remove": [],
        "replace": False,
        "append": False,
        "answer": "",
    }
    monkeypatch.setattr(model, "_chat", lambda r: result)
    assert model.extract({})["intent"] == "query"
