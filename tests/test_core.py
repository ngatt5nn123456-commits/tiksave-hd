import io
import json
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from openpyxl import load_workbook

import backend.database as db_mod
from app import create_server
from backend.kol_tracker import extract_shopee_items_from_text
from backend.shopee_affiliate import build_shopee_signature
from backend.similarity_engine import get_similar_products


class TestKaloShopeeAnalytics(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls._orig_db_path = db_mod.DB_PATH
        db_mod.DB_PATH = Path(cls._tmpdir.name) / "test_shopee.db"
        cls.server = create_server(host="127.0.0.1", port=0)
        cls.port = cls.server.server_address[1]
        cls.base_url = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        db_mod.DB_PATH = cls._orig_db_path
        cls._tmpdir.cleanup()

    def _get_json(self, path: str):
        with urllib.request.urlopen(self.base_url + path, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def _post_json(self, path: str, payload: dict):
        req = urllib.request.Request(
            self.base_url + path,
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            return json.loads(resp.read().decode("utf-8"))

    def test_01_overview_and_categories(self):
        ov = self._get_json("/api/overview")
        self.assertGreaterEqual(ov["kpis"]["total_products"], 20)
        self.assertGreater(ov["kpis"]["total_revenue_30d"], 100_000_000)
        self.assertGreaterEqual(len(ov["categories"]), 5)
        self.assertEqual(len(ov["market_trend_30d"]), 30)

    def test_02_products_filter_and_detail_with_similar_and_kols(self):
        prods = self._get_json("/api/products?category_id=101&sort_by=revenue_30d")
        items = prods["items"]
        self.assertGreaterEqual(len(items), 5)
        for item in items:
            self.assertEqual(item["category_id"], 101)
            self.assertTrue(item["product_url"].startswith("https://shopee.vn/"))
            self.assertEqual(len(item["sparkline_14d"]), 14)

        # Check detail of sunscreen #310001
        detail = self._get_json("/api/products/310001")
        self.assertEqual(detail["item_id"], 310001)
        self.assertGreaterEqual(detail["kol_count"], 3)
        self.assertEqual(len(detail["snapshots_30d"]), 30)
        self.assertGreaterEqual(len(detail["similar_products"]), 2)

        # Top similar products to La Roche-Posay sunscreen must be competing sunscreens (310002, 310003)
        top_sim_ids = {sp["item_id"] for sp in detail["similar_products"][:3]}
        self.assertTrue(310002 in top_sim_ids or 310003 in top_sim_ids)

    def test_03_shopee_url_extraction_and_kol_post_scanner(self):
        sample_caption = """
        Review đồ skincare mình dùng hàng ngày:
        1. KCN La Roche-Posay: https://shopee.vn/Kem-Chong-Nang-i.200101.310001
        2. Tẩy trang Bí Đao: https://shopee.vn/product/200102/310005
        """
        extracted = extract_shopee_items_from_text(sample_caption, resolve_network=False)
        self.assertEqual([x["item_id"] for x in extracted], [310001, 310005])

        # Create a new KOL and scan post to verify KOL count updates
        kol_res = self._post_json(
            "/api/kols",
            {
                "name": "Reviewer Test KOC",
                "handle": "@reviewertestkoc",
                "platform": "YouTube",
                "followers": 120000,
                "category_focus": "Sắc Đẹp & Chăm Sóc Da",
            },
        )
        new_kol_id = kol_res["kol"]["id"]

        before_detail = self._get_json("/api/products/310005")
        before_kol_count = before_detail["kol_count"]

        scan_res = self._post_json(
            "/api/kols/scan-text",
            {
                "kol_id": new_kol_id,
                "content_title": "Video Test Gắn Link Shopee",
                "content_url": "https://www.youtube.com/watch?v=test_vid_001",
                "views": 80000,
                "description_text": sample_caption,
                "resolve_network": False,
            },
        )
        self.assertEqual(scan_res["matched_count"], 2)

        after_detail = self._get_json("/api/products/310005")
        self.assertEqual(after_detail["kol_count"], before_kol_count + 1)

    def test_04_manual_product_import_via_shopee_link(self):
        res = self._post_json(
            "/api/products/manual",
            {
                "product_url": "https://shopee.vn/Kem-Chong-Nang-Anessa-SPF50-i.200103.319999",
                "name": "Kem Chống Nắng Anessa Perfect UV Sunscreen Skincare Milk SPF50+ Kiềm Dầu 60ml",
                "category_id": 101,
                "shop_name": "Anessa Official Store",
                "price": 515000,
                "historical_sold": 38000,
                "commission_rate": 9.0,
                "tags": "kem chống nắng,kiềm dầu,spf50,anessa",
            },
        )
        self.assertEqual(res["item_id"], 319999)
        sims = get_similar_products(319999, limit=3)
        self.assertGreaterEqual(len(sims), 2)

    def test_05_shopee_signature_and_excel_export(self):
        header, ts = build_shopee_signature("123456", "my_secret", '{"query":"{}"}', timestamp=1700000000)
        self.assertIn("SHA256 Credential=123456, Timestamp=1700000000, Signature=", header)

        with urllib.request.urlopen(self.base_url + "/api/export/excel", timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            xlsx_data = resp.read()
        wb = load_workbook(io.BytesIO(xlsx_data))
        self.assertEqual(
            wb.sheetnames,
            ["Thong_Ke_San_Pham", "KOL_Quang_Ba", "Tong_Quan_Nganh_Hang"],
        )
        self.assertGreater(wb["Thong_Ke_San_Pham"].max_row, 20)


if __name__ == "__main__":
    unittest.main()
