"""اختبار تكاملي سريع لمشويات سمارت — لا يستخدم بيانات المحل."""
import os, sys, json, tempfile, threading, unittest, urllib.request, urllib.error, http.cookiejar
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TEMP = tempfile.TemporaryDirectory(prefix="grill-smart-test-")
os.environ["GRILL_DB_PATH"] = str(Path(TEMP.name) / "smoke.db")
os.environ["GRILL_BACKUP_DIR"] = str(Path(TEMP.name) / "backups")
os.environ["ADMIN_PASSWORD"] = "SmokePass123!"

import server

class SmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        cls.jar = http.cookiejar.CookieJar()
        cls.client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cls.jar))

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown(); cls.httpd.server_close(); cls.thread.join(timeout=2); TEMP.cleanup()

    def call(self, path, method="GET", payload=None, client=None):
        client = client or self.client
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=body,
            headers={"Content-Type":"application/json"} if body else {}, method=method)
        try:
            with client.open(req, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_00_update_controls_and_archive_safety(self):
        unauth = urllib.request.build_opener()
        self.assertEqual(self.call("/api/update/status", client=unauth)[0], 401)
        self.assertEqual(self.call("/api/login", "POST", {"username":"admin","password":"SmokePass123!"})[0], 200)
        status, info = self.call("/api/update/status")
        self.assertEqual(status, 200)
        self.assertEqual(info["current_version"], "0.2.1")
        self.assertFalse(info["manifest_url"])
        self.assertEqual(self.call("/api/update/check", "POST", {})[0], 400)
        bad_status, bad = self.call("/api/update/source", "PUT", {"manifest_url":"http://example.com/manifest.json"})
        self.assertEqual(bad_status, 400)
        self.assertIn("HTTPS", bad["error"])
        self.assertEqual(server.version_tuple("0.10.0") > server.version_tuple("0.9.9"), True)
        self.assertEqual(server.read_app_version(), "0.2.1")
        import zipfile
        with tempfile.TemporaryDirectory() as td:
            bad_zip = Path(td) / "unsafe.zip"
            with zipfile.ZipFile(bad_zip, "w") as archive:
                archive.writestr("server.py", "# test")
                archive.writestr("VERSION", "0.2.1")
                archive.writestr("../data/grill_smart.db", "not allowed")
            with self.assertRaises(ValueError):
                server.inspect_update_archive(bad_zip)
        self.assertEqual(self.call("/api/update/source", "PUT", {"manifest_url":"https://localhost/manifest.json"})[0], 400)
        self.assertEqual(self.call("/api/update/source", "PUT", {"manifest_url":""})[0], 200)
        status, _ = self.call("/api/users", "POST", {"username":"updatecheck","password":"UpdatePass123!","role":"cashier"})
        self.assertEqual(status, 201)
        other_jar=http.cookiejar.CookieJar();other=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(other_jar))
        self.assertEqual(self.call("/api/login","POST",{"username":"updatecheck","password":"UpdatePass123!"},other)[0],200)
        self.assertEqual(self.call("/api/update/status",client=other)[0],403)

    def test_complete_local_sale_flow(self):
        self.assertEqual(self.call("/api/health")[0], 200)
        self.assertEqual(self.call("/api/login", "POST", {"username":"admin","password":"SmokePass123!"})[0], 200)
        status, shift = self.call("/api/shifts/open", "POST", {"opening_cash":250})
        self.assertEqual(status, 201)
        self.assertEqual(self.call("/api/shifts/open", "POST", {"opening_cash":0})[0], 409)
        self.assertEqual(self.call("/api/shifts/summary")[1]["open"], True)

        status, product = self.call("/api/products", "POST", {"name":"اختبار كفتة","category_id":1,"price":100,"cost":0,"sell_unit":"وجبة"})
        self.assertEqual(status, 201)
        pid = product["id"]
        status, stock = self.call("/api/inventory", "POST", {"name":"لحم اختبار","unit":"كجم","stock":5,"min_stock":1,"unit_cost":80})
        self.assertEqual(status, 201)
        iid = stock["id"]
        self.assertEqual(self.call("/api/recipes", "POST", {"product_id":pid,"lines":[{"inventory_item_id":iid,"qty":0.2}]})[0], 200)

        status, order = self.call("/api/orders", "POST", {"order_type":"takeaway","items":[{"product_id":pid,"qty":2.5}],"customer_name":"عميل اختبار","customer_phone":"01012345678","payment_method":"cash","client_request_id":"same-request-token-001"})
        self.assertEqual(status, 201, order)
        self.assertEqual(order["order_no"], "001")
        self.assertEqual(order["total"], 250)
        repeated_status, repeated = self.call("/api/orders", "POST", {"order_type":"takeaway","items":[{"product_id":pid,"qty":2.5}],"customer_name":"عميل اختبار","customer_phone":"01012345678","payment_method":"cash","client_request_id":"same-request-token-001"})
        self.assertEqual(repeated_status, 200)
        self.assertTrue(repeated["reused"])
        self.assertEqual(repeated["order_id"], order["order_id"])
        stock_after = self.call("/api/inventory")[1]["items"][0]["stock"]
        self.assertAlmostEqual(stock_after, 4.5)

        status, fail = self.call("/api/orders", "POST", {"order_type":"takeaway","items":[{"product_id":pid,"qty":100}]})
        self.assertEqual(status, 409)
        self.assertIn("الرصيد غير كافٍ", fail["error"])
        self.assertEqual(len(self.call("/api/orders")[1]["items"]), 1)

        kitchen = self.call("/api/kitchen")[1]["items"]
        self.assertEqual(len(kitchen), 1)
        self.assertEqual(self.call(f"/api/orders/{order['order_id']}/status", "PATCH", {"status":"preparing"})[0], 200)
        self.assertEqual(self.call(f"/api/orders/{order['order_id']}/status", "PATCH", {"status":"ready"})[0], 200)
        self.assertEqual(self.call(f"/api/orders/{order['order_id']}/status", "PATCH", {"status":"delivered"})[0], 200)
        second_status, second_order = self.call("/api/orders", "POST", {"order_type":"takeaway","items":[{"product_id":pid,"qty":1}],"customer_name":"عميل اختبار","customer_phone":"01012345678","client_request_id":"request-to-cancel-002"})
        self.assertEqual(second_status, 201)
        self.assertEqual(self.call(f"/api/orders/{second_order['order_id']}/status", "PATCH", {"status":"cancelled","reason":"طلب تجريبي ملغي"})[0], 200)
        stock_after_cancel = self.call("/api/inventory")[1]["items"][0]["stock"]
        self.assertAlmostEqual(stock_after_cancel, 4.5)

        customers = self.call("/api/customers?q=01012345678")[1]["items"]
        self.assertEqual(len(customers), 1)
        self.assertEqual(customers[0]["orders_count"], 1)
        self.assertEqual(self.call("/api/customers", "POST", {"name":"تكرار","phone":"01012345678"})[0], 409)

        report = self.call("/api/reports/daily")[1]
        self.assertEqual(report["totals"]["net"], 250)
        self.assertEqual(report["cost_of_goods_sold"], 40)
        self.assertEqual(report["gross_profit"], 210)
        self.assertEqual(self.call("/api/shifts/summary")[1]["cash_sales"], 250)
        self.assertEqual(self.call("/api/backup", "POST", {})[0], 200)

        # A daily number may repeat on another date, but cannot repeat on the same date.
        import sqlite3
        db = sqlite3.connect(server.DB_PATH)
        db.execute("UPDATE orders SET order_date='2026-12-20' WHERE id IN (SELECT id FROM orders)")
        db.commit(); db.close()
        next_day_status, next_day_order = self.call("/api/orders", "POST", {"order_type":"takeaway","items":[{"product_id":pid,"qty":0.5}],"client_request_id":"new-day-token"})
        self.assertEqual(next_day_status, 201)
        self.assertEqual(next_day_order["order_no"], "001")

        self.assertEqual(self.call("/api/users", "POST", {"username":"cook1","password":"CookPass123!","role":"kitchen"})[0], 201)
        other_jar=http.cookiejar.CookieJar();other=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(other_jar))
        self.assertEqual(self.call("/api/login","POST",{"username":"cook1","password":"CookPass123!"},other)[0],200)
        self.assertEqual(self.call("/api/reports/daily",client=other)[0],403)
        self.assertEqual(self.call("/api/kitchen",client=other)[0],200)
        self.assertEqual(self.call("/api/password","PUT",{"old_password":"SmokePass123!","new_password":"NewSmoke123!"})[0],200)

if __name__ == "__main__":
    unittest.main(verbosity=2)
