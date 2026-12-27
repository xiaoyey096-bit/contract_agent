from random import Random

from sqlalchemy import text

from app.db import engine

schema = """
create extension if not exists vector;
create table if not exists contracts(id int primary key,code text unique,name text,year int,terms text,department text,amount_cents bigint);
create table if not exists metadata(code text primary key,kind text,description text,aliases text[],embedding vector(1024),indexed text);
create table if not exists sessions(sid text primary key,version int default 1,state jsonb,title text default '',created_at timestamptz default now(),updated_at timestamptz default now());
create table if not exists messages(sid text references sessions,v int,question text,reply text,created_at timestamptz default now(),primary key(sid,v));
create table if not exists snapshots(id text primary key,sid text references sessions,ids int[],expires timestamptz default now()+interval '30 minutes');
create table if not exists downloads(id text primary key,sid text references sessions, snapshot text references snapshots, ext text);
alter table sessions add column if not exists title text default '';
alter table sessions add column if not exists created_at timestamptz default now();
alter table sessions add column if not exists updated_at timestamptz default now();
alter table messages add column if not exists created_at timestamptz default now();
"""


def knowledge():
    for key, desc in dict(
        year="签订年份 合同年份 签约年份 年份",
        terms="付款条件 账期 结算周期 付款期限",
        department="所属部门 部门 销售部 采购部 技术部 财务部",
        amount_cents="合同金额 金额 总额 价款",
        code="合同编号 编号",
        name="合同名称 标题",
    ).items():
        yield key, "field", desc.split()[0], desc.split()
    for domain in [
        "客户",
        "供应商",
        "发票",
        "付款计划",
        "履约",
        "验收",
        "交付",
        "审批",
        "项目",
        "采购订单",
        "变更",
        "归档",
        "质保",
        "结算",
    ]:
        for item in [
            "编号",
            "名称",
            "类别",
            "状态",
            "地区",
            "负责人",
            "联系人",
            "联系电话",
            "通知方式",
            "登记日期",
            "修改日期",
            "生效日期",
            "截止日期",
            "备注",
            "来源",
            "分类标签",
            "版本",
            "创建人",
            "地址",
            "附件",
            "摘要",
        ]:
            yield (
                domain + item,
                "field",
                domain + item + "（仅供检索）",
                [domain + item, domain + "的" + item],
            )
    for i, (alias, desc) in enumerate(
        [
            ("年份", "未指定日期时按合同签订年份筛选。"),
            (
                "账期 付款条件",
                "NET30、NET60 分别为约定起算日起30、60天付款，PREPAID 为预付款。",
            ),
            ("金额", "人民币按分保存，1万元等于1000000分。"),
            ("付款状态", "付款状态表示是否实际付款，不等于约定账期。"),
        ]
    ):
        yield f"r{i}", "rule", desc, alias.split()
    for domain in [
        "发票",
        "履约",
        "验收",
        "客户",
        "项目",
        "审批",
        "变更",
        "归档",
        "质保",
        "结算",
        "交付",
        "供应商",
    ]:
        for rule in [
            "编号不可重复",
            "名称不能为空",
            "状态按最新记录展示",
            "地区按登记口径统计",
            "负责人变更须留痕",
            "日期使用北京时间",
            "附件不参与统计",
            "联系方式默认脱敏",
        ]:
            yield domain + rule, "rule", domain + rule, [domain, domain + rule[:2]]


def seed():
    rng = Random(42)
    with engine.begin() as c:
        for sql in schema.strip(";\n").split(";"):
            c.execute(text(sql))
        records = []
        for i in range(1, 1001):
            year, terms, dept = (
                (2025, "NET30", "销售部")
                if i <= 30
                else (
                    rng.randint(2022, 2026),
                    rng.choice(["NET30", "NET60", "PREPAID"]),
                    rng.choice(["销售部", "采购部", "技术部", "财务部"]),
                )
            )
            records.append(
                dict(
                    i=i,
                    code=f"HT-{year}-{i:04}",
                    name=rng.choice(
                        ["云服务", "技术支持", "设备采购", "软件许可", "维护服务"]
                    )
                    + f"合同 {i:04}",
                    year=year,
                    terms=terms,
                    dept=dept,
                    amt=rng.randint(10000001 if i <= 30 else 10000, 60000000),
                )
            )
        c.execute(
            text(
                "insert into contracts values(:i,:code,:name,:year,:terms,:dept,:amt) on conflict do nothing"
            ),
            records,
        )
        c.execute(
            text(
                """insert into metadata(code,kind,description,aliases) values(:code,:kind,:desc,:aliases) on conflict(code) do update set description=excluded.description, aliases=excluded.aliases"""
            ),
            [dict(code=k, kind=t, desc=d, aliases=a) for k, t, d, a in knowledge()],
        )


if __name__ == "__main__":
    seed()
