import re
from datetime import date
from decimal import Decimal


def parse(t):
    t = t.strip().lower()
    p = {}
    remove = []
    out = dict(
        intent="query", patch=p, remove=remove, replace=False, append=False, answer=""
    )
    if re.search("清空|重置|重新开始", t):
        return dict(out, intent="reset")
    if re.search("什么意思|是什么|区别|解释|含义", t):
        return dict(
            out,
            intent="explain",
            answer="付款条件约定何时付款，例如 NET30 表示约定起算日起 30 天内付款；付款状态表示是否实际付款。"
            if re.search("付款|账期|net", t)
            else "",
        )
    if "导出" in t:
        out["intent"] = "export"
    elif re.search("总金额|总额|多少|统计|合计", t):
        out["intent"] = "count"
    for word, keys in [
        ("年份", ["years"]),
        ("部门", ["department"]),
        ("金额", ["min_cents", "max_cents"]),
        ("付款条件|账期", ["terms"]),
    ]:
        if re.search(f"(不限制|取消|去掉|删除|不限)(合同)?({word})", t):
            remove.extend(keys)
    years = [int(x) for x in re.findall(r"(?<!\d)(20\d\d)年", t)]
    for word, offset in [("去年", -1), ("今年", 0), ("前年", -2)]:
        if word in t:
            years.append(date.today().year + offset)
    if years:
        p["years"] = sorted(set(years))
        out["append"] = bool(re.search("也要|加上|追加", t))
    depts = [d for d in ("销售部", "采购部", "技术部", "财务部") if d in t]
    if len(depts) == 1:
        p["department"] = depts[0]
    terms = re.findall(r"(?:net(\d+)|(\d+)\s*天|(预付))", t)
    if terms:
        a, b, c = terms[0]
        p["terms"] = "PREPAID" if c else "NET" + (a or b)
    for m in re.finditer(
        r"(不低于|不少于|不超过|不高于|超过|大于|高于|低于|小于|>=|<=|>|<)?\s*(\d+(?:\.\d+)?)\s*(万|亿)?元?(以上|以内|以下)?",
        t,
    ):
        op, num, unit, post = m.groups()
        op = op or post
        if not op:
            continue
        value = Decimal(num) * {None: 100, "万": 1000000, "亿": 10000000000}[unit]
        if value != int(value):
            return dict(out, intent="unknown")
        if op in ("不低于", "不少于", "超过", "大于", "高于", ">=", ">", "以上"):
            p["min_cents"] = int(value) + int(op in ("超过", "大于", "高于", ">"))
        else:
            p["max_cents"] = int(value) - int(op in ("低于", "小于", "<"))
        out["replace"] = bool(re.search("改为|改成|换成|替换", t))
    if (
        len(depts) > 1
        or len(terms) > 1
        or p.get("terms", "NET30") not in ("NET30", "NET60", "PREPAID")
        or re.search("付款状态|客户|到期|已付|未付|作废|或者|排除|不要|不是|不含", t)
    ):
        return dict(out, intent="unknown")
    if not p and not remove and out["intent"] == "query":
        out["intent"] = "unknown"
    return out


def reconcile(delta, text):
    rule = parse(text)
    if rule["intent"] not in ("query", "count", "export"):
        return delta
    for key in ("years", "terms", "department", "min_cents", "max_cents"):
        if key in rule["patch"]:
            delta["patch"][key] = rule["patch"][key]
    if any(key in rule["patch"] for key in ("min_cents", "max_cents")):
        delta["replace"] = rule["replace"]
    if "years" in rule["patch"]:
        delta["append"] = rule["append"]
    delta["remove"] = sorted(set(delta["remove"]) | set(rule["remove"]))
    return delta


def merge(current, delta):
    result = {k: v for k, v in current.items() if k not in delta["remove"]}
    if delta["replace"]:
        for key in ("min_cents", "max_cents"):
            result.pop(key, None)
    for k, v in delta["patch"].items():
        if k == "years" and delta["append"]:
            v = sorted(set(result.get(k, []) + v))
        if k in ("min_cents", "max_cents"):
            if not 0 <= v < 10**16:
                raise ValueError("金额超出范围")
            v = (min if k == "max_cents" else max)(v, result.get(k, v))
        result[k] = v
    return result
