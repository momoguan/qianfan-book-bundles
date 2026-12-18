import copy
import json
import sqlite3
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from openpyxl import load_workbook

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from compose import compose
from demo import make_catalog, make_images, make_workbook
from guard import advance, current_plan
from plan import compile_plan, digest


class FlowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        self.db = self.d/"ledger.sqlite3"
        codes = make_workbook(self.d)
        make_images(self.d/"images")
        make_catalog(self.d, codes)
        self.source = self.d/"books.xlsx"
        self.cat = self.d/"catalog.json"
        w = load_workbook(self.source)
        for row in w.active.iter_rows():
            for c in row:
                if isinstance(c.value,str):
                    c.value = c.value.replace("示例卷","测试练习")
        w.save(self.source)
        c = json.loads(self.cat.read_bytes())
        c["shop"] = "test-shop"
        self.cat.write_text(json.dumps(c), encoding="utf8")
        self.p = compile_plan(self.source,self.d/"images","test-shop","测试练习",300,self.cat)
        self.fp = digest(self.p)
        rows = self.p["groups"][0]["skus"]
        self.facts = dict(shop=self.p["shop"],stage="小学",fingerprint=self.fp,
                          rules_verified=True,articleNo=codes[0],categoryId="category-test",
                          shippingTemplateId="shipping-test", logisticsPlanId="warehouse-test",
                          required_properties=["isbn"],attributes=[dict(propertyId="isbn",name="ISBN编号",value=codes[0])],
                          variant=dict(id="variant-test", name="类型"),deliveryMode=0,freeReturn=1,
                          deliveryTime=dict(type=4,time="48"),enableStepPresale=False,
                          description="仅用于离线单元测试",hero=[rows[0]["image"]["file"]],
                          observed_at=datetime.now(timezone.utc).isoformat(),warnings=[],duplicate_check="CLEAR",
                          materials={r["image"]["file"]:dict(shop=self.p["shop"],source_sha256=r["image"]["sha256"],
                           remote_sha256=r["image"]["sha256"],verified=True,
                           link="https://qimg.xiaohongshu.com/material_space/example-"+str(r["row"])) for r in rows})
        self.body, self.ev = compose(self.p,"小学",self.facts)
        self.rh = digest(self.body)

    def do(self, action, evidence=None):
        return advance(self.db,self.p,"小学",evidence or self.ev,action,self.fp,self.rh)

    def received(self):
        ev = copy.deepcopy(self.ev)
        ev.update(item_id="item-test",unique_match=True,audit="APPROVED",listed=False)
        for n, s in enumerate(ev["skus"]):
            s.update(sku_id=f"sku-{n}",buyable=False)
        return ev

    def test_full_cycle_and_no_duplicate(self):
        self.assertEqual(self.do("claim-create")["status"],"CREATE_UNKNOWN")
        ev = self.received()
        self.do("record-created",ev)
        self.do("claim-sale",ev)
        with self.assertRaises(ValueError):
            self.do("claim-sale",ev)
        ev["listed"] = True
        for s in ev["skus"]:
            s["buyable"] = True
        self.assertEqual(self.do("record-sale", ev)["status"],"ON_SALE")
        with self.assertRaises(ValueError):
            self.do("claim-create")

    def test_unresolved_stops_changed_version(self):
        self.do("claim-create")
        self.p["source_version"] = "different"
        self.fp = digest(self.p)
        with self.assertRaises(ValueError):
            self.do("claim-create")

    def test_no_approval_no_sale(self):
        self.do("claim-create")
        ev = self.received()
        ev["audit"]="PENDING"
        self.do("record-created",ev)
        with self.assertRaises(ValueError):
            self.do("claim-sale",ev)
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM events").fetchone()[0],2)

    def test_do_not_accept_tampered_sources(self):
        data = dict(plan=self.p,fingerprint=self.fp)
        self.assertEqual(current_plan(data,self.source,self.d/"images",self.cat),self.p)
        (self.d/"images"/"数学11.png").write_bytes(b"corrupted")
        with self.assertRaises(ValueError):
            current_plan(data,self.source,self.d/"images",self.cat)

    def test_concurrent_create_once(self):
        def attempt(_):
            try:
                self.do("claim-create")
                return 1
            except ValueError:
                return 0
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(attempt,[1,2])),1)

    def test_changed_request_or_numeric_type(self):
        for bad in [dict(request_hash="0"*64),dict(warnings=["review"]),dict(shop="other")]:
            with self.assertRaises(ValueError):
                self.do("claim-create",dict(self.ev, **bad))
        for field, value in (("price_fen",1),("stock",True),("image_sha256","0"*64)):
            e = copy.deepcopy(self.ev)
            e["skus"][0][field] = value
            with self.assertRaises(ValueError):
                self.do("claim-create",e)

    def test_mismatch_after_approval(self):
        self.do("claim-create")
        ev = self.received()
        self.do("record-created",ev)
        for field,value in (("item_id","other"),("shipping","x"),("unique_match",1)):
            with self.assertRaises(ValueError):
                self.do("claim-sale",dict(ev,**{field:value}))
        ev["skus"][0]["sku_id"]="swapped"
        with self.assertRaises(ValueError):
            self.do("claim-sale",ev)

    def test_incomplete_sale_is_not_success(self):
        self.do("claim-create")
        ev = self.received()
        self.do("record-created",ev)
        self.do("claim-sale",ev)
        ev["listed"]=True
        ev["skus"][0]["buyable"]=True
        with self.assertRaises(ValueError):
            self.do("record-sale",ev)

    def test_body_and_real_shop_materials(self):
        self.assertEqual(len(self.body["createSkuList"]),3)
        self.assertEqual([s["price"] for s in self.body["createSkuList"]],[1000,1040,2220])
        self.assertNotIn("accessToken",self.body)
        next(iter(self.facts["materials"].values()))["shop"]="another"
        with self.assertRaises(ValueError):
            compose(self.p,"小学",self.facts)

    def test_zero_price_and_restriction_also_block_bundle(self):
        wb=load_workbook(self.source)
        wb.active["E3"]=0
        wb.active["F6"]="暂缓销售"
        wb.save(self.source)
        p=compile_plan(self.source,self.d/"images","test-shop","测试练习",300,self.cat)
        self.assertTrue({3,6,9,10} <= {r["row"] for r in p["excluded"]})
