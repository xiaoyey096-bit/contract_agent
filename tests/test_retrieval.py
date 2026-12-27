def test_alias():
    from app.retrieval import retrieve

    r = retrieve("付款条件是30天账期")
    assert r["fields"][0] == "terms" and len(r["fields"]) <= 8
    assert len(r["rules"]) <= 5 and any("NET30" in x for x in r["rules"])
