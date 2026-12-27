import pytest


@pytest.fixture
def chat():
    from app.db import create
    from app.graph import turn

    def send(message):
        return turn(send.sid, message, False)

    send.sid = create()
    return send
