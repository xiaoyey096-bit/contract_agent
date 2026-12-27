"""自然语言任务解析、模型结果校对与筛选条件合并。"""

import copy
import re
from datetime import date
from decimal import Decimal

DEPARTMENTS = ("销售部", "采购部", "技术部", "财务部")
CLEAR_FIELDS = {
    "years": ("years", "exclude_years"),
    "terms": ("terms",),
    "department": ("department", "exclude_departments"),
    "min_cents": ("min_cents",),
    "max_cents": ("max_cents",),
}


def new_task(action="filter_query"):
    return {
        "action": action,
        "metric": None,
        "scope": None,
        "group_by": None,
        "patch": {},
        "clear": [],
        "replace": False,
        "append": False,
        "answer": "",
    }


def _affected(clear):
    return {key for name in clear for key in CLEAR_FIELDS.get(name, (name,))}


def parse(text, state=None):
    """离线规则解析，也用于校对在线模型的结构化输出。"""
    state = state or {}
    filters = state.get("filters") or {}
    last = state.get("last_task") or {}
    t = text.strip().lower()
    out = new_task()
    patch = out["patch"]
    clear = out["clear"]

    if re.search("清空|重置|重新开始", t):
        return {**out, "action": "reset"}
    if re.search(
        "作废|删除合同|移除合同|修改合同|更新合同|删掉合同|创建合同|插入合同", t
    ):
        return {
            **out,
            "action": "refuse",
            "answer": "当前是只读问数助手，只支持查询、统计和导出，不能修改或作废合同。",
        }
    if re.search(
        "什么意思|是什么|区别|解释|含义|哪个编码|按元还是按分|怎么存储|单位是什么|"
        "导出上限|查询上限|导出限制|数量限制|上限是多少|限制是多少|怎么导出|如何导出|导出格式|支持.*格式|最多.*条",
        t,
    ):
        explain_ans = ""
        if re.search("导出|格式|上限|限制|最多", t) and re.search("导出|csv|excel|xlsx|条", t):
            explain_ans = (
                "当前支持导出 CSV 和 Excel（XLSX）两种格式，单次查询与导出上限为 1000 条；"
                "明确说“把这些合同导出来”会按最近查询快照直接导出，不调用大模型。"
            )
        elif re.search("付款|账期|net", t):
            explain_ans = (
                "付款条件约定何时付款，例如 NET30 表示约定起算日起 30 天内付款；"
                "付款状态表示是否实际付款。"
            )
        return {
            **out,
            "action": "explain",
            "answer": explain_ans,
        }

    db_word = re.search("数据库|全库|全量数据|全部数据", t)
    count_word = re.search(
        "多少份|几份|几分|几个|多少条|总数|数量|共有多少|一共多少|总共有|一共有", t
    )
    sum_word = re.search("总金额|总额|合计金额|金额合计|合同金额.{0,4}多少", t)
    current_word = re.search("这些|当前|这批|刚才|上面", t)
    group_by = None
    if re.search("按部门|分部门|各部门", t):
        group_by = "department"
    elif re.search("按年份|按年|分年份|各年份", t):
        group_by = "year"
    elif re.search("按账期|按付款条件|分账期|各账期", t):
        group_by = "terms"
    if group_by:
        scope = "database" if (db_word or not state.get("result_id")) else "current_result"
        if current_word and state.get("result_id") and not db_word:
            scope = "current_result"
        return {
            **out,
            "action": "aggregate",
            "metric": "sum_amount" if (sum_word or "金额" in t) else "count",
            "scope": scope,
            "group_by": group_by,
        }
    bare_db = re.fullmatch(
        r"(?:我说|我是说|就是|指的是|问的是)?\s*(?:数据库|全库|全量|全部数据|全部合同)(?:里|的)?[?？。!！]*",
        t,
    )
    if bare_db:
        if last.get("action") == "aggregate":
            return {
                **out,
                "action": "aggregate",
                "metric": last.get("metric") or "count",
                "scope": "database",
            }
        return {
            **out,
            "action": "clarify",
            "answer": "你想查询数据库全量，还是当前筛选结果？",
        }
    if db_word and sum_word:
        return {
            **out,
            "action": "aggregate",
            "metric": "sum_amount",
            "scope": "database",
        }
    if db_word and count_word:
        return {**out, "action": "aggregate", "metric": "count", "scope": "database"}
    if current_word and sum_word:
        return {
            **out,
            "action": "aggregate",
            "metric": "sum_amount",
            "scope": "current_result",
        }

    work = t
    for pattern in (
        r"(?:不限制|不限|取消|去掉|删除|不要)(?:合同)?(?:的)?(?:签订)?年份(?:条件|限制)?了?",
        r"(?:不限制|不限|取消|去掉|删除|不要)(?:合同)?(?:的)?(?:所属)?部门(?:条件|限制)?了?",
        r"(?:不限制|不限|取消|去掉|删除|不要)(?:合同)?(?:的)?(?:付款条件|账期)(?:条件|限制)?了?",
        r"(?:不限制|不限|取消|去掉|删除|不要)(?:合同)?(?:的)?金额(?:条件|限制)?了?",
    ):
        for match in list(re.finditer(pattern, work)):
            phrase = match.group(0)
            if "年份" in phrase:
                clear.append("years")
            elif "部门" in phrase:
                clear.append("department")
            elif "账期" in phrase or "付款条件" in phrase:
                clear.append("terms")
            elif "金额" in phrase:
                clear.extend(["min_cents", "max_cents"])
            work = work.replace(phrase, " ")

    for match in list(re.finditer(r"(?:不止|不只|不仅)(?:于)?\s*(20\d{2})\s*年", work)):
        clear.append("years")
        work = work.replace(match.group(0), " ")

    exclude_years = []
    exclude_departments = []
    for match in list(
        re.finditer(r"(?:除了|除开|排除|不看|不含|不要)([^，。,.；;]+)", work)
    ):
        phrase, body = match.group(0), match.group(1)
        years_in_phrase = [int(x) for x in re.findall(r"(?<!\d)(20\d\d)年", body)]
        depts_in_phrase = [d for d in DEPARTMENTS if d in body]
        if years_in_phrase:
            exclude_years.extend(years_in_phrase)
            work = work.replace(phrase, " ")
        elif depts_in_phrase:
            exclude_departments.extend(depts_in_phrase)
            work = work.replace(phrase, " ")
    if exclude_years:
        patch["exclude_years"] = sorted(set(exclude_years))
    if exclude_departments:
        patch["exclude_departments"] = list(dict.fromkeys(exclude_departments))

    years = [int(x) for x in re.findall(r"(?<!\d)(20\d\d)年", work)]
    for word, offset in (("去年", -1), ("今年", 0), ("前年", -2)):
        if word in work:
            years.append(date.today().year + offset)
    if years:
        patch["years"] = sorted(set(years))
        out["append"] = bool(re.search("也要|加上|追加", work))

    depts = [d for d in DEPARTMENTS if d in work]
    if len(depts) > 1:
        return {
            **out,
            "action": "clarify",
            "answer": "当前演示一次只支持一个包含部门，请逐个查询或使用排除条件。",
        }
    if len(depts) == 1:
        patch["department"] = depts[0]

    terms = re.findall(r"(?:net(\d+)|(\d+)\s*天|(预付))", work)
    if terms:
        a, b, c = terms[0]
        code = "PREPAID" if c else "NET" + (a or b)
        if code not in ("NET30", "NET60", "PREPAID"):
            return {
                **out,
                "action": "clarify",
                "answer": "当前只支持 30 天账期、60 天账期和预付款，请确认具体付款条件。",
            }
        patch["terms"] = code

    for match in re.finditer(
        r"(不低于|不少于|不超过|不高于|超过|大于|高于|低于|小于|>=|<=|>|<)?\s*(\d+(?:\.\d+)?)\s*(万|亿)?元?(以上|以内|以下)?",
        work,
    ):
        op, num, unit, post = match.groups()
        op = op or post
        if not op:
            continue
        value = Decimal(num) * {None: 100, "万": 1000000, "亿": 10000000000}[unit]
        if value != int(value):
            return {
                **out,
                "action": "clarify",
                "answer": "金额精度超出当前支持范围，请使用元或万元。",
            }
        if op in ("不低于", "不少于", "超过", "大于", "高于", ">=", ">", "以上"):
            patch["min_cents"] = int(value) + int(op in ("超过", "大于", "高于", ">"))
        else:
            patch["max_cents"] = int(value) - int(op in ("低于", "小于", "<"))
    if any(key in patch for key in ("min_cents", "max_cents")):
        out["replace"] = bool(re.search("改为|改成|换成|替换", work))

    if "导出" in t:
        out["action"] = "export"
    elif patch or clear:
        out["action"] = "filter_query"
    elif count_word:
        return {
            **out,
            "action": "aggregate",
            "metric": "count",
            "scope": "both" if state.get("result_id") else "database",
        }
    elif re.search("付款状态|客户|到期|已付|未付|或者|不是", t):
        return {
            **out,
            "action": "clarify",
            "answer": "当前演示仅支持按签订年份、账期、金额和部门筛选，请调整查询条件。",
        }
    else:
        return {
            **out,
            "action": "clarify",
            "answer": "请说明想按哪些条件筛选，或想统计当前结果还是数据库全量。",
        }

    out["clear"] = list(dict.fromkeys(clear))
    return out


def reconcile(delta, text, state=None):
    """用确定性规则校对在线模型输出，避免算术、范围与字面语义漂移。"""
    rule = parse(text, state)
    out = copy.deepcopy(delta)
    if rule["action"] == "clarify":
        return out

    if rule["action"] in ("aggregate", "refuse", "reset", "explain"):
        out["action"] = rule["action"]
        out["metric"] = rule.get("metric")
        out["scope"] = rule.get("scope")
        if rule["action"] == "aggregate":
            gb = rule.get("group_by") or delta.get("group_by")
            if gb:
                out["group_by"] = gb
            else:
                out.pop("group_by", None)
        else:
            out.pop("group_by", None)
        out["patch"] = {}
        out["clear"] = []
        out["replace"] = False
        out["append"] = False
        if rule["action"] == "explain":
            out["answer"] = (
                out.get("answer") or rule.get("answer", "")
                if delta.get("action") == "explain"
                else rule.get("answer", "")
            )
        elif rule.get("answer"):
            out["answer"] = rule["answer"]
        else:
            out["answer"] = out.get("answer", "") if rule["action"] == "explain" else ""
        return out

    if rule["action"] in ("filter_query", "export"):
        out["action"] = rule["action"]
        patch = dict(out.get("patch") or {})
        clear = list(rule["clear"])
        for key in _affected(clear):
            patch.pop(key, None)
        if not re.search(r"金额|价款|总额|万|亿|元|块", text):
            patch.pop("min_cents", None)
            patch.pop("max_cents", None)
        patch.update(rule["patch"])

        explicit_amount_clear = bool(
            {"min_cents", "max_cents"}.intersection(rule["clear"])
        )
        if not explicit_amount_clear:
            clear = [x for x in clear if x not in ("min_cents", "max_cents")]
        if {"min_cents", "max_cents"}.intersection(rule["patch"]):
            out["replace"] = bool(rule["replace"])
        if "years" in rule["patch"]:
            out["append"] = bool(rule["append"])
        if "years" in clear:
            patch.pop("years", None)
            patch.pop("exclude_years", None)
        if "department" in clear:
            patch.pop("department", None)
            patch.pop("exclude_departments", None)
        if "terms" in clear:
            patch.pop("terms", None)

        out["patch"] = patch
        out["clear"] = list(dict.fromkeys(clear))
        has_amount_patch = bool({"min_cents", "max_cents"}.intersection(patch))
        if not has_amount_patch and not explicit_amount_clear:
            out["replace"] = False
        if "years" not in patch:
            out["append"] = False
        return out
    return out


def merge(current, task):
    result = dict(current)
    for key in _affected(task.get("clear") or []):
        result.pop(key, None)

    patch = task.get("patch") or {}
    if task.get("replace") and {"min_cents", "max_cents"}.intersection(patch):
        result.pop("min_cents", None)
        result.pop("max_cents", None)

    if "years" in patch:
        values = sorted(set(patch["years"]))
        if task.get("append"):
            values = sorted(set(result.get("years", [])) | set(values))
        if "exclude_years" in result:
            remaining_excl = [x for x in result["exclude_years"] if x not in values]
            if remaining_excl:
                result["exclude_years"] = remaining_excl
            else:
                result.pop("exclude_years", None)
        if values:
            result["years"] = values
        else:
            result.pop("years", None)

    if "exclude_years" in patch:
        excluded = sorted(
            set(result.get("exclude_years", [])) | set(patch["exclude_years"])
        )
        result["exclude_years"] = excluded
        if "years" in result:
            kept = [x for x in result["years"] if x not in excluded]
            if kept:
                result["years"] = kept
            else:
                result.pop("years", None)

    if "department" in patch:
        result["department"] = patch["department"]
        if "exclude_departments" in result:
            remaining_excl = [
                x for x in result["exclude_departments"] if x != patch["department"]
            ]
            if remaining_excl:
                result["exclude_departments"] = remaining_excl
            else:
                result.pop("exclude_departments", None)
    if "exclude_departments" in patch:
        excluded = list(
            dict.fromkeys(
                result.get("exclude_departments", []) + patch["exclude_departments"]
            )
        )
        result["exclude_departments"] = excluded
        if result.get("department") in excluded:
            result.pop("department", None)

    if "terms" in patch:
        result["terms"] = patch["terms"]

    for key in ("min_cents", "max_cents"):
        if key in patch:
            value = patch[key]
            if not 0 <= value < 10**16:
                raise ValueError("金额超出范围")
            if key in result:
                value = (
                    min(result[key], value)
                    if key == "max_cents"
                    else max(result[key], value)
                )
            result[key] = value
    return result
