#!/usr/bin/env python3
"""Generate a small, synthetic workbook/catalog/image bundle for testing.

Usage:
    python scripts/demo.py NEW_DIR

Only synthetic values are emitted.  No network, project data, or credentials are
read by this script.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from PIL import Image, ImageDraw, ImageFont


SUBJECTS = ("语文", "数学", "英语")
GRADES = ("一年级上册", "六年级下册")
CATEGORIES = ("小学示例卷", "初中示例卷")
SUBJECT_PRICES = {"语文": 12.5, "数学": 13.0, "英语": 11.5}


def isbn13(stem: int) -> str:
    """Return a valid ISBN-13 from a twelve-digit synthetic stem."""
    digits = [int(ch) for ch in f"{stem:012d}"]
    check = (10 - sum(d * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits)) % 10) % 10
    return "".join(map(str, digits)) + str(check)


def make_images(image_dir: Path) -> None:
    image_dir.mkdir(parents=True, exist_ok=True)
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 44)
        small_font = ImageFont.truetype("DejaVuSans.ttf", 23)
    except OSError:
        font = ImageFont.load_default(size=44)
        small_font = ImageFont.load_default(size=25)

    labels = (
        ("语文11.png", "CHINESE 11"),
        ("数学11.png", "MATH 11"),
        ("英语11.png", "ENGLISH 11"),
        ("套装11.png", "SET 11"),
        ("语文62.png", "CHINESE 62"),
        ("数学62.png", "MATH 62"),
        ("英语62.png", "ENGLISH 62"),
        ("套装62.png", "SET 62"),
    )
    colors = ((224, 240, 255), (238, 232, 255), (230, 248, 235), (255, 241, 214))
    for index, (filename, label) in enumerate(labels):
        image = Image.new("RGB", (800, 800), colors[index % len(colors)])
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((55, 55, 745, 745), radius=32, outline=(35, 55, 80), width=5)
        draw.text((400, 315), label, font=font, anchor="mm", fill=(25, 40, 65))
        draw.text((400, 405), "SAMPLE / NOT FOR SALE", font=small_font, anchor="mm", fill=(90, 100, 115))
        image.save(image_dir / filename, format="PNG")


def make_workbook(output_dir: Path) -> list[str]:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "价格表"
    sheet.merge_cells("A1:E1")
    sheet["A1"] = "示例书目价格表"
    sheet["A1"].font = Font(bold=True, size=15)
    sheet["A1"].alignment = Alignment(horizontal="center", vertical="center")
    headers = ("类别", "书号", "书名", "定价", "销售价格")
    for column, value in enumerate(headers, 1):
        cell = sheet.cell(row=2, column=column, value=value)
        cell.font = Font(bold=True)
        cell.fill = PatternFill("solid", fgColor="D9EAF7")
        cell.alignment = Alignment(horizontal="center")

    isbns: list[str] = []
    row = 3
    for category, grade in zip(CATEGORIES, GRADES):
        category_start = row
        for subject in SUBJECTS:
            stem = 978000000000 + len(isbns) + 1
            book_isbn = isbn13(stem)
            isbns.append(book_isbn)
            price = SUBJECT_PRICES[subject]
            sheet.cell(row=row, column=2, value=book_isbn)
            sheet.cell(row=row, column=3, value=f"{subject}示例卷（{grade}）")
            sheet.cell(row=row, column=4, value=price)
            sheet.cell(row=row, column=5, value=round(price * 0.8, 1))
            row += 1
        sheet.merge_cells(start_row=category_start, start_column=1, end_row=row - 1, end_column=1)
        sheet.cell(row=category_start, column=1, value=category).alignment = Alignment(vertical="center")

    combo_start = row
    for grade in GRADES:
        prices = [SUBJECT_PRICES[subject] for subject in SUBJECTS]
        total = round(sum(prices), 1)
        sheet.cell(row=row, column=1, value="组合")
        sheet.cell(row=row, column=2, value=None)
        sheet.cell(row=row, column=3, value=f"{grade}【语数英】")
        sheet.cell(row=row, column=4, value=total)
        sheet.cell(row=row, column=5, value=round(total * 0.6, 1))
        row += 1
    sheet.merge_cells(start_row=combo_start, start_column=1, end_row=row - 1, end_column=1)
    sheet.cell(row=combo_start, column=1, value="组合").alignment = Alignment(vertical="center")

    for column, width in {"A": 16, "B": 18, "C": 30, "D": 12, "E": 14}.items():
        sheet.column_dimensions[column].width = width
    for cells in sheet.iter_rows(min_row=2, max_row=row - 1, min_col=1, max_col=5):
        for cell in cells:
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    sheet.freeze_panes = "A3"
    workbook.save(output_dir / "books.xlsx")
    return isbns


def make_catalog(output_dir: Path, isbns: list[str]) -> None:
    catalog = {
        "shop": "demo-shop",
        "complete": True,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "items": [
            {
                "item_id": "demo-existing",
                "title": "英语示例卷（一年级上册）",
                "isbns": [isbns[2]],
                "sku_labels": [],
            }
        ],
    }
    (output_dir / "catalog.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(f"用法: {argv[0]} NEW_DIR", file=sys.stderr)
        return 2
    output_dir = Path(argv[1])
    output_dir.mkdir(parents=True, exist_ok=False)
    isbns = make_workbook(output_dir)
    make_images(output_dir / "images")
    make_catalog(output_dir, isbns)
    print(json.dumps({"output": str(output_dir), "isbn_count": len(isbns)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
