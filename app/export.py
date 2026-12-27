import csv
from decimal import Decimal
from uuid import uuid4

from openpyxl import Workbook, load_workbook
from sqlalchemy import text

from app.db import ROOT, engine
from app.query import rows

DIR = ROOT / "runtime" / "exports"


def file_path(sid, token):
    with engine.connect() as c:
        ext = c.scalar(
            text(
                "select ext from downloads d join snapshots s on s.id=d.snapshot and s.sid=d.sid where d.id=:t and d.sid=:s and expires>now()"
            ),
            dict(s=sid, t=token),
        )
    if ext not in ("csv", "xlsx"):
        raise ValueError("文件不存在或已过期")
    return DIR / f"{token}.{ext}"


def safe(value):
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def export(sid, state, fmt):
    rid = state["result_id"]
    if state["pending"] or not state["filters"] or not rid or not state["total"]:
        raise ValueError("请先筛选出非空合同结果")
    records = rows(sid, rid)["rows"]
    if len(records) != state["total"] or len(records) > 1000:
        raise ValueError("快照数量异常")
    DIR.mkdir(exist_ok=True)
    token = uuid4().hex
    path = DIR / f"{token}.{fmt}"
    data = [["合同编号", "合同名称", "签订年份", "付款条件", "部门", "金额（元）"]]
    for r in records:
        data.append(
            [safe(r[k]) for k in ("code", "name", "year", "terms", "department")]
            + [Decimal(r["amount_cents"]) / 100]
        )
    if fmt == "csv":
        with path.open("w", encoding="utf-8-sig", newline="") as fp:
            csv.writer(fp).writerows(data)
        with path.open(encoding="utf-8-sig") as fp:
            check = list(csv.reader(fp))
    else:
        book = Workbook()
        sheet = book.active
        sheet.title = "合同明细"
        sheet.freeze_panes = "A2"
        for row in data:
            sheet.append(row)
        for col in "ABCDEF":
            sheet.column_dimensions[col].width = 24
        book.save(path)
        check = list(load_workbook(path).active.values)
    if [r[0] for r in check] != [r[0] for r in data]:
        raise ValueError("导出文件校验失败")
    with engine.begin() as c:
        c.execute(
            text("insert into downloads values(:t,:s,:r,:e)"),
            dict(t=token, s=sid, r=rid, e=fmt),
        )
    return f"/api/exports/{token}?sid={sid}"
