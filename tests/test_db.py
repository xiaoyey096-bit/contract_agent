from sqlalchemy import text


def test_seed_and_cache():
    from app.db import cache, create, engine, load_state
    from app.seed import seed

    seed()
    seed()
    with engine.connect() as c:
        assert c.execute(
            text(
                "select (select count(*) from contracts),count(*) filter(where kind='field'),count(*) filter(where kind='rule') from metadata"
            )
        ).one() == (1000, 300, 100)
    sid = create()
    cache.setex(f"contract:{sid}:0", 60, '{"version":0}')
    assert load_state(sid)["version"] == 1
    assert cache.ping()
