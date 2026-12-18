import json
import shutil
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from scripts import demo, plan


class PlanBehaviorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.book = self.root / "books.xlsx"
        self.images = self.root / "images"
        self.catalog = self.root / "catalog.json"
        isbns = demo.make_workbook(self.root)
        demo.make_images(self.images)
        demo.make_catalog(self.root, isbns)

    def tearDown(self):
        self.tmp.cleanup()

    def compile(self, **kwargs):
        args = dict(book=self.book, images=self.images, shop="demo-shop",
                    series="示例卷", stock=12, catalog=self.catalog)
        args.update(kwargs)
        return plan.compile_plan(**args)

    def edit_rows(self, edits):
        wb = load_workbook(self.book)
        ws = wb["价格表"]
        for row, column, value in edits:
            ws.cell(row=row, column=column, value=value)
        wb.save(self.book)

    def test_demo_examples_3_and_4_have_expected_groups(self):
        result = self.compile()
        self.assertTrue(result["preview_only"])
        self.assertEqual([(g["stage"], len(g["skus"])) for g in result["groups"]],
                         [("小学", 3), ("初中", 4)])
        self.assertEqual(len(result["excluded"]), 1)
        self.assertEqual(result["excluded"][0]["subject"], "英语")

    def test_sold_single_is_not_repeated_and_does_not_block_set(self):
        result = self.compile()
        ready = [r for g in result["groups"] for r in g["skus"]]
        self.assertNotIn(5, [r["row"] for r in ready])
        self.assertIn(9, [r["row"] for r in ready])
        self.assertEqual(result["excluded"][0]["existing"], ["demo-existing"])

    def test_set_members_and_price_are_validated(self):
        self.edit_rows([(9, 4, 99.9)])
        result = self.compile()
        row = next(r for r in result["excluded"] if r["row"] == 9)
        self.assertIn("套装定价与三本合计不符", row["issues"])

        self.edit_rows([(9, 4, 37.0)])
        result = self.compile()
        set_row = next(r for g in result["groups"] for r in g["skus"] if r["row"] == 9)
        self.assertEqual(set_row["isbns"], ["9780000000019", "9780000000026", "9780000000033"])
        self.assertEqual(set_row["original_fen"], 3700)

    def test_retail_price_restriction_and_stock(self):
        result = self.compile(stock=37)
        single = next(r for g in result["groups"] for r in g["skus"] if r["row"] == 3)
        self.assertEqual((single["original_fen"], single["price_fen"], single["stock"]), (1250, 1000, 37))

        self.edit_rows([(3, 3, "语文示例卷（停售一年级上册）")])
        excluded = next(r for r in self.compile()["excluded"] if r["row"] == 3)
        self.assertIn("销售限制", excluded["issues"])

    def test_duplicate_isbn_and_incomplete_set_are_excluded(self):
        self.edit_rows([(4, 2, "9780000000019")])
        result = self.compile()
        row = next(r for r in result["excluded"] if r["row"] == 4)
        self.assertIn("同一书号对应多行", row["issues"])
        set_row = next(r for r in result["excluded"] if r["row"] == 9)
        self.assertIn("三科组成不完整或成员有冲突", set_row["issues"])

    def test_image_missing_duplicate_corrupt_and_path_escape(self):
        cases = (("missing", lambda: (self.images / "数学11.png").unlink(), "缺少规格图"),
                 ("duplicate", lambda: shutil.copy2(self.images / "数学11.png", self.images / "数学11.jpg"), "同名规格图不唯一"),
                 ("corrupt", lambda: (self.images / "数学11.png").write_bytes(b"not an image"), "图片无法解码"))
        for _, action, message in cases:
            with self.subTest(message=message):
                action()
                row = next(r for r in self.compile()["excluded"] if r["row"] == 4)
                self.assertIn(message, row["issues"])
                for f in self.images.glob("数学11.*"):
                    f.unlink()
                demo.make_images(self.images)
        outside = self.root / "outside.png"
        shutil.copy2(self.images / "数学11.png", outside)
        (self.images / "数学11.png").unlink()
        (self.images / "数学11.png").symlink_to(outside)
        row = next(r for r in self.compile()["excluded"] if r["row"] == 4)
        self.assertIn("规格图路径越界或不是普通文件", row["issues"])

    def test_catalog_errors_stock_validation_and_preview_without_snapshot(self):
        data = json.loads(self.catalog.read_text(encoding="utf-8"))
        data["shop"] = "other-shop"
        self.catalog.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "店铺不符"):
            self.compile()
        with self.assertRaises(ValueError):
            self.compile(stock=0)
        with self.assertRaises(ValueError):
            self.compile(stock=1_000_000)

        result = self.compile(catalog=None, stock=8)
        self.assertTrue(result["preview_only"])
        self.assertEqual(result["catalog_sha256"], None)

    def test_titles_and_primary_school_boundary(self):
        result = self.compile(boundary=5, catalog=None)
        self.assertEqual([g["title"] for g in result["groups"]],
                         ["小学示例卷 语数英单本或三本套装可选",
                          "初中示例卷 语数英单本或三本套装可选"])
        self.assertEqual(result["primary_through"], 5)
        result = self.compile(boundary=6, catalog=None)
        self.assertEqual([g["stage"] for g in result["groups"]], ["小学"])



    def test_sku_title_even_when_parent_name_is_generic(self):
        data = json.loads(self.catalog.read_text(encoding="utf-8"))
        data["items"].append(dict(item_id="old", title="练习资料",
                                  isbns=[], sku_labels=["数学示例卷（一年级上册）"]))
        self.catalog.write_text(json.dumps(data), encoding="utf-8")
        result = self.compile()
        self.assertEqual(next(r for r in result["excluded"] if r["row"]==4)["existing"],["old"])

    def test_only_sets_and_only_singles(self):
        for mode, expected in (("sets",[1,1]),("singles",[2,3])):
            p=self.compile(mode=mode)
            self.assertEqual([len(g["skus"]) for g in p["groups"]],expected)
            self.assertTrue(all((len(s["isbns"])==3)==(mode=="sets") for g in p["groups"] for s in g["skus"]))

    def test_same_series_existing_group_and_duplicate_images(self):
        data = json.loads(self.catalog.read_text(encoding="utf-8"))
        data["items"].append(dict(item_id="old",title="小学示例卷 单本与套装",isbns=[],sku_labels=["语文"]))
        self.catalog.write_text(json.dumps(data),encoding="utf-8")
        self.assertEqual([g["stage"] for g in self.compile()["groups"]],["初中"])
        shutil.copyfile(self.images/"英语62.png",self.images/"语文62.png")
        rows=self.compile()["excluded"]
        self.assertEqual({r["row"] for r in rows if "不同规格使用相同画面" in r["issues"]},{6,8})
