"""Prepare an unsigned product.createItemAndSku body from verified merchant facts."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from guard import current_plan, required_text, match
from plan import digest, require


def compose(plan, stage, facts):
    require(facts.get("shop") == plan["shop"] and facts.get("stage") == stage, "店铺或学段有误")
    require(facts.get("fingerprint") == digest(plan), "商家资料对应其他计划")
    require(facts.get("rules_verified") is True, "尚未核对本店类目规则和物流")
    group, = [g for g in plan["groups"] if g["stage"] == stage]
    rows = group["skus"]
    article = required_text(facts, "articleNo")
    require(article in {i for r in rows for i in r["isbns"]}, "代表书号不属于这组教材")
    attrs = facts["attributes"]
    require(isinstance(attrs, list) and attrs and
            all(isinstance(a, dict) and a.get("propertyId") and a.get("name") for a in attrs),
            "需要核准的类目属性")
    require([a.get("value") for a in attrs if a["name"] in ("ISBN编号","ISBN","ISBN号")] == [article],
            "属性书号与代表书号不一致")
    require(len({a["propertyId"] for a in attrs}) == len(attrs) and
            set(facts["required_properties"]) <= {a["propertyId"] for a in attrs}, "缺少必填属性或属性重复")
    var = facts["variant"]
    require(set(var) == {"id","name"} and all(isinstance(x,str) and x for x in var.values()), "规格类型不完整")
    for key in ("categoryId","shippingTemplateId","logisticsPlanId","description"):
        required_text(facts, key)
    require(len(facts["description"]) <= 500, "请缩短说明")
    require(type(facts["deliveryMode"]) is int and type(facts["freeReturn"]) is int
            and facts["enableStepPresale"] is False, "只支持现货，需核实配送及售后")
    require(type(facts["deliveryTime"]["type"]) is int and
            required_text(facts["deliveryTime"], "time").isdigit(), "发货时间未核实")
    materials, hero = facts["materials"], facts["hero"]
    require(set(materials) == {r["image"]["file"] for r in rows}, "素材与规格不一一对应")
    require(isinstance(hero, list) and 1 <= len(hero) <= 10 and len(set(hero)) == len(hero)
            and set(hero) <= set(materials), "主图需在本组已核验图片中选取")
    links, skus, observed = {}, [], []
    for n, r in enumerate(rows, 1):
        filename = r["image"]["file"]
        f = materials[filename]
        require(f["source_sha256"] == r["image"]["sha256"] and f["shop"] == plan["shop"]
                and f.get("verified") is True, "素材未核验或来自其他店铺")
        url = urlsplit(f["link"])
        require(url.scheme=="https" and url.hostname and url.hostname.endswith(".xiaohongshu.com")
                and not (url.username or url.password or url.query or url.fragment or url.port)
                and url.path.startswith(("/material_space/", "/arkgoods/")), "只接收已核验的千帆素材地址")
        links[filename] = f["link"]
        skus.append(dict(rowNumber=n, stock=r["stock"], originalPrice=r["original_fen"],
                         price=r["price_fen"], logisticsPlanId=facts["logisticsPlanId"],
                         deliveryTime=facts["deliveryTime"], specImage=f["link"],
                         variants=[dict(var, value=r["label"])]))
        observed.append(dict(label=r["label"], price_fen=r["price_fen"], original_fen=r["original_fen"],
                             stock=r["stock"], image_sha256=f["remote_sha256"],
                             pixels=f.get("pixels"), size=f.get("size"), color_verified=f.get("color_verified")))
    require(len(set(links.values()))==len(links), "多种规格共用同一素材")
    body = {k:facts[k] for k in ("articleNo", "categoryId", "shippingTemplateId", "deliveryMode",
                                "enableStepPresale", "freeReturn", "description", "attributes")}
    body.update(name=group["title"], variantIds=[var["id"]], createSkuList=skus,
                images=[{"link":links[f]} for f in hero],
                imageDescriptions=[{"link":link} for link in links.values()])
    evidence = dict(shop=plan["shop"], stage=stage, title=group["title"], category=facts["categoryId"],
                    shipping=facts["shippingTemplateId"], delivery=facts["logisticsPlanId"],
                    observed_at=facts["observed_at"], warnings=facts["warnings"], skus=observed,
                    duplicate_check=facts["duplicate_check"], request_hash=digest(body))
    match(plan, stage, evidence, "claim-create")
    return body, evidence


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("plan","book","images","catalog","facts","stage","out"):
        p.add_argument("--"+key, required=True)
    args = p.parse_args()
    plan = current_plan(json.loads(Path(args.plan).read_bytes()),args.book,args.images,args.catalog)
    body, evidence = compose(plan,args.stage,json.loads(Path(args.facts).read_bytes()))
    out = Path(args.out)
    out.mkdir(mode=0o700,parents=True,exist_ok=False)
    for name, data in (("request.json",body),("draft-readback.json",evidence)):
        (out/name).write_text(json.dumps(data,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(args.stage,len(body["createSkuList"]),digest(body))


if __name__ == "__main__":
    main()
