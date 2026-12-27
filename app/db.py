import json
from pathlib import Path
from uuid import uuid4

from redis import Redis, RedisError
from sqlalchemy import URL, create_engine, text

ROOT = Path(__file__).resolve().parents[1]
config = dict(
    line.split("=", 1)
    for line in (ROOT / ".env").read_text().splitlines()
    if "=" in line
)
engine = create_engine(
    URL.create(
        "postgresql+psycopg",
        username="contract_user",
        password=config["DB_SECRET"],
        host="127.0.0.1",
        port=5433,
        database="contract_agent",
    ),
    pool_pre_ping=True,
)
cache = Redis(
    host="127.0.0.1",
    port=6380,
    password=config["CACHE_SECRET"],
    socket_timeout=1,
    socket_connect_timeout=1,
)


def create():
    sid = uuid4().hex
    with engine.begin() as c:
        c.execute(
            text("insert into sessions(sid,state) values(:s,cast(:v as jsonb))"),
            dict(
                s=sid,
                v=json.dumps(
                    dict(
                        filters={},
                        pending=None,
                        summary="",
                        cursor=0,
                        result_id=None,
                        total=0,
                        amount_cents=0,
                        last_task=None,
                    )
                ),
            ),
        )
    return sid


def load_state(sid):
    with engine.connect() as c:
        version = c.scalar(
            text("select version from sessions where sid=:s"), dict(s=sid)
        )
        if not version:
            raise ValueError("会话不存在")
        key = f"contract:{sid}:{version}"
        try:
            data = cache.get(key)
            if data:
                return json.loads(data)
        except RedisError:
            pass
        row = c.execute(
            text("select state,version from sessions where sid=:s"), dict(s=sid)
        ).one()
        state = dict(row.state, version=row.version)
        try:
            cache.setex(f"contract:{sid}:{row.version}", 600, json.dumps(state))
        except RedisError:
            pass
        return state


def save(sid, state, user, reply):
    with engine.begin() as c:
        version = state.pop("version")
        if not c.execute(
            text(
                "update sessions set state=cast(:data as jsonb), version=version+1, "
                "updated_at=now(), "
                "title=case when coalesce(title, '')='' then :title else title end "
                "where sid=:s and version=:v"
            ),
            dict(s=sid, v=version, data=json.dumps(state), title=user[:24]),
        ).rowcount:
            raise ValueError("会话已更新，请重新提交")
        created_at = c.scalar(
            text(
                "insert into messages(sid,v,question,reply) values (:s,:v,:u,:r) returning created_at"
            ),
            dict(s=sid, v=version, u=user, r=reply),
        )
    return created_at.isoformat() if created_at is not None else ""


def list_sessions(limit: int = 30) -> list[dict]:
    with engine.connect() as c:
        rows = c.execute(
            text(
                """
                select s.sid,
                       coalesce(nullif(s.title, ''), '新会话') as title,
                       s.updated_at,
                       s.state,
                       count(m.v) as turn_count
                from sessions s
                left join messages m on m.sid = s.sid
                group by s.sid, s.title, s.updated_at, s.state
                order by s.updated_at desc
                limit :lim
                """
            ),
            dict(lim=limit),
        ).mappings()
        return [
            {
                "sid": r["sid"],
                "title": r["title"],
                "updated_at": r["updated_at"].isoformat() if r["updated_at"] else "",
                "turn_count": int(r["turn_count"]),
                "filters": (r["state"] or {}).get("filters", {}),
                "total": int((r["state"] or {}).get("total", 0)),
            }
            for r in rows
        ]


def get_session(sid: str) -> dict:
    with engine.connect() as c:
        row = (
            c.execute(
                text(
                    """
                    select sid,
                           coalesce(nullif(title, ''), '新会话') as title,
                           created_at,
                           updated_at,
                           state
                    from sessions
                    where sid=:s
                    """
                ),
                dict(s=sid),
            )
            .mappings()
            .first()
        )
        if not row:
            raise ValueError("会话不存在")
        msgs = c.execute(
            text(
                "select v, question, reply, created_at from messages where sid=:s order by v"
            ),
            dict(s=sid),
        ).mappings()
        return {
            "sid": row["sid"],
            "title": row["title"],
            "created_at": row["created_at"].isoformat() if row["created_at"] else "",
            "updated_at": row["updated_at"].isoformat() if row["updated_at"] else "",
            "state": row["state"] or {},
            "messages": [
                {
                    "v": int(m["v"]),
                    "question": m["question"],
                    "reply": m["reply"],
                    "created_at": m["created_at"].isoformat()
                    if m["created_at"]
                    else "",
                }
                for m in msgs
            ],
        }


def history(sid):
    with engine.connect() as c:
        return [
            msg
            for pair in c.execute(
                text("select question,reply from messages where sid=:s order by v"),
                dict(s=sid),
            )
            for msg in pair
        ]
