from fastapi import FastAPI, Query, Request
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from app import db, export, graph, query

app = FastAPI(title="ContractMind")
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"]
)


class Message(BaseModel):
    sid: str = Field(pattern="^[a-f0-9]{32}$")
    text: str = Field(max_length=6000)


@app.exception_handler(ValueError)
async def invalid(request: Request, exc: ValueError):
    return JSONResponse({"detail": "资源无效或已过期"}, 404)


@app.post("/api/sessions")
def create():
    return {"sid": db.create()}


@app.post("/api/chat")
def chat(body: Message):
    return graph.turn(body.sid, body.text)


@app.get("/api/results/{rid}")
def results(rid: str, sid: str, page: int = Query(1, ge=1)):
    return query.rows(sid, rid, page)


@app.get("/api/exports/{token}")
def download(token: str, sid: str):
    path = export.file_path(sid, token)
    return FileResponse(
        path, filename="合同明细" + path.suffix, headers={"Cache-Control": "no-store"}
    )
