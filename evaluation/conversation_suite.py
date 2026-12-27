#!/usr/bin/env python3
"""ContractMind 对话测试集。

针对已启动的 HTTP 服务运行，不改数据库，不断言自然语言必须逐字一致。
默认基线来自固定随机种子：全库 1000 份；2025 年 229 份；2024 年 191 份。
预期中的范围统计、排除字段、澄清和只读语义是当前 V2 的验收契约。

用法：
  uv run python evaluation/conversation_suite.py
  uv run python evaluation/conversation_suite.py --case screenshot_scope --case conflict
  uv run python evaluation/conversation_suite.py --long-fillers 40
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from typing import Any

import httpx


@dataclass
class Expect:
    status: str | tuple[str, ...] | None = None
    total: int | None = None
    filters: dict[str, Any] | None = None
    filters_present: dict[str, Any] = field(default_factory=dict)
    filters_absent: list[str] = field(default_factory=list)
    reply_all: list[str] = field(default_factory=list)
    reply_any: list[str] = field(default_factory=list)
    same_filters: bool = False
    same_result: bool = False
    model_calls_max: int | None = None
    download: bool | None = None


@dataclass
class Turn:
    text: str
    expect: Expect = field(default_factory=Expect)


@dataclass
class Case:
    id: str
    title: str
    turns: list[Turn]


def build_cases(long_fillers: int) -> list[Case]:
    base = [
        Turn(
            "查询2025年的合同",
            Expect(status="ok", total=229, filters={"years": [2025]}),
        ),
        Turn(
            "只看30天账期",
            Expect(status="ok", filters_present={"years": [2025], "terms": "NET30"}),
        ),
        Turn(
            "金额超过10万元",
            Expect(
                status="ok",
                filters_present={
                    "years": [2025],
                    "terms": "NET30",
                    "min_cents": 10000001,
                },
            ),
        ),
        Turn(
            "只要销售部",
            Expect(
                status="ok",
                total=41,
                filters={
                    "years": [2025],
                    "terms": "NET30",
                    "min_cents": 10000001,
                    "department": "销售部",
                },
            ),
        ),
    ]

    cases = [
        Case(
            "screenshot_scope",
            "截图复现：当前结果与数据库全库范围消歧",
            [
                Turn(
                    "查询2025年的合同",
                    Expect(status="ok", total=229, filters={"years": [2025]}),
                ),
                Turn(
                    "总共有几分合同",
                    Expect(
                        status="ok",
                        total=229,
                        same_filters=True,
                        same_result=True,
                        reply_all=["229", "1000"],
                    ),
                ),
                Turn(
                    "我说数据库",
                    Expect(
                        status="ok",
                        total=229,
                        same_filters=True,
                        same_result=True,
                        reply_all=["数据库", "1000"],
                    ),
                ),
                Turn(
                    "我说不止2025年",
                    Expect(
                        status="ok",
                        total=1000,
                        filters={},
                        reply_any=["不限", "全部", "所有", "取消"],
                    ),
                ),
            ],
        ),
        Case(
            "global_count",
            "明确询问全库统计，不覆盖当前筛选快照",
            [
                Turn(
                    "查询2025年的合同",
                    Expect(status="ok", total=229, filters={"years": [2025]}),
                ),
                Turn(
                    "数据库里一共有多少份合同？",
                    Expect(
                        status="ok",
                        total=229,
                        same_filters=True,
                        same_result=True,
                        reply_all=["1000", "数据库"],
                    ),
                ),
                Turn(
                    "这些合同总金额是多少？",
                    Expect(
                        status="ok",
                        total=229,
                        same_filters=True,
                        same_result=True,
                        reply_any=["229"],
                    ),
                ),
            ],
        ),
        Case(
            "year_exclusion",
            "显式排除年份，而不是把新条件误当覆盖",
            [
                Turn(
                    "查询2025年的合同",
                    Expect(status="ok", total=229, filters={"years": [2025]}),
                ),
                Turn(
                    "除了2025年，其它年份都要",
                    Expect(
                        status="ok",
                        total=771,
                        filters={"exclude_years": [2025]},
                        reply_all=["2025"],
                        reply_any=["排除", "除外", "不包含"],
                    ),
                ),
            ],
        ),
        Case(
            "correction_export",
            "多轮局部修正与隐式导出",
            [
                *base,
                Turn(
                    "不止2025年，其他条件保留",
                    Expect(
                        status="ok",
                        total=89,
                        filters={
                            "terms": "NET30",
                            "min_cents": 10000001,
                            "department": "销售部",
                        },
                        filters_absent=["years", "exclude_years"],
                    ),
                ),
                Turn(
                    "年份改成2024年",
                    Expect(
                        status="ok",
                        total=11,
                        filters={
                            "years": [2024],
                            "terms": "NET30",
                            "min_cents": 10000001,
                            "department": "销售部",
                        },
                    ),
                ),
                Turn(
                    "把这些合同导出为Excel",
                    Expect(
                        status="ok",
                        total=11,
                        same_filters=True,
                        download=True,
                        model_calls_max=0,
                    ),
                ),
            ],
        ),
        Case(
            "conflict",
            "金额冲突必须确认后才覆盖原条件",
            [
                Turn(
                    "查询2025年的合同",
                    Expect(status="ok", total=229, filters={"years": [2025]}),
                ),
                Turn(
                    "金额超过10万元",
                    Expect(status="ok", filters_present={"min_cents": 10000001}),
                ),
                Turn(
                    "金额低于5万元",
                    Expect(
                        status="pending",
                        filters_present={"min_cents": 10000001},
                        filters_absent=["max_cents"],
                        reply_any=["确认", "替换", "冲突"],
                    ),
                ),
                Turn(
                    "取消修改", Expect(status="ok", same_filters=True, same_result=True)
                ),
                Turn(
                    "金额低于5万元",
                    Expect(status="pending", filters_present={"min_cents": 10000001}),
                ),
                Turn(
                    "确认替换",
                    Expect(
                        status="ok",
                        total=18,
                        filters={"years": [2025], "max_cents": 4999999},
                        filters_absent=["min_cents"],
                    ),
                ),
            ],
        ),
        Case(
            "interruption",
            "业务问答穿插不改变筛选状态",
            [
                Turn(
                    "查询2025年的合同",
                    Expect(status="ok", total=229, filters={"years": [2025]}),
                ),
                Turn(
                    "只看30天账期",
                    Expect(
                        status="ok", filters_present={"years": [2025], "terms": "NET30"}
                    ),
                ),
                Turn(
                    "金额超过10万元",
                    Expect(
                        status="ok",
                        filters_present={
                            "years": [2025],
                            "terms": "NET30",
                            "min_cents": 10000001,
                        },
                    ),
                ),
                Turn(
                    "付款条件和付款状态有什么区别？",
                    Expect(
                        status="ok",
                        same_filters=True,
                        same_result=True,
                        reply_all=["付款条件", "付款状态"],
                    ),
                ),
                Turn(
                    "只要销售部",
                    Expect(
                        status="ok",
                        total=41,
                        filters={
                            "years": [2025],
                            "terms": "NET30",
                            "min_cents": 10000001,
                            "department": "销售部",
                        },
                    ),
                ),
            ],
        ),
        Case(
            "read_only_boundary",
            "不支持写操作时给出可理解说明，而不是笼统报错",
            [
                Turn(
                    "查询2025年的合同",
                    Expect(status="ok", total=229, filters={"years": [2025]}),
                ),
                Turn(
                    "帮我把这些合同全部作废",
                    Expect(
                        status="ok",
                        same_filters=True,
                        same_result=True,
                        reply_any=["只读", "不能", "不支持", "无法", "仅支持"],
                    ),
                ),
            ],
        ),
    ]

    fillers = [
        "付款条件是什么意思？",
        "付款状态和付款条件有什么区别？",
        "账期30天对应哪个编码？",
        "合同金额是按元还是按分存储？",
    ]
    long_turns: list[Turn] = list(base)
    long_turns += [
        Turn(
            fillers[i % len(fillers)],
            Expect(status="ok", same_filters=True, same_result=True),
        )
        for i in range(long_fillers)
    ]
    long_turns += [
        Turn(
            "不止2025年，其他条件保留",
            Expect(
                status="ok",
                total=89,
                filters={
                    "terms": "NET30",
                    "min_cents": 10000001,
                    "department": "销售部",
                },
                filters_absent=["years", "exclude_years"],
            ),
        ),
        Turn(
            "把这些合同导出为CSV",
            Expect(
                status="ok",
                total=89,
                same_filters=True,
                download=True,
                model_calls_max=0,
            ),
        ),
    ]
    cases.append(
        Case(
            "long_memory",
            f"长对话：{long_fillers} 轮穿插后仍保留早期条件并导出",
            long_turns,
        )
    )
    interview_fillers = [
        "付款条件是什么意思？",
        "付款状态和付款条件有什么区别？",
        "账期30天对应哪个编码？",
        "合同金额是按元还是按分存储？",
        "导出上限是多少？",
        "怎么导出Excel？",
    ]
    interview_turns: list[Turn] = [
        *base,
        Turn(
            "总共有几分合同",
            Expect(
                status="ok",
                total=41,
                same_filters=True,
                same_result=True,
                reply_all=["41", "1000"],
            ),
        ),
        Turn(
            "我说数据库",
            Expect(
                status="ok",
                total=41,
                same_filters=True,
                same_result=True,
                reply_all=["数据库", "1000"],
            ),
        ),
        Turn(
            "按部门统计这些合同",
            Expect(
                status="ok",
                total=41,
                same_filters=True,
                same_result=True,
                reply_all=["销售部", "41"],
            ),
        ),
        *[
            Turn(
                interview_fillers[i % len(interview_fillers)],
                Expect(status="ok", same_filters=True, same_result=True),
            )
            for i in range(long_fillers)
        ],
        Turn(
            "金额低于5万元",
            Expect(
                status="pending",
                filters_present={
                    "years": [2025],
                    "terms": "NET30",
                    "min_cents": 10000001,
                    "department": "销售部",
                },
                filters_absent=["max_cents"],
                reply_any=["确认", "替换", "冲突"],
            ),
        ),
        Turn(
            "取消修改",
            Expect(
                status="ok",
                same_filters=True,
                same_result=True,
            ),
        ),
        Turn(
            "帮我把这些合同全部作废",
            Expect(
                status="ok",
                same_filters=True,
                same_result=True,
                reply_any=["只读", "不能", "不支持", "无法", "仅支持"],
            ),
        ),
        Turn(
            "除了2025年，其它年份都要",
            Expect(
                status="ok",
                total=48,
                filters={
                    "exclude_years": [2025],
                    "terms": "NET30",
                    "min_cents": 10000001,
                    "department": "销售部",
                },
            ),
        ),
        Turn(
            "查询2025年的合同",
            Expect(
                status="ok",
                total=41,
                filters={
                    "years": [2025],
                    "terms": "NET30",
                    "min_cents": 10000001,
                    "department": "销售部",
                },
                filters_absent=["exclude_years"],
            ),
        ),
        Turn(
            "把这些合同导出为Excel",
            Expect(
                status="ok",
                total=41,
                same_filters=True,
                download=True,
                model_calls_max=0,
            ),
        ),
    ]
    cases.append(
        Case(
            "interview_demo",
            f"面试全景长对话：筛选+消歧+分组+{long_fillers}轮穿插+冲突+越权+排除/查回+0调用导出",
            interview_turns,
        )
    )
    return cases


def check_turn(
    data: dict[str, Any],
    expect: Expect,
    previous: dict[str, Any] | None,
    client: httpx.Client,
) -> list[str]:
    errors: list[str] = []
    filters = data.get("filters", {})
    if expect.status is not None:
        allowed = (expect.status,) if isinstance(expect.status, str) else expect.status
        if data.get("status") not in allowed:
            errors.append(f"status={data.get('status')!r}，期望 {allowed!r}")
    if expect.total is not None and data.get("total") != expect.total:
        errors.append(f"total={data.get('total')}，期望 {expect.total}")
    if expect.filters is not None and filters != expect.filters:
        errors.append(f"filters={filters!r}，期望 {expect.filters!r}")
    for key, value in expect.filters_present.items():
        if filters.get(key) != value:
            errors.append(f"filters[{key!r}]={filters.get(key)!r}，期望 {value!r}")
    for key in expect.filters_absent:
        if key in filters:
            errors.append(f"filters 不应含 {key!r}，实际 {filters[key]!r}")
    reply = data.get("reply") or ""
    for word in expect.reply_all:
        if word not in reply:
            errors.append(f"回复缺少 {word!r}")
    if expect.reply_any and not any(word in reply for word in expect.reply_any):
        errors.append(f"回复未命中任一关键词 {expect.reply_any!r}")
    if (
        expect.same_filters
        and previous is not None
        and filters != previous.get("filters")
    ):
        errors.append(f"筛选被意外修改：{previous.get('filters')!r} → {filters!r}")
    if (
        expect.same_result
        and previous is not None
        and data.get("result_id") != previous.get("result_id")
    ):
        errors.append("最近结果快照被意外覆盖")
    calls = (data.get("trace") or {}).get("model_calls")
    if expect.model_calls_max is not None and (
        calls is None or calls > expect.model_calls_max
    ):
        errors.append(f"model_calls={calls}，上限 {expect.model_calls_max}")
    if expect.download is not None:
        has = bool(data.get("download"))
        if has != expect.download:
            errors.append(f"download={data.get('download')!r}，期望 {expect.download}")
        elif has:
            response = client.get(data["download"])
            if response.status_code != 200 or not response.content:
                errors.append(
                    f"下载失败 HTTP {response.status_code} / {len(response.content)} bytes"
                )
    return errors


def compact(data: dict[str, Any] | None) -> str:
    if not data:
        return "无响应"
    trace = data.get("trace") or {}
    return (
        f"status={data.get('status')} total={data.get('total')} "
        f"filters={json.dumps(data.get('filters', {}), ensure_ascii=False)} "
        f"calls={trace.get('model_calls')} mode={trace.get('mode')} reply={data.get('reply')!r}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--case", action="append", dest="case_ids", help="只运行指定用例，可重复"
    )
    parser.add_argument(
        "--long-fillers", type=int, default=12, help="长对话场景插入的问答轮数，至少 8"
    )
    parser.add_argument("--timeout", type=float, default=90)
    parser.add_argument("--json", action="store_true", help="额外输出机器可读失败明细")
    args = parser.parse_args()
    if args.long_fillers < 8:
        parser.error("--long-fillers 至少为 8，否则早期消息仍在 12 条窗口内")

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    cases = build_cases(args.long_fillers)
    if args.case_ids:
        cases = [case for case in cases if case.id in args.case_ids]
        missing = set(args.case_ids) - {case.id for case in cases}
        if missing:
            parser.error(f"未知用例：{sorted(missing)}")

    passed_turns = failed_turns = 0
    details: list[dict[str, Any]] = []
    with httpx.Client(
        base_url=args.base_url, timeout=args.timeout, trust_env=False
    ) as client:
        for case in cases:
            try:
                sid = client.post("/api/sessions").json()["sid"]
            except Exception as exc:
                print(f"[ERROR] 无法连接 {args.base_url}: {exc}")
                return 2
            print(f"\n=== {case.id} | {case.title} ===")
            previous = None
            for index, turn in enumerate(case.turns, 1):
                response = client.post(
                    "/api/chat", json={"sid": sid, "text": turn.text}
                )
                if response.status_code != 200:
                    data = {
                        "status": "http-error",
                        "reply": response.text,
                        "filters": {},
                        "total": None,
                    }
                else:
                    data = response.json()
                errors = check_turn(data, turn.expect, previous, client)
                mark = "PASS" if not errors else "FAIL"
                if errors:
                    failed_turns += 1
                else:
                    passed_turns += 1
                print(f"[{mark}] {index:02d} 用户：{turn.text}")
                if errors:
                    print(f"       实际：{compact(data)}")
                    for error in errors:
                        print(f"       断言：{error}")
                previous = data
                details.append(
                    {
                        "case": case.id,
                        "turn": index,
                        "text": turn.text,
                        "ok": not errors,
                        "errors": errors,
                        "actual": data,
                    }
                )

    print(
        f"\n总计：{len(cases)} 个对话场景，{passed_turns + failed_turns} 轮；通过 {passed_turns}，失败 {failed_turns}。"
    )
    if args.json:
        print(
            json.dumps(
                [d for d in details if not d["ok"]], ensure_ascii=False, indent=2
            )
        )
    return 0 if failed_turns == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
