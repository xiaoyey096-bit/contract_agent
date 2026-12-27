"""Strict model adapter for ContractMind V2. Credentials never enter public data."""

import ast
import contextvars
import json
import logging
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator

logger = logging.getLogger("contractmind.model")
_usage_var: contextvars.ContextVar[dict[str, int] | None] = contextvars.ContextVar(
    "contractmind_usage", default=None
)


def reset_usage() -> None:
    _usage_var.set({"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})


def get_usage() -> dict[str, int]:
    cur = _usage_var.get()
    if cur is None:
        return {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    return dict(cur)


BUDGET = 32768 - 4096 - 2048
Department = Literal["销售部", "采购部", "技术部", "财务部"]
GroupBy = Literal["department", "year", "terms"]
FieldName = Literal[
    "years",
    "exclude_years",
    "terms",
    "department",
    "exclude_departments",
    "min_cents",
    "max_cents",
]
Action = Literal[
    "filter_query", "aggregate", "explain", "export", "reset", "clarify", "refuse"
]


class Patch(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    years: list[int] = Field(default_factory=list, min_length=1)
    exclude_years: list[int] = Field(default_factory=list, min_length=1)
    terms: Literal["NET30", "NET60", "PREPAID"] = "NET30"
    department: Department = "销售部"
    exclude_departments: list[Department] = Field(default_factory=list, min_length=1)
    min_cents: int = 0
    max_cents: int = 0

    @field_validator("years", "exclude_years", mode="before")
    @classmethod
    def normalize_year_list(cls, value):
        if isinstance(value, int) and not isinstance(value, bool):
            return [value]
        if isinstance(value, str) and value.isdigit():
            return [int(value)]
        return value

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

    @field_validator("exclude_departments", mode="before")
    @classmethod
    def normalize_department_list(cls, value):
        if isinstance(value, str):
            return [value.strip()]
        if isinstance(value, list):
            return [x.strip() if isinstance(x, str) else x for x in value]
        return value


class TaskSpec(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    action: Action
    metric: Literal["count", "sum_amount"] | None
    scope: Literal["current_result", "database", "both", "ambiguous"] | None
    group_by: GroupBy | None = None
    patch: Patch
    clear: list[FieldName]
    replace: bool
    append: bool
    answer: str

    @field_validator("group_by", mode="before")
    @classmethod
    def normalize_group_by(cls, value):
        if value is None or value == "":
            return None
        aliases = {
            "department": "department",
            "dept": "department",
            "部门": "department",
            "所属部门": "department",
            "year": "year",
            "years": "year",
            "年份": "year",
            "签订年份": "year",
            "terms": "terms",
            "term": "terms",
            "账期": "terms",
            "付款条件": "terms",
        }
        return aliases.get(str(value).strip().lower() if isinstance(value, str) else value, value)

    @field_validator("action", mode="before")
    @classmethod
    def normalize_action(cls, value):
        aliases = {
            "query": "filter_query",
            "filter": "filter_query",
            "查询": "filter_query",
            "修改": "filter_query",
            "追加": "filter_query",
            "筛选": "filter_query",
            "count": "aggregate",
            "统计": "aggregate",
            "计数": "aggregate",
            "解释": "explain",
            "知识问答": "explain",
            "导出": "export",
            "重置": "reset",
            "清空": "reset",
            "澄清": "clarify",
            "unknown": "clarify",
            "未知": "clarify",
            "拒绝": "refuse",
        }
        return aliases.get(value, value)

    @field_validator("metric", mode="before")
    @classmethod
    def normalize_metric(cls, value):
        aliases = {
            "数量": "count",
            "份数": "count",
            "计数": "count",
            "总金额": "sum_amount",
            "金额合计": "sum_amount",
            "sum": "sum_amount",
            "amount": "sum_amount",
        }
        return aliases.get(value, value)

    @field_validator("scope", mode="before")
    @classmethod
    def normalize_scope(cls, value):
        aliases = {
            "current": "current_result",
            "current_result": "current_result",
            "当前": "current_result",
            "当前结果": "current_result",
            "当前筛选": "current_result",
            "database": "database",
            "all": "database",
            "all_database": "database",
            "数据库": "database",
            "全库": "database",
            "全量": "database",
            "全部": "database",
            "both": "both",
            "两者": "both",
            "两个都": "both",
            "全部口径": "both",
            "ambiguous": "ambiguous",
            "unknown": "ambiguous",
            "不明确": "ambiguous",
        }
        return aliases.get(value, value)


def encode(data: object) -> bytes:
    return json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")


def request(system: str, data: dict) -> dict:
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
            payload = response.json()
            usage = payload.get("usage")
            if isinstance(usage, dict):
                cur = _usage_var.get()
                if cur is None:
                    cur = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
                    _usage_var.set(cur)
                for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    v = usage.get(k)
                    if isinstance(v, int) and not isinstance(v, bool):
                        cur[k] += v
            choice = payload["choices"][0]
            content = choice["message"]["content"]
            if choice.get("finish_reason", "stop") != "stop" or key in content:
                logger.warning("model_invalid_completion finish_reason=%s", choice.get("finish_reason"))
                raise ValueError
            result = json.loads(content)
            if isinstance(result, dict):
                return result
    except httpx.HTTPStatusError as exc:
        logger.warning("model_http_error status=%s", exc.response.status_code)
    except Exception as exc:
        logger.warning("model_call_error type=%s", type(exc).__name__)
    raise ValueError("模型调用失败")


def _normalize_raw(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("模型返回不是对象")
    data = dict(raw)
    action = data.get("action")
    if action in ("count", "计数", "统计"):
        data["action"] = "aggregate"
        if not data.get("metric"):
            data["metric"] = "count"
    data.setdefault("metric", None)
    data.setdefault("scope", None)
    data.setdefault("group_by", None)
    if data.get("metric") is None:
        data["metric"] = None
    if data.get("scope") is None:
        data["scope"] = None
    if data.get("group_by") is None:
        data["group_by"] = None
    data.setdefault("answer", "")
    if data.get("answer") is None:
        data["answer"] = ""
    data["replace"] = bool(data.get("replace", False))
    data["append"] = bool(data.get("append", False))

    patch = data.get("patch")
    if patch is None:
        patch = {}
    if isinstance(patch, dict):
        patch = {
            k: v for k, v in patch.items() if v is not None and v != "" and v != []
        }
    data["patch"] = patch

    clear = data.get("clear")
    if clear is None:
        clear = []
    if isinstance(clear, str):
        clear = [clear]
    if isinstance(clear, list):
        expanded = []
        aliases = {
            "year": "years",
            "年份": "years",
            "dept": "department",
            "部门": "department",
            "amount": ["min_cents", "max_cents"],
            "金额": ["min_cents", "max_cents"],
            "term": "terms",
            "账期": "terms",
        }
        for item in clear:
            mapped = aliases.get(item, item)
            if isinstance(mapped, list):
                expanded.extend(mapped)
            else:
                expanded.append(mapped)
        clear = expanded
    data["clear"] = clear
    return data


def extract(request: dict) -> dict:
    try:
        raw = _normalize_raw(_chat(request))
        task = TaskSpec.model_validate(raw)
        action = task.action
        patch = task.patch.model_dump(exclude_unset=True, exclude_none=True)
        clear = list(dict.fromkeys(task.clear))
        metric, scope, group_by = task.metric, task.scope, task.group_by

        if action == "aggregate":
            if metric is None:
                raise ValueError
        else:
            metric, scope, group_by = None, None, None

        if action in ("explain", "clarify", "refuse", "reset"):
            patch, clear = {}, []
            task.replace = task.append = False
        if action == "explain" and not task.answer.strip():
            pass
        if action in ("filter_query", "export", "aggregate", "reset"):
            task.answer = ""

        has_amount = bool({"min_cents", "max_cents"}.intersection(patch))
        has_amount_clear = bool({"min_cents", "max_cents"}.intersection(clear))
        if not has_amount and not has_amount_clear:
            task.replace = False
        if "years" not in patch:
            task.append = False
        out = {
            "action": action,
            "metric": metric,
            "scope": scope,
            "patch": patch,
            "clear": clear,
            "replace": task.replace,
            "append": task.append,
            "answer": task.answer,
        }
        if group_by is not None:
            out["group_by"] = group_by
        return out
    except Exception:
        pass
    raise ValueError("模型调用或结构化校验失败")


def rewrite(request: dict) -> dict:
    try:
        raw = _chat(request)
        query = (
            raw.get("canonical_query") or raw.get("rewritten_query") or raw.get("query")
        )
        if not isinstance(query, str) or not query.strip() or len(query) > 500:
            raise ValueError
        candidates = raw.get("candidates") or [query]
        if not isinstance(candidates, list):
            raise ValueError
        clean = [
            item.strip()
            for item in candidates
            if isinstance(item, str) and item.strip()
        ][:3]
        if not clean:
            clean = [query.strip()]
        note = raw.get("note", "")
        return {
            "canonical_query": query.strip(),
            "candidates": clean,
            "note": note[:200] if isinstance(note, str) else "",
        }
    except Exception:
        pass
    raise ValueError("查询改写失败")


def hyde(request: dict) -> str:
    try:
        raw = _chat(request)
        document = (
            raw.get("description")
            or raw.get("hypothetical_document")
            or raw.get("document")
        )
        if not isinstance(document, str) or not document.strip() or len(document) > 500:
            raise ValueError
        return document.strip()
    except Exception:
        pass
    raise ValueError("HyDE 召回扩写失败")
