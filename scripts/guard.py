"""Local audit and one-shot claims. This module makes no network requests."""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from plan import compile_plan, compact, digest, parse_time, require

ACTIONS = ("claim-create", "record-created", "claim-sale", "record-sale")
NEXT = ("CREATE_UNKNOWN", "CREATED", "SALE_UNKNOWN", "ON_SALE")
HEX = re.compile("[0-9a-f]{64}")


def required_text(obj, key):
    val = obj.get(key)
    require(isinstance(val, str) and val.strip(), f"缺少 {key}")
    return val


def current_plan(data, book, images, catalog):
    plan = data["plan"]
    require(digest(plan) == data["fingerprint"], "预检文件已改变")
    rebuilt = compile_plan(book=book, images=images, catalog=catalog, shop=plan["shop"],
                           series=plan["series"], stock=plan["stock"], sheet=plan["sheet"],
                           boundary=plan["primary_through"], mode=plan["mode"])
    require(digest(rebuilt) == data["fingerprint"], "表格、快照或图片已变化，需要重新预检")
    require(not plan["preview_only"], "演示或无快照计划不能进入发布流程")
    return plan


def age_seconds(stamp):
    return (datetime.now(timezone.utc) - parse_time(stamp)).total_seconds()


def match(plan, stage, ev, action):
    """Compare evidence from a trusted API or visible console with every planned SKU."""
    require(action in ACTIONS, "未知操作")
    selected = [g for g in plan["groups"] if g["stage"] == stage]
    require(len(selected) == 1, "该学段没有可提交的规格")
    group = selected[0]
    require(ev["shop"] == plan["shop"] and ev["stage"] == stage and ev["title"] == group["title"],
            "店铺、学段或标题不一致")
    require(-60 <= age_seconds(ev["observed_at"]) <= 900, "请重新回读当前商品或草稿")
    for key in ("category", "shipping", "delivery"):
        required_text(ev, key)
    require(ev.get("warnings") == [], "平台有警告或尚未核查")
    creating = action == "claim-create"
    if creating:
        require(-60 <= age_seconds(plan["captured_at"]) <= 1800, "请刷新全店快照并重新预检")
        require(ev.get("duplicate_check") == "CLEAR" and not ev.get("item_id"), "需实时查重且不得已有商品 ID")
    else:
        required_text(ev, "item_id")
        require(ev.get("unique_match") is True, "请核对商品唯一性")
    if action in ("claim-sale", "record-sale"):
        require(ev.get("audit") == "APPROVED", "千帆尚未明确审核通过")
    got = ev["skus"]
    require(isinstance(got, list) and len(got) == len(group["skus"]), "规格数不符")
    by_label = {r["label"]:r for r in got}
    require(set(by_label) == {r["label"] for r in group["skus"]}, "规格缺失、重名或错配")
    stable, ids = [], {}
    for r in group["skus"]:
        s = by_label[r["label"]]
        for k in ("stock", "price_fen", "original_fen"):
            require(type(s[k]) is int and s[k] == r[k], f"源表第 {r['row']} 行 {k} 不符")
        remote = s["image_sha256"]
        require(isinstance(remote, str) and HEX.fullmatch(remote), "缺少图像字节哈希")
        if remote != r["image"]["sha256"]:
            require(s.get("pixels") == r["image"]["pixels"] and s.get("size") == r["image"]["size"]
                    and s.get("color_verified") is True, "平台回图与源图不一致")
        if not creating:
            ids[r["label"]] = required_text(s, "sku_id")
            require(s.get("buyable") is (action == "record-sale"), "规格可售状态不符合本步骤")
        stable.append([s["label"], s["stock"], s["price_fen"], s["original_fen"], remote])
    require(len(set(ids.values())) == len(ids), "SKU ID 重复")
    if action == "record-sale":
        require(ev.get("listed") is True, "缺少售卖中列表回读")
    if action == "claim-sale":
        require(ev.get("listed") is False, "商品已在售或状态不明")
    request_hash = required_text(ev, "request_hash")
    require(HEX.fullmatch(request_hash), "缺少核准的请求或草稿摘要")
    binding = digest([plan["shop"], stage, group["title"], request_hash, ev["category"], ev["shipping"], ev["delivery"], stable])
    return binding, ids


def advance(state, plan, stage, ev, action, approved, approved_request=None):
    fp = digest(plan)
    require(not plan["preview_only"], "演示数据不可发布")
    if action.startswith("claim-"):
        require(approved == fp, "请核对并指定本次授权的计划指纹")
        require(approved_request == ev.get("request_hash"), "待操作请求与核准请求不符")
    binding, ids = match(plan, stage, ev, action)
    key = digest([compact(plan["shop"]), compact(plan["series"]), stage])
    ix = ACTIONS.index(action)
    dbfile = Path(state).expanduser()
    dbfile.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    require(not dbfile.is_symlink(), "请使用普通本地数据库")
    with closing(sqlite3.connect(dbfile, timeout=10, isolation_level=None)) as c:
        c.execute("PRAGMA synchronous=FULL")
        c.execute("""CREATE TABLE IF NOT EXISTS events(
          seq INTEGER PRIMARY KEY, task TEXT NOT NULL, action TEXT NOT NULL,
          status TEXT NOT NULL, fingerprint TEXT NOT NULL, binding TEXT NOT NULL,
          item TEXT, sku_map TEXT NOT NULL, evidence TEXT NOT NULL, observed TEXT NOT NULL,
          recorded TEXT NOT NULL, UNIQUE(task,action))""")
        c.execute("BEGIN IMMEDIATE")
        try:
            prior = c.execute("SELECT status,fingerprint,binding,item,sku_map,observed FROM events WHERE task=? ORDER BY seq DESC LIMIT 1", (key,)).fetchone()
            if ix == 0:
                require(prior is None, "同店同系列学段已有操作，先对账，禁止重复创建")
            else:
                require(prior is not None and prior[0] == NEXT[ix-1], "状态顺序不符或已经执行，请核对原操作")
                require(prior[1:3] == (fp, binding), "输入版本或平台回读已改变")
                require(parse_time(ev["observed_at"]) >= parse_time(prior[5]), "回读时间倒退")
                if ix >= 2:
                    require(prior[3] == ev["item_id"] and json.loads(prior[4]) == ids, "商品或规格 ID 发生变化")
            if ix == 1:
                used = c.execute("SELECT 1 FROM events WHERE item=? AND task<>?", (ev["item_id"],key)).fetchone()
                require(not used, "该商品 ID 已绑定其他任务")
            c.execute("INSERT INTO events VALUES(NULL,?,?,?,?,?,?,?,?,?,?)", (
                key, action, NEXT[ix], fp, binding, ev.get("item_id"), json.dumps(ids, sort_keys=True),
                digest(ev), ev["observed_at"], datetime.now(timezone.utc).isoformat()))
            c.commit()
        except Exception:
            c.rollback()
            raise
    return {"status":NEXT[ix], "stage":stage, "item_id":ev.get("item_id"), "fingerprint":fp}


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=ACTIONS)
    for name in ("plan", "book", "images", "catalog", "evidence", "stage"):
        p.add_argument("--"+name, required=True)
    p.add_argument("--state", default=str(Path.home()/".local"/"state"/"qianfan-book-bundles"/"events.sqlite3"))
    p.add_argument("--approve")
    p.add_argument("--approve-request")
    args = p.parse_args()
    plan = current_plan(json.loads(Path(args.plan).read_bytes()), args.book, args.images, args.catalog)
    ev = json.loads(Path(args.evidence).read_bytes())
    print(json.dumps(advance(args.state,plan,args.stage,ev,args.action,args.approve,args.approve_request),ensure_ascii=False))


if __name__ == "__main__":
    main()
