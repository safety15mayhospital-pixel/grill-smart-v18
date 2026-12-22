"""الاختبار الشامل لبرنامج مشويات سمارت على قاعدة بيانات اختبار مستقلة."""
import os, sys, json, shutil, sqlite3, tempfile, threading, urllib.request, urllib.error, http.cookiejar, re
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TEST_DIR = Path("/working_dir/c_e9d5f2bf3ec382ba/artifacts/file_generation/ttl=63d/intermediate/test_env")
TEST_DIR.mkdir(parents=True, exist_ok=True)
TEST_DB = TEST_DIR / "grill_smart_comprehensive_test.db"
TEST_BACKUPS = TEST_DIR / "backups_comprehensive"
TEST_BACKUPS.mkdir(parents=True, exist_ok=True)

# Start from a fresh copy of the uploaded database so we test real migration too
shutil.copy2(ROOT / "data" / "grill_smart.db", TEST_DB)

# Reset admin password in the TEST copy only (never touch data/grill_smart.db)
os.environ["GRILL_DB_PATH"] = str(TEST_DB)
os.environ["GRILL_BACKUP_DIR"] = str(TEST_BACKUPS)

import server

# Set test admin password directly in the isolated test DB
_c = server.db()
_c.execute("UPDATE users SET password_hash=? WHERE username='admin'", (server.password_hash("AdminTest123!"),))
_c.close()

RESULTS = []
def record(area, test_name, passed, detail=""):
    RESULTS.append({"area": area, "test": test_name, "status": "ناجح" if passed else "فاشل", "detail": str(detail)})
    if not passed:
        print(f"[FAIL] {area} | {test_name}: {detail}")

class Client:
    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, path, method="GET", payload=None, raw=False):
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.base + path,
            data=body,
            headers={"Content-Type": "application/json"} if body else {},
            method=method,
        )
        try:
            with self.opener.open(req, timeout=10) as resp:
                data = resp.read()
                if raw:
                    return resp.status, data
                return resp.status, json.loads(data.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            data = exc.read()
            if raw:
                return exc.code, data
            return exc.code, json.loads(data.decode("utf-8"))

def run_suite():
    httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        # 1. Static files & HTML/JS ID integrity
        guest = Client(base)
        st, html_bytes = guest.call("/", raw=True)
        html = html_bytes.decode("utf-8")
        record("الواجهات", "تحميل الصفحة الرئيسية /", st == 200 and "مشويات" in html, f"HTTP {st}")
        st, js_bytes = guest.call("/static/app.js", raw=True)
        js = js_bytes.decode("utf-8")
        record("الواجهات", "تحميل static/app.js", st == 200 and len(js) > 1000, f"HTTP {st}, {len(js)} bytes")
        st, css_bytes = guest.call("/static/style.css", raw=True)
        record("الواجهات", "تحميل static/style.css", st == 200 and len(css_bytes) > 1000, f"HTTP {st}")

        # Verify every static $('id') in app.js exists in index.html
        ids_in_html = set(re.findall(r'id="([^"]+)"', html))
        ids_in_js = set(re.findall(r"\$\('([^']+)'\)", js))
        dynamic_ids = {'closeModal','newOrderBtn','printReceiptBtn','waReceiptBtn','printDetailBtn','waDetailBtn','markDeliveredBtn','cancelOrderBtn','extraAddrLabel','extraAddrArea','extraAddrText','addExtraAddrBtn','adjType','adjQty','adjRef','adjNote','saveAdjBtn','cancelAdjBtn','adjError'}
        missing_ids = sorted(ids_in_js - ids_in_html - dynamic_ids)
        record("الواجهات", "تطابق معرفات العناصر بين app.js و index.html", len(missing_ids) == 0, f"مفقود: {missing_ids}" if missing_ids else "جميع المعرفات مطابقة")

        # Verify health & unauth rejection
        st, h = guest.call("/api/health")
        record("النظام", "فحص /api/health", st == 200 and h.get("database") == "connected", h)
        st, _ = guest.call("/api/orders")
        record("الأمان", "منع الوصول للطلبات بدون تسجيل دخول", st == 401, f"HTTP {st}")

        # 2. Login admin
        admin = Client(base)
        st, res = admin.call("/api/login", "POST", {"username": "admin", "password": "AdminTest123!"})
        record("الدخول", "تسجيل دخول مدير النظام", st == 200 and res.get("ok"), f"HTTP {st}")

        # 3. Create users for all remaining 6 roles
        role_creds = {
            "manager": ("mgr_test", "MgrTest123!"),
            "cashier": ("cash_test", "CashTest123!"),
            "kitchen": ("kit_test", "KitTest123!"),
            "inventory": ("inv_test", "InvTest123!"),
            "accountant": ("acc_test", "AccTest123!"),
            "delivery": ("del_test", "DelTest123!"),
        }
        for role, (uname, pwd) in role_creds.items():
            st, r = admin.call("/api/users", "POST", {"username": uname, "password": pwd, "role": role})
            record("الصلاحيات", f"إنشاء مستخدم دور {role}", st == 201, f"{uname} -> HTTP {st}")
        # Duplicate username rejected cleanly
        st, dup = admin.call("/api/users", "POST", {"username": "cash_test", "password": "CashTest123!", "role": "cashier"})
        record("الصلاحيات", "منع تكرار اسم المستخدم", st == 409, f"HTTP {st}: {dup.get('error')}")

        # Log in all role clients
        clients = {"admin": admin}
        for role, (uname, pwd) in role_creds.items():
            cl = Client(base)
            st, _ = cl.call("/api/login", "POST", {"username": uname, "password": pwd})
            clients[role] = cl
            assert st == 200, f"Login failed for {role}"

        # 4. Seed Suppliers
        st, sup1 = clients["inventory"].call("/api/suppliers", "POST", {"name": "اختبار مورد لحوم الفجر", "phone": "01090000001", "address": "دار السلام", "notes": "لحوم طازجة", "balance": 0})
        record("الموردون", "إضافة مورد خامات تجريبي", st == 201, sup1)
        sup_id = sup1["id"]

        # 5. Seed Raw Materials (Inventory)
        raw_specs = [
            ("اختبار لحم مفروم كفتة", "كجم", 20.0, 3.0, 320.0),
            ("اختبار شيش طاووق متبل", "كجم", 15.0, 2.5, 220.0),
            ("اختبار أرز بسمتي", "كجم", 25.0, 5.0, 75.0),
            ("اختبار عيش بلدي", "رغيف", 100.0, 20.0, 2.5),
            ("اختبار طحينة", "كجم", 5.0, 1.0, 140.0),
            ("اختبار كانز بيبسي", "علبة", 60.0, 10.0, 15.0),
        ]
        inv = {}
        for name, unit, qty, mn, cost in raw_specs:
            st, r = clients["inventory"].call("/api/inventory", "POST", {"name": name, "unit": unit, "stock": qty, "min_stock": mn, "unit_cost": cost})
            inv[name] = r["id"]
            assert st == 201, f"inv create failed {name}: {r}"
        record("المخزون", "إضافة 6 خامات برصيد افتتاحي وتكلفة وحدة", len(inv) == 6, list(inv.keys()))

        # 6. Inventory Movements: purchase_in, production_out, waste_out, purchase_return, adjustment (+ / -), stocktake
        def get_stock(iid):
            items = clients["inventory"].call("/api/inventory")[1]["items"]
            return next(x["stock"] for x in items if x["id"] == iid)

        beef_id = inv["اختبار لحم مفروم كفتة"]
        # purchase_in (+5) -> 25
        st, r = clients["inventory"].call("/api/inventory/adjust", "POST", {"inventory_item_id": beef_id, "movement_type": "purchase_in", "qty": 5, "reference": "PO-TEST-01", "note": "اختبار فاتورة شراء خامات"})
        record("المخزون", "فاتورة شراء / استلام (+5 كجم)", st == 200 and abs(r["new_stock"] - 25.0) < 1e-6, f"قبل: {r.get('previous_stock')} بعد: {r.get('new_stock')}")
        # production_out (-1) -> 24
        st, r = clients["inventory"].call("/api/inventory/adjust", "POST", {"inventory_item_id": beef_id, "movement_type": "production_out", "qty": 1, "reference": "PROD-TEST-01", "note": "اختبار صرف للإنتاج"})
        record("المخزون", "صرف خامات للإنتاج (-1 كجم)", st == 200 and abs(r["new_stock"] - 24.0) < 1e-6, f"بعد: {r.get('new_stock')}")
        # waste_out (-0.5) -> 23.5
        st, r = clients["inventory"].call("/api/inventory/adjust", "POST", {"inventory_item_id": beef_id, "movement_type": "waste_out", "qty": 0.5, "reference": "WASTE-TEST-01", "note": "اختبار هالك"})
        record("المخزون", "تسجيل هالك (-0.5 كجم)", st == 200 and abs(r["new_stock"] - 23.5) < 1e-6, f"بعد: {r.get('new_stock')}")
        # purchase_return (-1) -> 22.5
        st, r = clients["inventory"].call("/api/inventory/adjust", "POST", {"inventory_item_id": beef_id, "movement_type": "purchase_return", "qty": 1, "reference": "PRET-TEST-01", "note": "اختبار مرتجع مشتريات"})
        record("المخزون", "مرتجع مشتريات (-1 كجم)", st == 200 and abs(r["new_stock"] - 22.5) < 1e-6, f"بعد: {r.get('new_stock')}")
        # adjustment (+0.5) -> 23.0
        st, r = clients["inventory"].call("/api/inventory/adjust", "POST", {"inventory_item_id": beef_id, "movement_type": "adjustment", "qty": 0.5, "note": "اختبار تسوية زيادة"})
        record("المخزون", "تسوية زيادة (+0.5 كجم)", st == 200 and abs(r["new_stock"] - 23.0) < 1e-6, f"بعد: {r.get('new_stock')}")
        # adjustment (-0.25) -> 22.75
        st, r = clients["inventory"].call("/api/inventory/adjust", "POST", {"inventory_item_id": beef_id, "movement_type": "adjustment", "qty": -0.25, "note": "اختبار تسوية عجز"})
        record("المخزون", "تسوية عجز (-0.25 كجم)", st == 200 and abs(r["new_stock"] - 22.75) < 1e-6, f"بعد: {r.get('new_stock')}")
        # stocktake (set exact to 22.0) -> 22.0
        st, r = clients["inventory"].call("/api/inventory/adjust", "POST", {"inventory_item_id": beef_id, "movement_type": "stocktake", "qty": 22.0, "note": "اختبار جرد فعلي"})
        record("المخزون", "جرد مخزون (تعديل للرصيد الفعلي 22 كجم)", st == 200 and abs(r["new_stock"] - 22.0) < 1e-6, f"الفرق: {r.get('delta')} بعد: {r.get('new_stock')}")
        # Reject negative stock
        st, neg = clients["inventory"].call("/api/inventory/adjust", "POST", {"inventory_item_id": beef_id, "movement_type": "waste_out", "qty": 999, "note": "اختبار سالب"})
        record("المخزون", "منع الرصيد السالب", st == 409, f"HTTP {st}")
        # Update supplier balance for credit purchase
        st, _ = clients["inventory"].call(f"/api/suppliers/{sup_id}", "PUT", {"balance": 1600.0, "notes": "شراء آجل اختبار PO-TEST-01"})
        record("الموردون", "تحديث رصيد مورد (شراء آجل)", st == 200, "الرصيد: 1600.00")

        # 7. Seed Products (grills, combos, appetizers, add-ons, drinks, offers)
        prod_specs = [
            (1, "اختبار كفتة مشوية", 480.0, 0, "كجم", True, False),
            (1, "اختبار شيش طاووق", 360.0, 0, "كجم", True, False),
            (5, "اختبار وجبة كفتة كومبو", 160.0, 0, "وجبة", False, False),
            (6, "اختبار عرض العيلة مشويات", 550.0, 0, "عرض", False, True),
            (2, "اختبار سلطة طحينة", 25.0, 0, "طبق", False, False),
            (3, "اختبار إضافة عيش بلدي", 5.0, 0, "رغيف", False, False),
            (4, "اختبار بيبسي كانز", 30.0, 0, "علبة", False, False),
            (1, "اختبار حواوشي بلدي", 65.0, 30.0, "قطعة", False, False),
        ]
        prods = {}
        for cat_id, name, price, cost, unit, is_w, is_off in prod_specs:
            st, r = clients["manager"].call("/api/products", "POST", {
                "category_id": cat_id, "name": name, "price": price, "cost": cost,
                "sell_unit": unit, "is_weighted": is_w, "is_offer": is_off
            })
            prods[name] = r["id"]
            assert st == 201
        record("الأصناف", "إضافة 8 أصناف (مشويات/وزن/كومبو/عرض/مقبلات/إضافات/مشروبات)", len(prods) == 8, list(prods.keys()))

        # 8. Seed Recipes (including exact unit conversion kg/g)
        recipe_defs = {
            "اختبار كفتة مشوية": [(inv["اختبار لحم مفروم كفتة"], 1.0)],
            "اختبار شيش طاووق": [(inv["اختبار شيش طاووق متبل"], 1.0)],
            "اختبار وجبة كفتة كومبو": [
                (inv["اختبار لحم مفروم كفتة"], 0.25),   # 250g = 0.25 kg
                (inv["اختبار أرز بسمتي"], 0.2),         # 200g = 0.20 kg
                (inv["اختبار عيش بلدي"], 2.0),
                (inv["اختبار طحينة"], 0.05),            # 50g
            ],
            "اختبار عرض العيلة مشويات": [
                (inv["اختبار لحم مفروم كفتة"], 0.75),
                (inv["اختبار شيش طاووق متبل"], 0.5),
                (inv["اختبار أرز بسمتي"], 0.5),
                (inv["اختبار عيش بلدي"], 6.0),
                (inv["اختبار كانز بيبسي"], 3.0),
            ],
            "اختبار سلطة طحينة": [(inv["اختبار طحينة"], 0.08)],
            "اختبار إضافة عيش بلدي": [(inv["اختبار عيش بلدي"], 1.0)],
            "اختبار بيبسي كانز": [(inv["اختبار كانز بيبسي"], 1.0)],
        }
        for pname, lines in recipe_defs.items():
            st, r = clients["inventory"].call("/api/recipes", "POST", {
                "product_id": prods[pname],
                "lines": [{"inventory_item_id": iid, "qty": q} for iid, q in lines],
            })
            assert st == 200, f"recipe failed {pname}: {r}"
        st, recs = clients["inventory"].call("/api/recipes")
        record("الوصفات", "حفظ وصفات 7 أصناف وحساب تكلفتها تلقائيًا", st == 200 and len(recs["items"]) == 7, f"تكلفة وجبة الكومبو: {next(x['cost'] for x in recs['items'] if x['product_name']=='اختبار وجبة كفتة كومبو')} ج.م")

        # 9. Customers Tests
        st, c1 = clients["cashier"].call("/api/customers", "POST", {"name": "اختبار أحمد علي", "phone": "01011112222", "area": "دار السلام", "address": "شارع 9"})
        record("العملاء", "تسجيل عميل جديد", st == 201, c1)
        c1_id = c1["id"]
        st, dup_c = clients["cashier"].call("/api/customers", "POST", {"name": "اختبار مكرر", "phone": "01011112222"})
        record("العملاء", "منع تكرار رقم الهاتف", st == 409, f"HTTP {st}")
        st, addr_r = clients["cashier"].call(f"/api/customers/{c1_id}/addresses", "POST", {"label": "العمل", "area": "المعادي", "address": "شارع النصر 15", "is_default": False})
        record("العملاء", "إضافة عنوان ثانٍ للعميل", st == 201, addr_r)
        import urllib.parse; st, search_name = clients["cashier"].call("/api/customers?q=" + urllib.parse.quote("أحمد"))
        st2, search_phone = clients["cashier"].call("/api/customers?q=01011112222")
        record("العملاء", "البحث بالاسم وبرقم الهاتف", len(search_name["items"]) == 1 and len(search_phone["items"]) == 1, "مطابق")

        # 10. Open Shift
        st, sh = clients["cashier"].call("/api/shifts/open", "POST", {"opening_cash": 500.0})
        record("الورديات", "فتح وردية برصيد بداية 500 ج.م", st == 201, sh)
        st, sh_dup = clients["cashier"].call("/api/shifts/open", "POST", {"opening_cash": 100.0})
        record("الورديات", "منع فتح ورديتين متزامنتين", st == 409, f"HTTP {st}")

        # Snapshot inventory BEFORE 20 sales
        beef_before_sales = get_stock(beef_id)
        shish_before_sales = get_stock(inv["اختبار شيش طاووق متبل"])
        pepsi_before_sales = get_stock(inv["اختبار كانز بيبسي"])

        # 11. Execute 20 diverse sales transactions
        sales_plan = [
            # (type, payment, items, discount, fee, cust_id, notes)
            ("dine_in", "cash", [("اختبار كفتة مشوية", 0.5), ("اختبار سلطة طحينة", 1)], 0, 0, None, "اختبار 1 - بالوزن داخل"),
            ("takeaway", "cash", [("اختبار وجبة كفتة كومبو", 2)], 20, 0, c1_id, "اختبار 2 - كومبو مع خصم"),
            ("delivery", "cash", [("اختبار عرض العيلة مشويات", 1)], 0, 30, c1_id, "اختبار 3 - عرض عائلة دليفري"),
            ("preorder", "card", [("اختبار كفتة مشوية", 1.25), ("اختبار بيبسي كانز", 2)], 0, 0, None, "اختبار 4 - طلب مسبق بطاقة"),
            ("dine_in", "wallet", [("اختبار شيش طاووق", 0.75), ("اختبار إضافة عيش بلدي", 4)], 10, 0, None, "اختبار 5 - محفظة إلكترونية"),
            ("takeaway", "cash", [("اختبار حواوشي بلدي", 3)], 0, 0, None, "اختبار 6 - بيع بالقطعة بدون وصفة"),
            ("delivery", "wallet", [("اختبار وجبة كفتة كومبو", 1), ("اختبار سلطة طحينة", 1)], 5, 25, c1_id, "اختبار 7 - دليفري محفظة"),
            ("dine_in", "card", [("اختبار شيش طاووق", 0.5), ("اختبار بيبسي كانز", 2)], 0, 0, None, "اختبار 8 - داخل بطاقة"),
            ("takeaway", "cash", [("اختبار كفتة مشوية", 0.35)], 0, 0, None, "اختبار 9 - وزن دقيق 350 جم"),
            ("delivery", "cash", [("اختبار حواوشي بلدي", 2), ("اختبار بيبسي كانز", 2)], 0, 20, None, "اختبار 10 - دليفري نقدي"),
            ("preorder", "wallet", [("اختبار عرض العيلة مشويات", 1)], 50, 0, None, "اختبار 11 - عرض مسبق بخصم"),
            ("dine_in", "cash", [("اختبار وجبة كفتة كومبو", 1), ("اختبار إضافة عيش بلدي", 2)], 0, 0, None, "اختبار 12 - كومبو وإضافة"),
            ("takeaway", "card", [("اختبار شيش طاووق", 1.0)], 0, 0, None, "اختبار 13 - كيلو شيش بطاقة"),
            ("delivery", "other", [("اختبار حواوشي بلدي", 4)], 10, 25, None, "اختبار 14 - دليفري وسيلة أخرى"),
            ("dine_in", "cash", [("اختبار كفتة مشوية", 0.5), ("اختبار شيش طاووق", 0.5)], 0, 0, None, "اختبار 15 - مشكل مشويات"),
            ("takeaway", "cash", [("اختبار بيبسي كانز", 4)], 0, 0, None, "اختبار 16 - مشروبات فقط"),
            ("delivery", "cash", [("اختبار وجبة كفتة كومبو", 1)], 0, 20, None, "اختبار 17 - سيتم إلغاؤه قبل التجهيز"),
            ("dine_in", "cash", [("اختبار حواوشي بلدي", 2)], 0, 0, None, "اختبار 18 - سيتم إلغاؤه بعد التجهيز"),
            ("takeaway", "cash", [("اختبار حواوشي بلدي", 2)], 0, 0, None, "اختبار 19 - سيتم تسليمه ثم إرجاعه"),
            ("delivery", "cash", [("اختبار شيش طاووق", 0.5), ("اختبار سلطة طحينة", 1)], 0, 25, c1_id, "اختبار 20 - دليفري كامل المسار"),
        ]
        created_orders = []
        for idx, (otype, pay, items, disc, fee, cid, note) in enumerate(sales_plan, 1):
            payload = {
                "client_request_id": f"qa-test-order-{idx:03d}",
                "order_type": otype,
                "payment_method": pay,
                "items": [{"product_id": prods[nm], "qty": q} for nm, q in items],
                "discount": disc,
                "delivery_fee": fee,
                "customer_id": cid,
                "notes": note,
                "address": "دار السلام - عنوان اختبار" if otype == "delivery" else "",
            }
            st, r = clients["cashier"].call("/api/orders", "POST", payload)
            assert st == 201, f"Order {idx} failed: {r}"
            created_orders.append((idx, r, payload))

        order_nos = [r["order_no"] for _, r, _ in created_orders]
        record("المبيعات", "تنفيذ 20 عملية بيع متنوعة بأرقام دور فريدة", len(set(order_nos)) == 20, f"من {order_nos[0]} إلى {order_nos[-1]}")

        # Idempotency check on Order #1
        st_dup, r_dup = clients["cashier"].call("/api/orders", "POST", created_orders[0][2])
        record("المبيعات", "منع تكرار الفاتورة عند إعادة الإرسال (Idempotency)", st_dup == 200 and r_dup.get("reused") is True and r_dup["order_id"] == created_orders[0][1]["order_id"], r_dup)

        # Verify exact beef deduction for orders 1..20 BEFORE cancelling #17
        # beef used: #1(0.5)+#2(0.5)+#3(0.75)+#4(1.25)+#7(0.25)+#9(0.35)+#11(0.75)+#12(0.25)+#15(0.5)+#17(0.25) = 5.35 kg
        expected_beef_after_20 = round(beef_before_sales - 5.35, 4)
        actual_beef_after_20 = round(get_stock(beef_id), 4)
        record("المخزون", "مطابقة خصم اللحم بعد 20 عملية بيع (شامل الكومبو والعروض بدون ازدواج)", abs(actual_beef_after_20 - expected_beef_after_20) < 1e-4, f"المتوقع: {expected_beef_after_20} كجم | الفعلي: {actual_beef_after_20} كجم")

        # Verify pepsi deduction: #3(3)+#4(2)+#8(2)+#10(2)+#11(3)+#16(4) = 16
        expected_pepsi = round(pepsi_before_sales - 16, 4)
        actual_pepsi = round(get_stock(inv["اختبار كانز بيبسي"]), 4)
        record("المخزون", "مطابقة خصم البيبسي (بدون خصم مزدوج للعرض)", abs(actual_pepsi - expected_pepsi) < 1e-4, f"المتوقع: {expected_pepsi} | الفعلي: {actual_pepsi}")

        # 12. Kitchen & Delivery Lifecycle Tests
        st, kit = clients["kitchen"].call("/api/kitchen")
        record("المطبخ", "ظهور الـ 20 طلبًا في شاشة المطبخ", st == 200 and len(kit["items"]) == 20, f"العدد: {len(kit['items'])}")

        # Order #17: cancel from 'new' -> stock MUST be restored (+0.25 beef)
        oid_17 = created_orders[16][1]["order_id"]
        st, r17 = clients["manager"].call(f"/api/orders/{oid_17}/status", "PATCH", {"status": "cancelled", "reason": "اختبار إلغاء قبل التجهيز"})
        beef_after_cancel_17 = round(get_stock(beef_id), 4)
        record("المطبخ والمخزون", "إلغاء طلب جديد وإرجاع مكونات الوصفة للمخزون", st == 200 and r17.get("stock_restored") is True and abs(beef_after_cancel_17 - (expected_beef_after_20 + 0.25)) < 1e-4, f"الرصيد بعد الإلغاء: {beef_after_cancel_17}")

        # Order #18: new -> preparing -> cancel (should NOT restore stock)
        oid_18 = created_orders[17][1]["order_id"]
        st_p, _ = clients["kitchen"].call(f"/api/orders/{oid_18}/status", "PATCH", {"status": "preparing"})
        st_c, r18 = clients["manager"].call(f"/api/orders/{oid_18}/status", "PATCH", {"status": "cancelled", "reason": "اختبار إلغاء بعد بدء التجهيز"})
        record("المطبخ", "إلغاء طلب قيد التجهيز دون إرجاع مخزون", st_p == 200 and st_c == 200 and r18.get("stock_restored") is False, r18)

        # Order #19: new -> preparing -> ready -> delivered -> returned
        oid_19 = created_orders[18][1]["order_id"]
        for s_next in ("preparing", "ready", "delivered"):
            st, _ = clients["kitchen"].call(f"/api/orders/{oid_19}/status", "PATCH", {"status": s_next})
            assert st == 200
        st, _ = clients["manager"].call(f"/api/orders/{oid_19}/status", "PATCH", {"status": "returned", "reason": "اختبار مرتجع بعد التسليم"})
        record("المبيعات والمرتجعات", "تسجيل مرتجع مبيعات لطلب تم تسليمه", st == 200, "تم التحديث إلى returned")

        # Order #20: full delivery lifecycle including delivery role marking delivered with driver_name
        oid_20 = created_orders[19][1]["order_id"]
        # Invalid jump new -> delivered must fail
        st_bad, _ = clients["kitchen"].call(f"/api/orders/{oid_20}/status", "PATCH", {"status": "delivered"})
        record("المطبخ", "رفض انتقال حالة غير مسموح (جديد -> تم التسليم)", st_bad == 409, f"HTTP {st_bad}")
        clients["kitchen"].call(f"/api/orders/{oid_20}/status", "PATCH", {"status": "preparing"})
        clients["kitchen"].call(f"/api/orders/{oid_20}/status", "PATCH", {"status": "ready"})
        st_del, _ = clients["delivery"].call(f"/api/orders/{oid_20}/status", "PATCH", {"status": "delivered", "driver_name": "اختبار مندوب محمد", "delivery_collected": True})
        st_det, det20 = clients["delivery"].call(f"/api/orders/{oid_20}")
        record("الدليفري", "تسليم طلب دليفري عبر دور الدليفري وحفظ المندوب والتحصيل", st_del == 200 and det20["order"]["driver_name"] == "اختبار مندوب محمد" and det20["order"]["delivery_collected"] == 1, det20["order"]["driver_name"])

        # Cashier cannot cancel/return
        oid_1 = created_orders[0][1]["order_id"]
        st_no, _ = clients["cashier"].call(f"/api/orders/{oid_1}/status", "PATCH", {"status": "cancelled", "reason": "محاولة كاشير"})
        record("الصلاحيات", "منع الكاشير من إلغاء الطلبات", st_no == 403, f"HTTP {st_no}")

        # 13. Treasury / Cash Movements
        for kind, amt, desc in [
            ("expense", 150.0, "اختبار مصروف تشغيل فحم وغاز"),
            ("expense", 200.0, "اختبار مصروف مشتريات خضار يومي"),
            ("income", 100.0, "اختبار إيراد إضافي"),
            ("deposit", 300.0, "اختبار إيداع خزينة"),
            ("withdrawal", 250.0, "اختبار سحب خزينة"),
        ]:
            st, r = clients["accountant"].call("/api/cash-movements", "POST", {"kind": kind, "amount": amt, "description": desc})
            assert st == 201, f"cash movement failed: {r}"
        record("الخزينة", "تسجيل مصروفات وإيراد إضافي وإيداع وسحب خزينة", True, "5 حركات خزينة")

        # 14. Accounting Reconciliation & Shift Summary
        st, summary = clients["accountant"].call("/api/shifts/summary")
        st_r, rep = clients["accountant"].call("/api/reports/daily")
        # Independent DB check
        db = sqlite3.connect(TEST_DB)
        db_cash = db.execute("SELECT ROUND(COALESCE(SUM(total),0),2) FROM orders WHERE payment_method='cash' AND status NOT IN ('cancelled','returned')").fetchone()[0]
        db_elec = db.execute("SELECT ROUND(COALESCE(SUM(total),0),2) FROM orders WHERE payment_method<>'cash' AND status NOT IN ('cancelled','returned')").fetchone()[0]
        db_gross = db.execute("SELECT ROUND(COALESCE(SUM(subtotal),0),2) FROM orders WHERE status NOT IN ('cancelled','returned')").fetchone()[0]
        db_disc = db.execute("SELECT ROUND(COALESCE(SUM(discount),0),2) FROM orders WHERE status NOT IN ('cancelled','returned')").fetchone()[0]
        db_fee = db.execute("SELECT ROUND(COALESCE(SUM(delivery_fee),0),2) FROM orders WHERE status NOT IN ('cancelled','returned')").fetchone()[0]
        db_net = db.execute("SELECT ROUND(COALESCE(SUM(total),0),2) FROM orders WHERE status NOT IN ('cancelled','returned')").fetchone()[0]
        db_cogs = db.execute("SELECT ROUND(COALESCE(SUM(oi.cost_total),0),2) FROM order_items oi JOIN orders o ON o.id=oi.order_id WHERE o.status NOT IN ('cancelled','returned')").fetchone()[0]
        db_exp = 350.0
        db.close()

        expected_drawer = round(500.0 + db_cash + 400.0 - 600.0, 2)  # income(100)+deposit(300) - expense(350)+withdrawal(250)
        record("الخزينة", "مطابقة النقدية المتوقعة بالدرج (فصل الإلكتروني عن النقدي)", abs(summary["expected_cash"] - expected_drawer) < 1e-2 and abs(summary["other_sales"] - db_elec) < 1e-2, f"نقدي: {db_cash} | إلكتروني: {db_elec} | المتوقع بالدرج: {summary['expected_cash']}")
        eq_ok = (
            abs((db_gross - db_disc + db_fee) - rep["totals"]["net"]) < 1e-2
            and abs(rep["cost_of_goods_sold"] - db_cogs) < 1e-2
            and abs((rep["totals"]["net"] - rep["cost_of_goods_sold"]) - rep["gross_profit"]) < 1e-2
            and abs((rep["gross_profit"] - db_exp) - rep["net_profit"]) < 1e-2
        )
        record("المحاسبة", "المطابقة المحاسبية الكاملة للتقرير اليومي", eq_ok, f"قبل الخصم: {db_gross} | خصومات: {db_disc} | توصيل: {db_fee} | صافي: {db_net} | تكلفة: {db_cogs} | مجمل ربح: {rep['gross_profit']} | مصروفات: {rep['expenses']} | صافي ربح: {rep['net_profit']}")
        record("المحاسبة", "استبعاد الطلبات المرتجعة والملغاة من المبيعات", rep["totals"]["order_count"] == 17 and rep["totals"]["returns_count"] == 1 and rep["totals"]["cancelled_count"] == 2, f"نشط: {rep['totals']['order_count']} | ملغي: {rep['totals']['cancelled_count']} | مرتجع: {rep['totals']['returns_count']}")

        # Close shift with intentional -20 shortage to verify variance
        actual_close = round(expected_drawer - 20.0, 2)
        st, cls_res = clients["cashier"].call("/api/shifts/close", "POST", {"closing_cash": actual_close, "notes": "اختبار إقفال بعجز 20 جنيه"})
        record("الورديات", "إقفال الوردية وحساب عجز النقدية (-20 ج.م)", st == 200 and abs(cls_res["difference"] - (-20.0)) < 1e-2, cls_res)

        # 15. Complete RBAC Matrix Verification
        rbac_checks = [
            ("kitchen", "/api/reports/daily", 403),
            ("kitchen", "/api/orders", 403),
            ("kitchen", "/api/customers", 403),
            ("kitchen", "/api/shifts/summary", 403),
            ("kitchen", "/api/inventory", 403),
            ("kitchen", "/api/kitchen", 200),
            ("cashier", "/api/reports/daily", 403),
            ("cashier", "/api/inventory", 403),
            ("cashier", "/api/users", 403),
            ("cashier", "/api/orders", 200),
            ("inventory", "/api/reports/daily", 403),
            ("inventory", "/api/orders", 403),
            ("inventory", "/api/inventory", 200),
            ("accountant", "/api/reports/daily", 200),
            ("accountant", "/api/inventory", 200),
            ("accountant", "/api/shifts/summary", 200),
            ("accountant", "/api/audit-logs", 200),
            ("accountant", "/api/users", 403),
            ("delivery", "/api/reports/daily", 403),
            ("delivery", "/api/shifts/summary", 403),
            ("delivery", "/api/inventory", 403),
            ("delivery", "/api/orders", 200),
            ("manager", "/api/users", 403),
            ("manager", "/api/update/status", 403),
            ("manager", "/api/reports/daily", 200),
            ("admin", "/api/users", 200),
            ("admin", "/api/update/status", 200),
        ]
        failed_rbac = []
        for role, ep, expected_code in rbac_checks:
            st, _ = clients[role].call(ep)
            if st != expected_code:
                failed_rbac.append(f"{role} {ep}: got {st}, expected {expected_code}")
        record("الصلاحيات", f"اختبار مصفوفة الصلاحيات ({len(rbac_checks)} فحص)", len(failed_rbac) == 0, "; ".join(failed_rbac) if failed_rbac else "جميع الصلاحيات مطابقة 100%")

        # 16. Backup, Verify, and Restore Test
        st, bk = clients["manager"].call("/api/backup", "POST", {})
        bk_file = bk["file"]
        st_v, ver = clients["manager"].call(f"/api/backups/{bk_file}/verify")
        record("النسخ الاحتياطي", "إنشاء وفحص سلامة النسخة الاحتياطية", st == 200 and st_v == 200 and ver.get("ok") is True and ver["orders_count"] == 20, ver)

        # Restore backup to a separate temp DB and verify data matches
        restored_db = TEST_DIR / "restored_verify.db"
        shutil.copy2(TEST_BACKUPS / bk_file, restored_db)
        rc = sqlite3.connect(restored_db)
        r_integ = rc.execute("PRAGMA integrity_check").fetchone()[0]
        r_orders = rc.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        r_audit = rc.execute("SELECT COUNT(*) FROM audit_logs").fetchone()[0]
        rc.close()
        record("النسخ الاحتياطي", "استعادة النسخة في بيئة مستقلة والتحقق من البيانات", r_integ == "ok" and r_orders == 20 and r_audit > 30, f"integrity={r_integ}, orders={r_orders}, audit_logs={r_audit}")

        # 17. Customer history check (exclude cancelled #17 & returned #19)
        st, c1_det = clients["cashier"].call(f"/api/customers/{c1_id}")
        # c1 orders: #2, #3, #7, #20 = 4 active orders
        record("العملاء", "مراجعة سجل فواتير وإجمالي تعاملات العميل", st == 200 and c1_det["customer"]["orders_count"] == 4 and len(c1_det["addresses"]) == 1, f"الطلبات: {c1_det['customer']['orders_count']}, الإجمالي: {c1_det['customer']['total_spent']}")

        # 18. Save detailed results JSON
        summary_out = {
            "total": len(RESULTS),
            "passed": sum(1 for x in RESULTS if x["status"] == "ناجح"),
            "failed": sum(1 for x in RESULTS if x["status"] == "فاشل"),
            "results": RESULTS,
        }
        (TEST_DIR / "qa_results.json").write_text(json.dumps(summary_out, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n=== QA COMPLETE: {summary_out['passed']}/{summary_out['total']} PASSED, {summary_out['failed']} FAILED ===")
        return summary_out
    finally:
        httpd.shutdown()
        httpd.server_close()
        th.join(timeout=2)

if __name__ == "__main__":
    res = run_suite()
    sys.exit(0 if res["failed"] == 0 else 1)
