"""Strict JSON adapter. The public request never contains credentials or configuration."""

import ast
import json
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

BUDGET = 32768 - 4096 - 2048
FieldName = Literal["years", "terms", "department", "min_cents", "max_cents"]


class Patch(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    years: list[int] = Field(default_factory=list, min_length=1)
    terms: Literal["NET30", "NET60", "PREPAID"] = "NET30"
    department: Literal["销售部", "采购部", "技术部", "财务部"] = "销售部"
    min_cents: int = 0
    max_cents: int = 0

    @field_validator("terms", "department", mode="before")
    @classmethod
    def normalize_enum(cls, value, info):
        if isinstance(value, list) and len(value) == 1:
            value = value[0]
        if info.field_name == "terms" and isinstance(value, str):
            return value.strip().upper()
        if info.field_name == "department" and isinstance(value, str):
            return value.strip()
        return value


class Delta(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    intent: Literal["query", "count", "explain", "export", "reset", "unknown"]
    patch: Patch
    remove: list[FieldName]
    replace: bool
    append: bool
    answer: str

    @field_validator("intent", mode="before")
    @classmethod
    def normalize_intent(cls, value):
        aliases = {
            "查询": "query",
            "修改": "query",
            "追加": "query",
            "筛选": "query",
            "计数": "count",
            "统计": "count",
            "解释": "explain",
            "知识问答": "explain",
            "导出": "export",
            "重置": "reset",
            "清空": "reset",
            "未知": "unknown",
            "澄清": "unknown",
        }
        return aliases.get(value, value)


def encode(data: object) -> bytes:
    return json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")


def request(system: str, data: dict) -> dict:
    # Reserve 128 serialized bytes for the private model identifier, even offline.
    return {
        "model": "_" * 128,
        "temperature": 0,
        "max_tokens": 4096,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": encode(data).decode()},
        ],
    }


def _config():
    source = Path("E:/work_document/model_key.txt").read_text(encoding="utf-8-sig")
    (assignment,) = ast.parse(source).body
    config = ast.literal_eval(assignment.value)
    base = config.get("base_url") or config["api_base"]
    name = config.get("model") or config["model_name"]
    url = urlsplit(base)
    if (
        url.scheme != "https"
        or url.netloc != "gw.shirongai.cn"
        or url.query
        or url.fragment
        or not name.lower().startswith("deepseek")
        or len(encode(name)) > 130
    ):
        raise ValueError
    return (
        config["api_key"],
        "https://gw.shirongai.cn" + url.path.rstrip("/") + "/chat/completions",
        name,
    )


def _chat(request: dict) -> dict:
    try:
        key, url, name = _config()
        body = encode(dict(request, model=name))
        if len(body) > BUDGET:
            raise ValueError
        with httpx.Client(
            timeout=60, trust_env=False, follow_redirects=False
        ) as client:
            response = client.post(
                url,
                content=body,
                headers={
                    "Authorization": "Bearer " + key,
                    "Content-Type": "application/json",
                },
            )
            response.raise_for_status()
            choice = response.json()["choices"][0]
            content = choice["message"]["content"]
            if choice.get("finish_reason", "stop") != "stop" or key in content:
                raise ValueError
            result = json.loads(content)
            if isinstance(result, dict):
                return result
    except Exception:
        pass
    raise ValueError("模型调用失败")


def extract(request: dict) -> dict:
    try:
        delta = Delta.model_validate(_chat(request))
        fields = delta.patch.model_fields_set
        if (
            fields.intersection(delta.remove)
            or (delta.answer and delta.intent != "explain")
            or (delta.append and "years" not in fields)
            or (delta.replace and not fields.intersection({"min_cents", "max_cents"}))
            or (
                delta.intent in {"explain", "reset", "unknown"}
                and (fields or delta.remove)
            )
        ):
            raise ValueError
        return delta.model_dump(exclude_unset=True)
    except Exception:
        pass
    raise ValueError("模型调用或增量校验失败")
