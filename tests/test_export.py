import csv

from openpyxl import load_workbook
from sqlalchemy import text


def test_long_session(chat):
    from app.db import engine
    from app.export import file_path

    for t in ["查询2025年合同", "只看30天账期", "金额超过10万元", "只要销售部"]:
        r = chat(t)
    with engine.connect() as c:
        ids = set(
            c.scalars(
                text(
                    "select code from contracts where year=2025 and terms='NET30' and amount_cents>10000000 and department='销售部'"
                )
            )
        )
    assert len(ids) == r["total"] > 20
    for _ in range(100):
        trace = chat("付款条件是什么意思？")["trace"]
        assert trace["tokens"] <= 26624 and trace["window"] <= 12
    assert trace["cursor"] > 180
    with engine.begin() as c:
        c.execute(
            text(
                "insert into contracts values (99999,'NEW','模拟',2025,'NET30','销售部',20000000)"
            )
        )
    try:
        for fmt in ["CSV", "Excel"]:
            r = chat("把这些合同导出为" + fmt)
            assert r["trace"]["model_calls"] == 0
            path = file_path(chat.sid, r["download"].split("?")[0].split("/")[-1])
            if fmt == "CSV":
                with path.open(encoding="utf-8-sig") as fp:
                    rows = list(csv.reader(fp))
            else:
                rows = list(load_workbook(path).active.values)
            assert {row[0] for row in rows[1:]} == ids and len(rows) == len(ids) + 1
    finally:
        with engine.begin() as c:
            c.execute(text("delete from contracts where id=99999 and code='NEW'"))
