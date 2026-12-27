from uuid import uuid4

from sqlalchemy import column, select, table, text

from app.db import engine

contracts = table(
    "contracts",
    *(
        column(x)
        for x in ["id", "code", "name", "year", "terms", "department", "amount_cents"]
    ),
)


def query(sid, state):
    f = state["filters"]
    cols = contracts.c
    stmt = select(cols.id, cols.amount_cents).order_by(cols.id)
    if "years" in f:
        stmt = stmt.where(cols.year.in_(f["years"]))
    if "exclude_years" in f:
        stmt = stmt.where(cols.year.not_in(f["exclude_years"]))
    for k in ("department", "terms"):
        if k in f:
            stmt = stmt.where(cols[k] == f[k])
    if "exclude_departments" in f:
        stmt = stmt.where(cols.department.not_in(f["exclude_departments"]))
    if "min_cents" in f:
        stmt = stmt.where(cols.amount_cents >= f["min_cents"])
    if "max_cents" in f:
        stmt = stmt.where(cols.amount_cents <= f["max_cents"])
    with engine.begin() as c:
        rows = c.execute(stmt.limit(1001)).all()
        if len(rows) > 1000:
            raise ValueError("超过演示上限 1000 条，请缩小范围")
        rid = uuid4().hex
        c.execute(
            text("insert into snapshots(id,sid,ids) values(:r,:s,:ids)"),
            dict(r=rid, s=sid, ids=[r.id for r in rows]),
        )
    state.update(
        result_id=rid, total=len(rows), amount_cents=sum(r.amount_cents for r in rows)
    )


def aggregate_database():
    with engine.connect() as c:
        total, amount = c.execute(
            text("select count(*), coalesce(sum(amount_cents), 0) from contracts")
        ).one()
    return dict(total=int(total), amount_cents=int(amount))


def rows(sid, rid, page=None):
    with engine.connect() as c:
        ids = c.scalar(
            text("select ids from snapshots where sid=:s and id=:r and expires>now()"),
            dict(s=sid, r=rid),
        )
        if ids is None:
            raise ValueError("快照不可用或已过期，请重新查询")
        subset = ids if page is None else ids[(page - 1) * 20 : page * 20]
        if not subset:
            return dict(rows=[], total=len(ids))
        data = [
            dict(item)
            for item in c.execute(
                select(contracts)
                .where(contracts.c.id.in_(subset))
                .order_by(contracts.c.id)
            ).mappings()
        ]
        if [r["id"] for r in data] != subset:
            raise ValueError("合同已变化，请重新查询")
        return dict(rows=data, total=len(ids))
