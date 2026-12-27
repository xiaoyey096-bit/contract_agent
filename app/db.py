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
                "update sessions set state=cast(:data as jsonb), version=version+1 where sid=:s and version=:v"
            ),
            dict(s=sid, v=version, data=json.dumps(state)),
        ).rowcount:
            raise ValueError("会话已更新，请重新提交")
        c.execute(
            text("insert into messages values (:s,:v,:u,:r)"),
            dict(s=sid, v=version, u=user, r=reply),
        )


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
