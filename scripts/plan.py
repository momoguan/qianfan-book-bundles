"""Compile one price list into reviewable, deterministic Qianfan SKU groups."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from zipfile import ZipFile

from openpyxl import load_workbook
from openpyxl.xml import DEFUSEDXML
from PIL import Image

SUBJECTS = ("语文", "数学", "英语")
NUM = "一二三四五六七八九"
SCHOOL = ("小学", "初中")
TERMS = ("上册", "下册", "第一学期", "第二学期")
MODES = ("mixed", "singles", "sets")
HEADER = ("类别", "书号", "书名", "定价", "销售价格")
RESTRICT = re.compile(r"限价|包销|暂缓|暂不销售|停售|停销|禁售|禁止销售|不予上架")
GRADE = re.compile(r"([一二三四五六七八九1-9])年级(第一学期|第二学期|上册|下册)")
SET = "套装"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(obj):
    return sha(json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode())


def text(x):
    return "" if x is None else str(x).strip()


def compact(s):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", s)).casefold()


def isbn13(v):
    s = re.sub(r"[\s-]", "", text(v))
    if not re.fullmatch(r"97[89][0-9]{10}", s):
        return None
    return s if sum(int(n) * (3 if k % 2 else 1) for k, n in enumerate(s)) % 10 == 0 else None


def cents(v):
    s = text(v)
    if not re.fullmatch(r"\d{1,8}(\.\d{1,2}0*)?", s):
        return None
    try:
        n = Decimal(s) * 100
    except InvalidOperation:
        return None
    return int(n) if n > 0 else None


def parse_time(s):
    require(isinstance(s, str), "缺少店铺快照时间")
    t = datetime.fromisoformat(s.replace("Z", "+00:00"))
    require(t.tzinfo is not None, "店铺快照时间需要时区")
    return t


def catalog_data(path, shop):
    if path is None:
        return None
    data = json.loads(Path(path).read_bytes())
    require(data.get("shop") == shop and data.get("complete") is True, "店铺不符或快照不完整")
    parse_time(data.get("captured_at"))
    items = data.get("items")
    require(isinstance(items, list), "需要完整商品列表")
    ids = set()
    for item in items:
        for k in ("item_id", "title"):
            require(isinstance(item.get(k), str) and item[k].strip(), "缺少商品编号或名称")
        require(item["item_id"] not in ids, "商品快照中有重复商品 ID")
        ids.add(item["item_id"])
        for k in ("isbns", "sku_labels"):
            require(isinstance(item.get(k), list) and
                    all(isinstance(x, str) and x.strip() for x in item[k]), "缺少明确的书号或规格清单")
        require(all(isbn13(s) == s for s in item["isbns"]), "快照中有无效 ISBN")
    return data


def read_rows(path, sheet):
    require(path.suffix.lower() == ".xlsx" and DEFUSEDXML, "请使用 .xlsx 并安装 defusedxml")
    with ZipFile(path) as z:
        parts = z.infolist()
        require(len(parts) < 5000 and sum(p.file_size for p in parts) <= 100_000_000,
                "工作簿解压后过大，请只保留销售价格表")
        require(not any(p.filename.lower().endswith("vbaproject.bin") for p in parts), "不读取含宏工作簿")
    wb = load_workbook(path, data_only=True, keep_links=False)
    try:
        require(sheet in wb.sheetnames if sheet else len(wb.sheetnames) == 1, "请用 --sheet 指定工作表")
        ws = wb[sheet] if sheet else wb.worksheets[0]
        require(ws.max_row <= 10000 and ws.max_column <= 64, "请先提取价格表")
        merged = {}
        for area in ws.merged_cells.ranges:
            if area.min_col == area.max_col == 1:
                for i in range(area.min_row, area.max_row + 1):
                    merged[i] = ws.cell(area.min_row, 1).value
        rows = list(ws.values)
        headers = [j for j, r in enumerate(rows[:20]) if tuple(map(text, r[:5])) == HEADER]
        require(len(headers) == 1, "前 20 行应有唯一表头　" + " / ".join(HEADER))
        data = []
        for n, values in enumerate(rows[headers[0]+1:], headers[0]+2):
            if not any(text(v) for v in values):
                continue
            cells = (merged.get(n, values[0]), *values[1:])
            data.append((n, cells, bool(ws.row_dimensions[n].hidden) or ws.sheet_state != "visible"))
        require(data, "空表")
        return ws.title, data
    finally:
        wb.close()


def image_info(root, stem):
    options = [f for f in root.iterdir() if f.stem == stem
               and f.suffix.lower() in (".jpg", ".jpeg", ".png")]
    if len(options) != 1:
        return None, "缺少规格图" if not options else "同名规格图不唯一"
    f = options[0]
    if f.is_symlink() or not f.is_file() or f.resolve().parent != root:
        return None, "规格图路径越界或不是普通文件"
    if not 0 < f.stat().st_size <= 3 * 1024 * 1024:
        return None, "图片为空或大于 3 MiB"
    try:
        raw = f.read_bytes()
        from io import BytesIO
        with Image.open(BytesIO(raw)) as im:
            if not (im.format in {"JPEG", "PNG"} and im.width == im.height
                    and 800 <= im.width <= 4096 and getattr(im, "n_frames", 1) == 1
                    and im.getexif().get(274, 1) == 1):
                return None, "需要 800 至 4096 像素正方形静态 JPEG 或 PNG，方向正常"
            im.load()
            pixels = sha(im.convert("RGBA").tobytes())
            return dict(file=f.name, sha256=sha(raw), pixels=pixels, size=im.width), None
    except (OSError, ValueError, Image.DecompressionBombError):
        return None, "图片无法解码"


def parse(n, cells, hidden, boundary, series):
    kind, number, title, face, sale, *extra = cells
    kind, title = text(kind), text(title)
    raw = "".join(map(text, cells))
    short = compact(title)
    errors = []
    if hidden:
        errors.append("隐藏行或工作表")
    if RESTRICT.search(re.sub(r"\s+", "", raw)):
        errors.append("销售限制")
    group = kind in {"组合", "套装", "三本套装"}
    matches = GRADE.findall(short)
    grade, term = (None, None)
    if len(matches) == 1:
        g, t = matches[0]
        grade = NUM.index(g) + 1 if g in NUM else int(g)
        term = 1 if t in (TERMS[0], TERMS[2]) else 2
    else:
        errors.append("年级或学期不明确")
    subjects = [s for s in SUBJECTS if s in short]
    if group:
        subject = SET
        if not re.fullmatch(r"[一二三四五六七八九1-9]年级(第一学期|第二学期|上册|下册)(语数英|语文数学英语)(三本套装|套装)?", short):
            errors.append("套装必须明确包含语文、数学、英语")
    else:
        subject = subjects[0] if len(subjects) == 1 else ""
        if not subject or compact(series) not in short or "套装" in short or "语数英" in short:
            errors.append("学科或系列不匹配")
    stage = ("小学" if grade <= boundary else "初中") if grade else ""
    if not group and (not kind.startswith(stage) or not stage):
        errors.append("学段不匹配或缺少类别")
    code = isbn13(number) if not group else None
    if not group and code is None:
        errors.append("书号缺失或校验失败")
    price, original = cents(sale), cents(face)
    if original is None:
        errors.append("定价缺失或无效")
    if price is None or (original and price > original):
        errors.append("售价缺失、为零、精度异常或高于定价")
    if extra and type(extra[0]) in (int, float) and cents(extra[0]) != price:
        errors.append("F 列复核价不一致")
    label = (NUM[grade-1]+"年级"+TERMS[term-1]+" "+("语数英三本套装" if group else subject+"单本")) if grade else title
    return dict(row=n, stage=stage, grade=grade, term=term, subject=subject, title=title,
                label=label, isbns=[code] if code else [], original_fen=original, price_fen=price,
                issues=errors, existing=[], image=None)


def stock_title(s):
    return sum(1 if c.isascii() else 2 for c in s)


def compile_plan(book, images, shop, series, stock, catalog=None, sheet=None, boundary=5, mode="mixed"):
    book, images = Path(book), Path(images).resolve()
    require(images.is_dir() and book.is_file(), "缺少工作簿或规格图目录")
    require(type(stock) is int and 0 < stock <= 999999 and mode in MODES and boundary in (5, 6), "库存或分组参数无效")
    require(all(isinstance(x, str) and x.strip() == x and compact(x) and not re.search(r"[\x00-\x1f<>]", x)
                for x in (shop, series)), "店铺或系列名称无效")
    source = sha(book.read_bytes())
    selected, entries = read_rows(book, sheet)
    require(source == sha(book.read_bytes()), "读取时工作簿已变化")
    inv = catalog_data(catalog, shop)
    rows = [parse(i, r, h, boundary, series) for i, r, h in entries]
    slots = defaultdict(list)
    for r in rows:
        slots[r["grade"], r["term"], r["subject"]].append(r)
    counts = Counter(i for r in rows for i in r["isbns"])
    for rr in slots.values():
        for r in rr:
            if len(rr) > 1:
                r["issues"].append("同学期同规格重复或版次冲突")
            if any(counts[i] != 1 for i in r["isbns"]):
                r["issues"].append("同一书号对应多行")
    for r in rows:
        if r["subject"] != SET:
            continue
        members = [slots[r["grade"], r["term"], s] for s in SUBJECTS]
        if not all(len(a) == 1 and not a[0]["issues"] for a in members):
            r["issues"].append("三科组成不完整或成员有冲突")
            continue
        r["isbns"] = [a[0]["isbns"][0] for a in members]
        if sum(a[0]["original_fen"] for a in members) != r["original_fen"]:
            r["issues"].append("套装定价与三本合计不符")
    for r in rows:
        r["stock"] = stock
        if r["grade"] and r["subject"]:
            stem = f"{r['subject']}{r['grade']}{r['term']}"
            r["image"], problem = image_info(images, stem)
            if problem:
                r["issues"].append(problem)
        if (mode == "sets" and r["subject"] != SET) or (mode == "singles" and r["subject"] == SET):
            r["issues"].append("不在本次上架范围")
    pixels = Counter(r["image"]["pixels"] for r in rows if r["image"])
    for r in rows:
        if r["image"] and pixels[r["image"]["pixels"]] > 1:
            r["issues"].append("不同规格使用相同画面")
    groups = []
    for stage in SCHOOL:
        candidates = [r for r in rows if r["stage"] == stage]
        for item in inv["items"] if inv else []:
            title = compact(item["title"])
            sku_titles = {compact(label) for label in item["sku_labels"]}
            related = compact(series) in title
            same_group = related and (stage in title or (item["sku_labels"] and not any(k in title for k in SCHOOL)))
            for r in candidates:
                same_code = bool(set(r["isbns"]) & set(item["isbns"]))
                full_set = r["subject"] == SET and len(r["isbns"]) == 3 and set(r["isbns"]) <= set(item["isbns"])
                sku_match = compact(r["title"]) in sku_titles or (related and compact(r["label"]) in sku_titles)
                if (same_group or full_set or sku_match or (same_code and r["subject"] != SET)
                        or (related and compact(r["title"]) == title)):
                    r["existing"].append(item["item_id"])
        for r in candidates:
            if r["existing"]:
                r["issues"].append("店内同书或同组已有记录，请核对原链接")
        ok = sorted([r for r in candidates if not r["issues"]],
                    key=lambda r: (r["grade"], r["term"], (*SUBJECTS, SET).index(r["subject"])))
        if not ok:
            continue
        kinds = {r["subject"] == SET for r in ok}
        suffix = "语数英单本或三本套装可选" if len(kinds) == 2 else (
            "语数英三本套装" if True in kinds else "单本科目可选")
        name = f"{stage}{series} {suffix}"
        require(16 <= stock_title(name) <= 60, "请调整真实系列名，标题需 16 至 60 个加权字符")
        groups.append(dict(stage=stage, title=name, skus=ok))
    return dict(format_version=1, shop=shop, series=series, sheet=selected, workbook_sha256=source,
                stock=stock, primary_through=boundary, mode=mode, catalog_sha256=digest(inv) if inv else None,
                captured_at=inv["captured_at"] if inv else None, preview_only=not inv or shop=="demo-shop" or series=="示例卷",
                groups=groups, excluded=[r for r in rows if r["issues"]])


def safe_cell(x):
    s = text(x)
    return "'" + s if s.startswith(("=", "+", "-", "@")) else s


def write_plan(plan, out):
    out = Path(out)
    out.mkdir(mode=0o700, parents=True, exist_ok=False)
    fingerprint = digest(plan)
    (out/"plan.json").write_text(json.dumps({"fingerprint":fingerprint, "plan":plan}, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    ready = [r for g in plan["groups"] for r in g["skus"]]
    with (out/"review.csv").open("w", encoding="utf-8-sig", newline="") as fd:
        w = csv.writer(fd)
        w.writerow(["源表行","学段","规格","售价（元）","库存","ISBN","图片","状态或原因","原商品ID"])
        for r in sorted(ready + plan["excluded"], key=lambda x:x["row"]):
            price = r["price_fen"]
            status = "；".join(r["issues"]) or ("仅预览" if plan["preview_only"] else "待核验")
            w.writerow(map(safe_cell,[r["row"],r["stage"],r["label"],f"{price/100:.2f}" if price else "",
                r["stock"] if not r["issues"] else "", " / ".join(r["isbns"]),
                (r["image"] or {}).get("file",""),status, " / ".join(r["existing"])]))
    return {"fingerprint":fingerprint, "preview_only":plan["preview_only"],
            "groups":{g["stage"]:len(g["skus"]) for g in plan["groups"]},
            "excluded":len(plan["excluded"])}


def options(p):
    for key in ("book","images","series","shop"):
        p.add_argument("--"+key, required=True)
    p.add_argument("--stock", required=True, type=int)
    p.add_argument("--sheet")
    p.add_argument("--catalog")
    p.add_argument("--mode", choices=MODES, default="mixed")
    p.add_argument("--primary-through", type=int, choices=(5,6), default=5, dest="boundary")


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    options(parser)
    parser.add_argument("--out", required=True)
    args = vars(parser.parse_args())
    out = args.pop("out")
    print(json.dumps(write_plan(compile_plan(**args),out), ensure_ascii=False))


if __name__ == "__main__":
    main()
