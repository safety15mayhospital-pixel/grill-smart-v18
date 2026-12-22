from __future__ import annotations
import hashlib, hmac, json, os, secrets, sqlite3, threading, mimetypes, re, time, shutil, tempfile, zipfile, urllib.request, urllib.error, ipaddress
from datetime import datetime, date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
BACKUP_DIR = Path(os.environ.get("GRILL_BACKUP_DIR", BASE_DIR / "backups"))
DATA_DIR.mkdir(exist_ok=True)
BACKUP_DIR.mkdir(exist_ok=True)
DB_PATH = Path(os.environ.get("GRILL_DB_PATH", DATA_DIR / "grill_smart.db"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
UPDATE_DIR = BASE_DIR / "updates"
UPDATE_DIR.mkdir(parents=True, exist_ok=True)
PENDING_UPDATE_ZIP = UPDATE_DIR / "pending-update.zip"
PENDING_UPDATE_META = UPDATE_DIR / "pending-update.json"
UPDATE_MAX_BYTES = 100 * 1024 * 1024
UPDATE_DOWNLOAD_LOCK = threading.Lock()
UPDATE_ALLOWED_ROOT_FILES = {"server.py", "requirements.txt", "start.bat", "firewall_private_network.bat", "README_AR.md", "TEST_REPORT_AR.md", "VERSION", "build_update_package.py"}
ROLE_LABELS = {"admin":"مدير النظام","manager":"مدير المحل","cashier":"الكاشير","kitchen":"المطبخ","inventory":"مسؤول المخزون","accountant":"المحاسب","delivery":"مسؤول الدليفري"}

SCHEMA = r"""
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'cashier',
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    sort_order INTEGER NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category_id INTEGER REFERENCES categories(id),
    name TEXT NOT NULL,
    price REAL NOT NULL DEFAULT 0 CHECK(price >= 0),
    cost REAL NOT NULL DEFAULT 0 CHECK(cost >= 0),
    sell_unit TEXT NOT NULL DEFAULT 'قطعة',
    is_weighted INTEGER NOT NULL DEFAULT 0,
    is_offer INTEGER NOT NULL DEFAULT 0,
    image_url TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_products_category ON products(category_id, active);
CREATE TABLE IF NOT EXISTS customers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    phone TEXT,
    address TEXT,
    area TEXT,
    notes TEXT,
    created_at TEXT NOT NULL,
    last_order_at TEXT,
    total_spent REAL NOT NULL DEFAULT 0,
    orders_count INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_customers_phone_unique ON customers(phone) WHERE phone IS NOT NULL AND phone <> '';
CREATE TABLE IF NOT EXISTS shifts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    opened_by INTEGER NOT NULL REFERENCES users(id),
    opened_at TEXT NOT NULL,
    opening_cash REAL NOT NULL DEFAULT 0,
    closed_by INTEGER REFERENCES users(id),
    closed_at TEXT,
    closing_cash REAL,
    expected_cash REAL,
    difference REAL,
    notes TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_one_open_shift ON shifts((1)) WHERE closed_at IS NULL;
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_no TEXT NOT NULL,
    daily_no INTEGER NOT NULL,
    order_date TEXT NOT NULL,
    order_type TEXT NOT NULL CHECK(order_type IN ('dine_in','takeaway','delivery','preorder')),
    customer_id INTEGER REFERENCES customers(id),
    customer_name TEXT,
    customer_phone TEXT,
    address TEXT,
    delivery_fee REAL NOT NULL DEFAULT 0,
    subtotal REAL NOT NULL,
    discount REAL NOT NULL DEFAULT 0,
    total REAL NOT NULL,
    payment_method TEXT NOT NULL DEFAULT 'cash',
    status TEXT NOT NULL DEFAULT 'new' CHECK(status IN ('new','preparing','ready','delivered','cancelled','returned')),
    notes TEXT,
    created_by INTEGER NOT NULL REFERENCES users(id),
    shift_id INTEGER REFERENCES shifts(id),
    created_at TEXT NOT NULL,
    cancelled_reason TEXT,
    client_request_id TEXT,
    UNIQUE(order_date, daily_no)
);
CREATE INDEX IF NOT EXISTS idx_orders_date ON orders(order_date, id);
CREATE INDEX IF NOT EXISTS idx_orders_status ON orders(status, created_at);
CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    product_id INTEGER REFERENCES products(id),
    name_snapshot TEXT NOT NULL,
    qty REAL NOT NULL CHECK(qty > 0),
    unit_price REAL NOT NULL CHECK(unit_price >= 0),
    line_total REAL NOT NULL,
    cost_total REAL,
    unit_snapshot TEXT NOT NULL DEFAULT 'قطعة',
    notes TEXT,
    modifiers_json TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS inventory_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    unit TEXT NOT NULL,
    stock REAL NOT NULL DEFAULT 0,
    min_stock REAL NOT NULL DEFAULT 0,
    unit_cost REAL NOT NULL DEFAULT 0,
    active INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    product_id INTEGER NOT NULL UNIQUE REFERENCES products(id) ON DELETE CASCADE,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS recipe_lines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    inventory_item_id INTEGER NOT NULL REFERENCES inventory_items(id),
    qty REAL NOT NULL CHECK(qty > 0),
    UNIQUE(recipe_id, inventory_item_id)
);
CREATE TABLE IF NOT EXISTS stock_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    inventory_item_id INTEGER NOT NULL REFERENCES inventory_items(id),
    movement_type TEXT NOT NULL,
    qty REAL NOT NULL,
    reference TEXT,
    note TEXT,
    created_by INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS suppliers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    phone TEXT,
    address TEXT,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS cash_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    shift_id INTEGER REFERENCES shifts(id),
    kind TEXT NOT NULL CHECK(kind IN ('expense','income','deposit','withdrawal')),
    amount REAL NOT NULL CHECK(amount > 0),
    description TEXT NOT NULL,
    created_by INTEGER NOT NULL REFERENCES users(id),
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(id),
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id TEXT,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
"""

def read_app_version():
    try:
        value=(BASE_DIR/"VERSION").read_text(encoding="utf-8").strip()
        return value if re.fullmatch(r"\d+\.\d+\.\d+", value) else "0.1.0"
    except OSError:
        return "0.1.0"


def version_tuple(value):
    if not isinstance(value, str) or not re.fullmatch(r"\d+\.\d+\.\d+", value.strip()):
        raise ValueError("رقم الإصدار يجب أن يكون بصيغة مثل 0.2.0")
    return tuple(int(x) for x in value.strip().split("."))


def validate_https_url(value):
    parsed=urlparse(str(value or "").strip())
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("رابط التحديث يجب أن يكون HTTPS صحيحًا")
    host=parsed.hostname.lower().rstrip(".")
    if host in ("localhost",) or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("لا يُسمح برابط تحديث محلي أو داخلي")
    try:
        address=ipaddress.ip_address(host)
        if not address.is_global: raise ValueError("لا يُسمح بعنوان IP خاص أو محلي كمصدر تحديث")
    except ValueError as exc:
        if "لا يُسمح" in str(exc): raise
    return parsed.geturl()


def fetch_update_manifest(manifest_url):
    url=validate_https_url(manifest_url)
    req=urllib.request.Request(url, headers={"User-Agent":"GrillSmart-Updater/1.0", "Accept":"application/json"})
    with urllib.request.urlopen(req, timeout=15) as response:
        validate_https_url(response.geturl())
        if response.status != 200: raise ValueError("تعذر الوصول إلى ملف تعريف التحديث")
        raw=response.read(65537)
    if len(raw)>65536: raise ValueError("ملف تعريف التحديث أكبر من الحجم المسموح")
    manifest=json.loads(raw.decode("utf-8"))
    if not isinstance(manifest,dict): raise ValueError("محتوى ملف التحديث غير صحيح")
    version=str(manifest.get("version", "")).strip()
    version_tuple(version)
    download_url=validate_https_url(manifest.get("download_url"))
    checksum=str(manifest.get("sha256", "")).lower().strip()
    if not re.fullmatch(r"[0-9a-f]{64}", checksum): raise ValueError("بصمة SHA-256 في ملف التحديث غير صحيحة")
    notes=str(manifest.get("release_notes", ""))[:2000]
    return {"version":version,"download_url":download_url,"sha256":checksum,"release_notes":notes}


def allowed_update_member(name):
    # Packages contain only application code and documentation. Data, backups and settings are never replaceable.
    if not name or "\\" in name or name.startswith("/") or ":" in name:
        return False
    parts=name.split("/")
    if any(x in ("", ".", "..") for x in parts):
        return False
    if len(parts)==1:
        return parts[0] in UPDATE_ALLOWED_ROOT_FILES
    if parts[0] in ("static", "templates", "tests") and len(parts)>=2:
        suffix=Path(parts[-1]).suffix.lower()
        return suffix in ({".js", ".css", ".html", ".py", ".md", ".json", ".bat", ".txt"})
    return False


def inspect_update_archive(zip_path):
    with zipfile.ZipFile(zip_path, "r") as archive:
        infos=[x for x in archive.infolist() if not x.is_dir()]
        if not infos or len(infos)>300: raise ValueError("حزمة التحديث فارغة أو تحتوي عدد ملفات غير مسموح")
        total=0; names=[]
        for info in infos:
            name=info.filename
            if not allowed_update_member(name): raise ValueError(f"مسار غير مسموح داخل حزمة التحديث: {name}")
            total += info.file_size
            if info.file_size > UPDATE_MAX_BYTES or total > UPDATE_MAX_BYTES: raise ValueError("حجم ملفات التحديث بعد فك الضغط أكبر من المسموح")
            names.append(name)
        if "server.py" not in names or "VERSION" not in names:
            raise ValueError("الحزمة لا تحتوي ملفات البرنامج الأساسية")
        return names


def download_and_stage_update(manifest):
    with UPDATE_DOWNLOAD_LOCK:
        return _download_and_stage_update_locked(manifest)


def _download_and_stage_update_locked(manifest):
    req=urllib.request.Request(manifest["download_url"], headers={"User-Agent":"GrillSmart-Updater/1.0"})
    tmp=UPDATE_DIR/"pending-update.download"
    digest=hashlib.sha256(); size=0
    try:
        with urllib.request.urlopen(req, timeout=45) as response, open(tmp,"wb") as out:
            validate_https_url(response.geturl())
            if response.status != 200: raise ValueError("تعذر تنزيل حزمة التحديث")
            while True:
                chunk=response.read(1024*1024)
                if not chunk: break
                size += len(chunk)
                if size > UPDATE_MAX_BYTES: raise ValueError("حزمة التحديث أكبر من 100 ميجابايت")
                digest.update(chunk);out.write(chunk)
        if digest.hexdigest()!=manifest["sha256"]: raise ValueError("فشل التحقق من سلامة حزمة التحديث (SHA-256)")
        names=inspect_update_archive(tmp)
        with zipfile.ZipFile(tmp,"r") as archive:
            version_content=archive.read("VERSION").decode("utf-8").strip()
        if version_content != manifest["version"]: raise ValueError("رقم الإصدار داخل الحزمة لا يطابق ملف التحديث")
        os.replace(tmp,PENDING_UPDATE_ZIP)
        metadata={"version":manifest["version"],"sha256":manifest["sha256"],"release_notes":manifest.get("release_notes", ""),"downloaded_at":now_iso(),"files":names}
        meta_tmp=PENDING_UPDATE_META.with_suffix(".json.tmp")
        meta_tmp.write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding="utf-8")
        os.replace(meta_tmp,PENDING_UPDATE_META)
        return metadata
    finally:
        try:tmp.unlink(missing_ok=True)
        except OSError:pass


def apply_pending_update():
    """Install a verified staged update at server startup; never extracts into data/ or backups/."""
    if not PENDING_UPDATE_ZIP.is_file() or not PENDING_UPDATE_META.is_file():
        return None
    metadata=json.loads(PENDING_UPDATE_META.read_text(encoding="utf-8"))
    expected=str(metadata.get("sha256", ""))
    digest=hashlib.sha256(PENDING_UPDATE_ZIP.read_bytes()).hexdigest()
    if not hmac.compare_digest(digest, expected):
        raise RuntimeError("تعذر تثبيت التحديث: بصمة الحزمة لا تطابق الملف المحفوظ")
    members=inspect_update_archive(PENDING_UPDATE_ZIP)
    with zipfile.ZipFile(PENDING_UPDATE_ZIP,"r") as archive:
        version_content=archive.read("VERSION").decode("utf-8").strip()
    if version_content != metadata.get("version"):
        raise RuntimeError("تعذر تثبيت التحديث: رقم الإصدار غير متطابق")

    # Create a consistent database snapshot before touching application files.
    if DB_PATH.exists():
        stamp=datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path=BACKUP_DIR/f"grill_smart_before_update_{stamp}.db"
        source=sqlite3.connect(DB_PATH,timeout=30)
        target=sqlite3.connect(backup_path)
        try: source.backup(target)
        finally: target.close();source.close()

    with tempfile.TemporaryDirectory(prefix="grill-update-",dir=UPDATE_DIR) as temp_name:
        staging=Path(temp_name)/"new";rollback=Path(temp_name)/"old";staging.mkdir();rollback.mkdir()
        with zipfile.ZipFile(PENDING_UPDATE_ZIP,"r") as archive:
            for name in members:
                destination=staging/name
                destination.parent.mkdir(parents=True,exist_ok=True)
                with archive.open(name) as src, open(destination,"wb") as dst:
                    shutil.copyfileobj(src,dst)
                if destination.suffix.lower()==".py":
                    compile(destination.read_text(encoding="utf-8"),str(destination),"exec")
        for name in members:
            current=BASE_DIR/name
            if current.is_file():
                old=rollback/name;old.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(current,old)
        replaced=[]
        try:
            for name in members:
                source=staging/name;destination=BASE_DIR/name
                destination.parent.mkdir(parents=True,exist_ok=True)
                temporary=destination.with_name(destination.name+".update-tmp")
                shutil.copy2(source,temporary);os.replace(temporary,destination);replaced.append(name)
        except Exception:
            for name in reversed(replaced):
                old=rollback/name;destination=BASE_DIR/name
                if old.exists():
                    restore=destination.with_name(destination.name+".rollback-tmp")
                    shutil.copy2(old,restore);os.replace(restore,destination)
                else:
                    try:destination.unlink(missing_ok=True)
                    except OSError:pass
            raise
    PENDING_UPDATE_ZIP.unlink(missing_ok=True)
    PENDING_UPDATE_META.unlink(missing_ok=True)
    print("تم تثبيت تحديث مشويات سمارت بنجاح:",metadata["version"])
    return metadata


def now_iso(): return datetime.now().astimezone().isoformat(timespec="seconds")
def today_iso(): return date.today().isoformat()
def password_hash(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    return salt.hex()+"$"+hashlib.pbkdf2_hmac("sha256",password.encode("utf-8"),salt,310_000).hex()
def password_matches(password, stored):
    try:
        salt,digest=stored.split("$",1)
        return hmac.compare_digest(password_hash(password,bytes.fromhex(salt)).split("$",1)[1],digest)
    except Exception: return False
def db():
    c=sqlite3.connect(DB_PATH,timeout=15,isolation_level=None);c.row_factory=sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON");c.execute("PRAGMA journal_mode=WAL");c.execute("PRAGMA busy_timeout=15000")
    return c
def audit(c,uid,action,entity,eid=None,details=None):
    c.execute("INSERT INTO audit_logs(user_id,action,entity,entity_id,details_json,created_at) VALUES(?,?,?,?,?,?)",(uid,action,entity,None if eid is None else str(eid),json.dumps(details or {},ensure_ascii=False),now_iso()))
def init_db():
    c=sqlite3.connect(DB_PATH,timeout=15);c.execute("PRAGMA foreign_keys=ON");c.executescript(SCHEMA)
    order_columns={row[1] for row in c.execute("PRAGMA table_info(orders)")}
    if "client_request_id" not in order_columns:c.execute("ALTER TABLE orders ADD COLUMN client_request_id TEXT")
    if "driver_name" not in order_columns:c.execute("ALTER TABLE orders ADD COLUMN driver_name TEXT")
    if "delivery_collected" not in order_columns:c.execute("ALTER TABLE orders ADD COLUMN delivery_collected INTEGER NOT NULL DEFAULT 0")
    if "delivered_at" not in order_columns:c.execute("ALTER TABLE orders ADD COLUMN delivered_at TEXT")
    c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_orders_client_request_id ON orders(client_request_id) WHERE client_request_id IS NOT NULL")
    supplier_columns={row[1] for row in c.execute("PRAGMA table_info(suppliers)")}
    if "balance" not in supplier_columns:c.execute("ALTER TABLE suppliers ADD COLUMN balance REAL NOT NULL DEFAULT 0")
    if "active" not in supplier_columns:c.execute("ALTER TABLE suppliers ADD COLUMN active INTEGER NOT NULL DEFAULT 1")
    if "created_at" not in supplier_columns:c.execute("ALTER TABLE suppliers ADD COLUMN created_at TEXT")
    inv_cols={row[1] for row in c.execute("PRAGMA table_info(inventory_items)")}
    if "expiry_date" not in inv_cols:c.execute("ALTER TABLE inventory_items ADD COLUMN expiry_date TEXT")
    if "production_date" not in inv_cols:c.execute("ALTER TABLE inventory_items ADD COLUMN production_date TEXT")
    c.execute("""CREATE TABLE IF NOT EXISTS price_alerts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        inventory_item_id INTEGER NOT NULL REFERENCES inventory_items(id) ON DELETE CASCADE,
        old_cost REAL NOT NULL,
        new_cost REAL NOT NULL,
        change_pct REAL NOT NULL,
        resolved INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS customer_addresses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        customer_id INTEGER NOT NULL REFERENCES customers(id) ON DELETE CASCADE,
        label TEXT NOT NULL DEFAULT 'العنوان',
        area TEXT,
        address TEXT NOT NULL,
        is_default INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL
    )""")
    defaults={"update_manifest_url":os.environ.get("GRILL_UPDATE_MANIFEST_URL", ""),"shop_name":"مشويات سمارت","shop_phone":"","shop_address":"","receipt_width":"80","menu_card_size":"auto","menu_columns":"auto","show_images":"1","theme":"light","whatsapp_template":"أهلاً بحضرتك ❤️\nشكراً لاختيارك {shop_name}.\nرقم طلبك: {order_no}\n{items}\nالإجمالي: {total} جنيه.\nنتمنى لحضرتك وجبة سعيدة 🌹"}
    for k,v in defaults.items(): c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)",(k,v))
    initial=None
    if c.execute("SELECT COUNT(*) FROM users").fetchone()[0]==0:
        initial=os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(12)
        c.execute("INSERT INTO users(username,password_hash,role,active,created_at) VALUES(?,?,?,?,?)",("admin",password_hash(initial),"admin",1,now_iso()))
        for i,name in enumerate(["المشويات","المقبلات","الإضافات","المشروبات","الوجبات والكومبو","العروض"]): c.execute("INSERT OR IGNORE INTO categories(name,sort_order) VALUES(?,?)",(name,i))
    c.commit();c.close();return initial
try:
    _installed_update=apply_pending_update()
except Exception as _update_error:
    print("تعذر تثبيت التحديث المجهز، سيستمر تشغيل الإصدار الحالي:",repr(_update_error))
APP_VERSION=read_app_version()
INITIAL_PASSWORD=init_db()
SESSIONS={};SESSION_LOCK=threading.Lock()

DEFAULT_INGREDIENT_CATALOG = {
    # اللحوم والدواجن الخام
    "لحم بقري مفروم": ("كجم", 320.0, 3.0),
    "دهن / لية ضاني": ("كجم", 220.0, 1.0),
    "منديل ضاني (طرب)": ("كجم", 260.0, 1.0),
    "لحم كباب / ريش ضاني خام": ("كجم", 420.0, 2.0),
    "صدور / أوراك دجاج خام": ("كجم", 170.0, 3.0),
    "فراخ كاملة خام": ("حبة", 130.0, 5.0),
    "كبدة / سجق بلدي خام": ("كجم", 240.0, 2.0),
    # الخضار والأعشاب الطازجة
    "بصل": ("كجم", 18.0, 5.0),
    "طماطم": ("كجم", 15.0, 5.0),
    "ثوم": ("كجم", 60.0, 1.0),
    "فلفل رومي / حار": ("كجم", 25.0, 2.0),
    "بقدونس وشبت": ("حزمة", 3.0, 10.0),
    "خيار وجرجير": ("كجم", 20.0, 2.0),
    "ليمون": ("كجم", 35.0, 1.0),
    # التوابل والزيوت والسوائل
    "ملح": ("كجم", 10.0, 2.0),
    "فلفل أسود": ("كجم", 320.0, 0.25),
    "كمون": ("كجم", 280.0, 0.25),
    "كزبرة ناشفة": ("كجم", 160.0, 0.25),
    "بابريكا": ("كجم", 220.0, 0.25),
    "سبع بهارات / بهارات مشويات": ("كجم", 240.0, 0.25),
    "زيت نباتي": ("لتر", 75.0, 3.0),
    "خل أبيض": ("لتر", 20.0, 2.0),
    "زبادي": ("كجم", 65.0, 1.0),
    "طحينة خام": ("كجم", 140.0, 1.0),
    "سمنة / زبدة": ("كجم", 180.0, 1.0),
    # النشويات والخبز والمشروبات والتشغيل
    "أرز بسمتي": ("كجم", 75.0, 5.0),
    "عيش بلدي": ("رغيف", 2.5, 25.0),
    "كانز بيبسي": ("علبة", 15.0, 12.0),
    "زجاجة مياه معدنية": ("زجاجة", 6.0, 12.0),
    "عبوة عصير": ("علبة", 18.0, 8.0),
    "فحم شوي": ("كجم", 35.0, 10.0),
    "علب تغليف": ("قطعة", 4.0, 30.0),
}

def _scale_lines(lines, factor):
    out = []
    for nm, q in lines:
        val = round(float(q) * float(factor), 3)
        if val > 0:
            out.append((nm, val))
    return out

def guess_default_recipe_lines(name, is_offer=False, is_weighted=False):
    n = (name or "").lower()
    # تحضير 1 كجم كفتة مشوية حقيقية
    kofta_1kg = [
        ("لحم بقري مفروم", 0.85), ("دهن / لية ضاني", 0.15),
        ("بصل", 0.15), ("بقدونس وشبت", 1.0),
        ("ملح", 0.015), ("فلفل أسود", 0.006), ("سبع بهارات / بهارات مشويات", 0.008),
        ("فحم شوي", 0.15),
    ]
    # تحضير 1 كجم شيش طاووق خام بالتتبيلة الحقيقية
    shish_1kg = [
        ("صدور / أوراك دجاج خام", 1.0), ("زبادي", 0.10),
        ("زيت نباتي", 0.03), ("خل أبيض", 0.02), ("ثوم", 0.015),
        ("فلفل رومي / حار", 0.12), ("بصل", 0.10),
        ("ملح", 0.015), ("بابريكا", 0.008), ("فلفل أسود", 0.005), ("كمون", 0.004),
        ("فحم شوي", 0.15),
    ]
    # تحضير 1 كجم كباب / ريش ضاني بالتتبيلة الحقيقية
    kebab_1kg = [
        ("لحم كباب / ريش ضاني خام", 1.0), ("بصل", 0.15), ("طماطم", 0.08),
        ("زيت نباتي", 0.03), ("خل أبيض", 0.02), ("ليمون", 0.03),
        ("ملح", 0.015), ("فلفل أسود", 0.006), ("سبع بهارات / بهارات مشويات", 0.006),
        ("فحم شوي", 0.20),
    ]
    # تحضير رغيف حواوشي بلدي حقيقي
    hawawshi_1 = [
        ("لحم بقري مفروم", 0.10), ("دهن / لية ضاني", 0.02),
        ("بصل", 0.04), ("فلفل رومي / حار", 0.025), ("بقدونس وشبت", 0.25),
        ("ملح", 0.003), ("فلفل أسود", 0.001), ("سبع بهارات / بهارات مشويات", 0.002),
        ("عيش بلدي", 1.0), ("زيت نباتي", 0.01),
    ]
    # تحضير طبق سلطة طحينة حقيقي
    tahina_bowl = [
        ("طحينة خام", 0.06), ("ثوم", 0.005), ("ليمون", 0.015), ("خل أبيض", 0.01),
        ("ملح", 0.002), ("كمون", 0.002), ("زيت نباتي", 0.005),
    ]
    # تحضير طبق سلطة خضراء بلدي حقيقي
    salad_bowl = [
        ("طماطم", 0.10), ("خيار وجرجير", 0.08), ("بصل", 0.03), ("فلفل رومي / حار", 0.02),
        ("بقدونس وشبت", 0.25), ("ليمون", 0.015), ("خل أبيض", 0.01), ("ملح", 0.002), ("كمون", 0.001),
    ]
    # تحضير طبق أرز بسمتي حقيقي
    rice_portion = [
        ("أرز بسمتي", 0.12), ("سمنة / زبدة", 0.012), ("بصل", 0.02),
        ("ملح", 0.003), ("سبع بهارات / بهارات مشويات", 0.002),
    ]

    def _merge(parts):
        m = {}
        for nm, q in parts:
            m[nm] = round(m.get(nm, 0.0) + float(q), 3)
        return [(k, v) for k, v in m.items() if v > 0]

    # العروض (Family / Mixed Offers)
    if is_offer or any(k in n for k in ("عرض", "عيلة", "عائلة", "صينية", "وليمة", "مكس", "مشكل")):
        if any(k in n for k in ("فراخ", "دجاج")):
            return _merge([
                ("فراخ كاملة خام", 1.0), ("زبادي", 0.08), ("زيت نباتي", 0.04), ("خل أبيض", 0.03),
                ("ثوم", 0.02), ("ليمون", 0.04), ("بابريكا", 0.008),
                *_scale_lines(kofta_1kg, 0.35),
                *_scale_lines(rice_portion, 3),
                ("عيش بلدي", 6.0), *tahina_bowl, *salad_bowl, ("علب تغليف", 2.0),
            ])
        return _merge([
            *_scale_lines(kofta_1kg, 0.45),
            *_scale_lines(shish_1kg, 0.30),
            *_scale_lines(kebab_1kg, 0.20),
            *_scale_lines(rice_portion, 2),
            ("عيش بلدي", 6.0), *tahina_bowl, *salad_bowl, ("علب تغليف", 2.0),
        ])

    # الوجبات والكومبو
    if any(k in n for k in ("وجبة", "كومبو", "بوكس")):
        if any(k in n for k in ("شيش", "طاووق")):
            return _merge([*_scale_lines(shish_1kg, 0.25), *rice_portion, ("عيش بلدي", 2.0), *tahina_bowl, ("علب تغليف", 1.0)])
        if "حواوشي" in n:
            return _merge([*hawawshi_1, *tahina_bowl, ("كانز بيبسي", 1.0), ("علب تغليف", 1.0)])
        if any(k in n for k in ("كباب", "ريش", "ضاني")):
            return _merge([*_scale_lines(kebab_1kg, 0.25), *rice_portion, ("عيش بلدي", 2.0), *tahina_bowl, *salad_bowl, ("علب تغليف", 1.0)])
        return _merge([*_scale_lines(kofta_1kg, 0.25), *rice_portion, ("عيش بلدي", 2.0), *tahina_bowl, *salad_bowl, ("علب تغليف", 1.0)])

    # الأصناف الفردية
    if "طرب" in n:
        f = 1.0 if is_weighted else 0.25
        return _merge([*_scale_lines(kofta_1kg, f), ("منديل ضاني (طرب)", round(0.18 * f, 3))])
    if "كفتة" in n:
        return _scale_lines(kofta_1kg, 1.0 if is_weighted else 0.25)
    if any(k in n for k in ("كباب", "ريش", "ضاني", "ستيك", "نيفة")):
        return _scale_lines(kebab_1kg, 1.0 if is_weighted else 0.25)
    if any(k in n for k in ("شيش", "طاووق")):
        return _scale_lines(shish_1kg, 1.0 if is_weighted else 0.25)
    if any(k in n for k in ("فراخ", "دجاج")):
        return _merge([
            ("فراخ كاملة خام", 1.0), ("زبادي", 0.08), ("زيت نباتي", 0.04), ("خل أبيض", 0.025),
            ("بصل", 0.12), ("طماطم", 0.08), ("ثوم", 0.02), ("ليمون", 0.03),
            ("ملح", 0.015), ("فلفل أسود", 0.005), ("بابريكا", 0.008), ("سبع بهارات / بهارات مشويات", 0.006),
            ("فحم شوي", 0.20),
        ])
    if "حواوشي" in n:
        return hawawshi_1
    if any(k in n for k in ("كبدة", "سجق", "ممبار")):
        f = 1.0 if is_weighted else 0.20
        parts = [("كبدة / سجق بلدي خام", f), ("ثوم", round(0.02 * f, 3)), ("فلفل رومي / حار", round(0.08 * f, 3)), ("زيت نباتي", round(0.03 * f, 3)), ("ملح", round(0.01 * f, 3)), ("كمون", round(0.005 * f, 3)), ("كزبرة ناشفة", round(0.005 * f, 3))]
        if not is_weighted:
            parts.append(("عيش بلدي", 1.0))
        return _merge(parts)
    if "طحينة" in n:
        return tahina_bowl
    if any(k in n for k in ("ثومية", "صوص", "مايونيز")):
        return [("زبادي", 0.04), ("ثوم", 0.008), ("زيت نباتي", 0.015), ("ليمون", 0.01), ("خل أبيض", 0.005), ("ملح", 0.002)]
    if any(k in n for k in ("سلطة", "بابا غنوج", "خضار")):
        return salad_bowl
    if any(k in n for k in ("أرز", "ارز", "رز")):
        return rice_portion
    if any(k in n for k in ("عيش", "خبز")):
        return [("عيش بلدي", 1.0)]
    if any(k in n for k in ("بيبسي", "كولا", "سفن", "فانتا", "كانز", "غازي")):
        return [("كانز بيبسي", 1.0)]
    if any(k in n for k in ("مياه", "ميه", "ماء")):
        return [("زجاجة مياه معدنية", 1.0)]
    if "عصير" in n:
        return [("عبوة عصير", 1.0)]
    if is_weighted:
        return kofta_1kg
    return _merge([*_scale_lines(kofta_1kg, 0.2), ("عيش بلدي", 1.0), ("علب تغليف", 1.0)])

def calculate_item_cost(c,pid,qty,fallback):
    recipe=c.execute("SELECT id FROM recipes WHERE product_id=?",(pid,)).fetchone()
    if not recipe:return fallback*qty
    lines=c.execute("SELECT rl.qty,ii.unit_cost FROM recipe_lines rl JOIN inventory_items ii ON ii.id=rl.inventory_item_id WHERE rl.recipe_id=?",(recipe["id"],)).fetchall()
    return round(sum(float(x["qty"])*float(x["unit_cost"]) for x in lines)*qty, 2)

def deduct_recipe_stock(c,pid,qty,order_no,uid):
    recipe=c.execute("SELECT id FROM recipes WHERE product_id=?",(pid,)).fetchone()
    if not recipe:return
    rows=c.execute("SELECT rl.inventory_item_id,rl.qty,ii.name,ii.stock FROM recipe_lines rl JOIN inventory_items ii ON ii.id=rl.inventory_item_id WHERE rl.recipe_id=?",(recipe["id"],)).fetchall()
    for x in rows:
        needed=float(x["qty"])*qty
        if float(x["stock"])<needed: raise ValueError(f"الرصيد غير كافٍ من {x['name']} (المتاح {x['stock']} والمطلوب {needed})")
    for x in rows:
        needed=float(x["qty"])*qty;c.execute("UPDATE inventory_items SET stock=stock-?,updated_at=? WHERE id=?",(needed,now_iso(),x["inventory_item_id"]))
        c.execute("INSERT INTO stock_movements(inventory_item_id,movement_type,qty,reference,note,created_by,created_at) VALUES(?,?,?,?,?,?,?)",(x["inventory_item_id"],"sale_out",-needed,order_no,"خصم وصفة من عملية بيع",uid,now_iso()))

class Handler(BaseHTTPRequestHandler):
    server_version="GrillSmart/0.2.1"
    def log_message(self,fmt,*args): print("[%s] %s"%(self.log_date_time_string(),fmt%args))
    def body(self):
        try:
            n=int(self.headers.get("Content-Length",0));raw=self.rfile.read(min(n,2*1024*1024))
            return json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:return {}
    def send(self,status,obj,headers=None):
        data=json.dumps(obj,ensure_ascii=False).encode("utf-8")
        self.send_response(status);self.send_header("Content-Type","application/json; charset=utf-8");self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store")
        if headers:
            for k,v in headers.items():self.send_header(k,v)
        self.end_headers();self.wfile.write(data)
    def send_file(self,path,content_type,download=None):
        data=Path(path).read_bytes();self.send_response(200);self.send_header("Content-Type",content_type);self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store")
        if download:self.send_header("Content-Disposition",f'attachment; filename="{download}"')
        self.end_headers();self.wfile.write(data)
    def get_user(self,c):
        token=None
        for part in self.headers.get("Cookie","").split(";"):
            if part.strip().startswith("grill_session="):token=part.strip().split("=",1)[1]
        with SESSION_LOCK: uid=SESSIONS.get(token)
        if not uid:return None
        return c.execute("SELECT id,username,role FROM users WHERE id=? AND active=1",(uid,)).fetchone()
    def require(self,c,roles=None):
        u=self.get_user(c)
        if not u:return None,(401,{"error":"يلزم تسجيل الدخول"})
        if roles and u["role"] not in roles and u["role"]!="admin":return None,(403,{"error":"ليس لديك صلاحية لتنفيذ هذه العملية"})
        return u,None
    def do_GET(self):self.route()
    def do_POST(self):self.route()
    def do_PUT(self):self.route()
    def do_PATCH(self):self.route()
    def do_DELETE(self):self.route()
    def route(self):
        parsed=urlparse(self.path);path=unquote(parsed.path);method=self.command;query=parse_qs(parsed.query);c=None
        try:
            if path=="/" and method=="GET":
                html=(BASE_DIR/"templates"/"index.html").read_text(encoding="utf-8").replace("{{ url_for('static', filename='style.css') }}","/static/style.css").replace("{{ url_for('static', filename='app.js') }}","/static/app.js")
                data=html.encode("utf-8");self.send_response(200);self.send_header("Content-Type","text/html; charset=utf-8");self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data);return
            if path.startswith("/static/") and method=="GET":
                rel=path.removeprefix("/static/");fp=(BASE_DIR/"static"/rel).resolve()
                if fp.parent!=(BASE_DIR/"static").resolve() or not fp.is_file():self.send(404,{"error":"الملف غير موجود"});return
                self.send_file(fp,mimetypes.guess_type(str(fp))[0] or "application/octet-stream");return
            c=db();data=self.body() if method in ("POST","PUT","PATCH","DELETE") else {}
            if path=="/api/health" and method=="GET":self.send(200,{"status":"ok","database":"connected","time":now_iso()});return
            if path=="/api/me" and method=="GET":
                u=self.get_user(c);self.send(200,{"user":({"id":u["id"],"username":u["username"],"role":u["role"],"role_label":ROLE_LABELS.get(u["role"])} if u else None)});return
            if path=="/api/login" and method=="POST":
                username=str(data.get("username","")).strip();password=str(data.get("password",""));u=c.execute("SELECT * FROM users WHERE username=? AND active=1",(username,)).fetchone()
                if not username or not password:self.send(400,{"error":"اكتب اسم المستخدم وكلمة المرور"});return
                if not u or not password_matches(password,u["password_hash"]):self.send(401,{"error":"اسم المستخدم أو كلمة المرور غير صحيحة"});return
                token=secrets.token_urlsafe(32)
                with SESSION_LOCK:SESSIONS[token]=u["id"]
                audit(c,u["id"],"login","user",u["id"]);self.send(200,{"ok":True,"user":{"id":u["id"],"username":u["username"],"role":u["role"],"role_label":ROLE_LABELS.get(u["role"])}},{"Set-Cookie":f"grill_session={token}; Path=/; HttpOnly; SameSite=Lax"});return
            if path=="/api/logout" and method=="POST":
                u=self.get_user(c);token=None
                for part in self.headers.get("Cookie","").split(";"):
                    if part.strip().startswith("grill_session="):token=part.strip().split("=",1)[1]
                if token:
                    with SESSION_LOCK:SESSIONS.pop(token,None)
                if u:audit(c,u["id"],"logout","user",u["id"])
                self.send(200,{"ok":True},{"Set-Cookie":"grill_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"});return

            # All remaining routes require a logged-in user.
            u,err=self.require(c)
            if err:self.send(*err);return
            uid=u["id"]
            if path=="/api/update/status" and method=="GET":
                _,e=self.require(c,{"admin"})
                if e:self.send(*e);return
                configured=c.execute("SELECT value FROM settings WHERE key='update_manifest_url'").fetchone()
                pending=json.loads(PENDING_UPDATE_META.read_text(encoding="utf-8")) if PENDING_UPDATE_META.exists() else None
                self.send(200,{"current_version":APP_VERSION,"manifest_url":configured[0] if configured else "","pending_update":pending});return
            if path=="/api/update/source" and method=="PUT":
                _,e=self.require(c,{"admin"})
                if e:self.send(*e);return
                raw=str(data.get("manifest_url","")).strip()
                if raw:
                    try:raw=validate_https_url(raw)
                    except ValueError as ex:self.send(400,{"error":str(ex)});return
                c.execute("INSERT INTO settings(key,value) VALUES('update_manifest_url',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(raw,))
                audit(c,uid,"update_source","settings",None,{"configured":bool(raw)})
                self.send(200,{"ok":True,"configured":bool(raw)});return
            if path=="/api/update/check" and method=="POST":
                _,e=self.require(c,{"admin"})
                if e:self.send(*e);return
                row=c.execute("SELECT value FROM settings WHERE key='update_manifest_url'").fetchone();manifest_url=row[0] if row else ""
                if not manifest_url:self.send(400,{"error":"أضف رابط ملف التحديث HTTPS أولاً"});return
                try:
                    manifest=fetch_update_manifest(manifest_url)
                    if version_tuple(manifest["version"])<=version_tuple(APP_VERSION):
                        self.send(200,{"available":False,"current_version":APP_VERSION,"latest_version":manifest["version"],"message":"البرنامج محدث بالفعل"});return
                    metadata=download_and_stage_update(manifest)
                    audit(c,uid,"stage_update","application",manifest["version"],{"sha256":manifest["sha256"]})
                    self.send(200,{"available":True,"staged":True,"current_version":APP_VERSION,"latest_version":manifest["version"],"release_notes":manifest.get("release_notes",""),"message":"تم تنزيل التحديث والتحقق منه. سيُثبت تلقائيًا عند إعادة تشغيل السيرفر."});return
                except (ValueError,urllib.error.URLError,urllib.error.HTTPError,json.JSONDecodeError) as ex:
                    self.send(502,{"error":"فشل فحص التحديث: "+str(ex)});return
            if path=="/api/bootstrap" and method=="GET":
                cats=[dict(x) for x in c.execute("SELECT * FROM categories WHERE active=1 ORDER BY sort_order,id")]
                prods=[dict(x) for x in c.execute("SELECT * FROM products WHERE active=1 ORDER BY category_id,id")]
                settings={x["key"]:x["value"] for x in c.execute("SELECT key,value FROM settings")}
                shift=c.execute("SELECT * FROM shifts WHERE closed_at IS NULL ORDER BY id DESC LIMIT 1").fetchone()
                self.send(200,{"user":{"id":u["id"],"username":u["username"],"role":u["role"],"role_label":ROLE_LABELS.get(u["role"])},"categories":cats,"products":prods,"settings":settings,"open_shift":dict(shift) if shift else None});return
            if path=="/api/products" and method=="GET":
                self.send(200,{"items":[dict(x) for x in c.execute("SELECT p.*,cat.name category_name FROM products p LEFT JOIN categories cat ON cat.id=p.category_id WHERE p.active=1 ORDER BY cat.sort_order,p.name")]});return
            if path=="/api/categories" and method=="POST":
                _,e=self.require(c,{"manager"})
                if e:self.send(*e);return
                name=str(data.get("name","")).strip()
                if not name:self.send(400,{"error":"اسم القسم مطلوب"});return
                cur=c.execute("INSERT INTO categories(name,sort_order) VALUES(?,?)",(name,int(data.get("sort_order",0))));audit(c,uid,"create","category",cur.lastrowid,{"name":name});self.send(201,{"id":cur.lastrowid,"name":name});return
            if path=="/api/products" and method=="POST":
                _,e=self.require(c,{"manager"})
                if e:self.send(*e);return
                name=str(data.get("name","")).strip()
                try:price=float(data.get("price",0));cost=float(data.get("cost",0));cat=int(data["category_id"]) if data.get("category_id") not in (None,"") else None
                except Exception:self.send(400,{"error":"راجع السعر والقسم"});return
                if not name or price<0 or cost<0:self.send(400,{"error":"اسم الصنف والسعر الصحيح مطلوبان"});return
                cur=c.execute("INSERT INTO products(category_id,name,price,cost,sell_unit,is_weighted,is_offer,image_url,created_at) VALUES(?,?,?,?,?,?,?,?,?)",(cat,name,price,cost,str(data.get("sell_unit") or "قطعة"),int(bool(data.get("is_weighted"))),int(bool(data.get("is_offer"))),str(data.get("image_url") or "").strip() or None,now_iso()))
                audit(c,uid,"create","product",cur.lastrowid,{"name":name,"price":price});self.send(201,{"id":cur.lastrowid,"name":name});return
            m=re.fullmatch(r"/api/products/(\d+)",path)
            if m and method=="PUT":
                _,e=self.require(c,{"manager"})
                if e:self.send(*e);return
                pid=int(m.group(1));old=c.execute("SELECT * FROM products WHERE id=? AND active=1",(pid,)).fetchone()
                if not old:self.send(404,{"error":"الصنف غير موجود"});return
                name=str(data.get("name",old["name"])).strip()
                try:price=float(data.get("price",old["price"]));cost=float(data.get("cost",old["cost"]));cat=int(data.get("category_id",old["category_id"])) if data.get("category_id",old["category_id"]) not in (None,"") else None
                except Exception:self.send(400,{"error":"بيانات السعر أو القسم غير صحيحة"});return
                if not name or price<0 or cost<0:self.send(400,{"error":"راجع اسم الصنف والسعر"});return
                c.execute("UPDATE products SET category_id=?,name=?,price=?,cost=?,sell_unit=?,is_weighted=?,is_offer=?,image_url=? WHERE id=?",(cat,name,price,cost,str(data.get("sell_unit",old["sell_unit"])),int(bool(data.get("is_weighted",old["is_weighted"]))),int(bool(data.get("is_offer",old["is_offer"]))),str(data.get("image_url",old["image_url"]) or "").strip() or None,pid));audit(c,uid,"update","product",pid,{"name":name,"price":price});self.send(200,{"ok":True});return
            if m and method=="DELETE":
                _,e=self.require(c,{"manager"})
                if e:self.send(*e);return
                pid=int(m.group(1));c.execute("UPDATE products SET active=0 WHERE id=?",(pid,));audit(c,uid,"disable","product",pid);self.send(200,{"ok":True});return
            if path=="/api/customers" and method=="GET":
                _,e=self.require(c,{"cashier","manager","accountant","delivery"})
                if e:self.send(*e);return
                raw_q=query.get("q",[""])[0].strip();q="%"+raw_q+"%";rows=c.execute("""SELECT DISTINCT cu.* FROM customers cu LEFT JOIN customer_addresses ca ON ca.customer_id=cu.id WHERE cu.name LIKE ? OR cu.phone LIKE ? OR cu.code LIKE ? OR COALESCE(cu.area,'') LIKE ? OR COALESCE(cu.address,'') LIKE ? OR COALESCE(ca.area,'') LIKE ? OR COALESCE(ca.address,'') LIKE ? ORDER BY cu.id DESC LIMIT 200""",(q,q,q,q,q,q,q));items=[]
                for x in rows:
                    d=dict(x)
                    extra_addrs=[dict(a) for a in c.execute("SELECT id,label,area,address,is_default FROM customer_addresses WHERE customer_id=? ORDER BY is_default DESC,id DESC",(d["id"],))]
                    d["addresses"]=extra_addrs
                    items.append(d)
                self.send(200,{"items":items});return
            m=re.fullmatch(r"/api/customers/(\d+)",path)
            if m and method=="GET":
                _,e=self.require(c,{"cashier","manager","accountant","delivery"})
                if e:self.send(*e);return
                cid=int(m.group(1));cust=c.execute("SELECT * FROM customers WHERE id=?",(cid,)).fetchone()
                if not cust:self.send(404,{"error":"العميل غير موجود"});return
                addrs=[dict(x) for x in c.execute("SELECT * FROM customer_addresses WHERE customer_id=? ORDER BY is_default DESC,id DESC",(cid,))]
                orders=[]
                for ox in c.execute("SELECT id,order_no,order_date,order_type,total,payment_method,status,notes,address,created_at FROM orders WHERE customer_id=? ORDER BY id DESC LIMIT 50",(cid,)):
                    od=dict(ox)
                    od["items"]=[dict(it) for it in c.execute("SELECT product_id,name_snapshot AS product_name,qty,unit_price,line_total FROM order_items WHERE order_id=?",(od["id"],))]
                    orders.append(od)
                self.send(200,{"customer":dict(cust),"addresses":addrs,"orders":orders});return
            if m and method=="PUT":
                _,e=self.require(c,{"cashier","manager"})
                if e:self.send(*e);return
                cid=int(m.group(1));old=c.execute("SELECT * FROM customers WHERE id=?",(cid,)).fetchone()
                if not old:self.send(404,{"error":"العميل غير موجود"});return
                name=str(data.get("name",old["name"])).strip();phone=str(data.get("phone",old["phone"] or "")).strip() or None
                if not name:self.send(400,{"error":"اسم العميل مطلوب"});return
                if phone and phone!=old["phone"]:
                    exists=c.execute("SELECT id,code,name FROM customers WHERE phone=? AND id<>?",(phone,cid)).fetchone()
                    if exists:self.send(409,{"error":"رقم الهاتف مسجل بالفعل لعميل آخر","existing":dict(exists)});return
                c.execute("UPDATE customers SET name=?,phone=?,area=?,address=?,notes=? WHERE id=?",(name,phone,str(data.get("area",old["area"] or "")).strip(),str(data.get("address",old["address"] or "")).strip(),str(data.get("notes",old["notes"] or "")).strip(),cid))
                audit(c,uid,"update","customer",cid,{"name":name});self.send(200,{"ok":True});return
            m=re.fullmatch(r"/api/customers/(\d+)/addresses",path)
            if m and method=="POST":
                _,e=self.require(c,{"cashier","manager"})
                if e:self.send(*e);return
                cid=int(m.group(1))
                if not c.execute("SELECT id FROM customers WHERE id=?",(cid,)).fetchone():self.send(404,{"error":"العميل غير موجود"});return
                addr=str(data.get("address") or "").strip();area=str(data.get("area") or "").strip();label=str(data.get("label") or "عنوان إضافي").strip()
                if not addr:self.send(400,{"error":"العنوان مطلوب"});return
                is_default=1 if data.get("is_default") else 0
                if is_default:c.execute("UPDATE customer_addresses SET is_default=0 WHERE customer_id=?",(cid,))
                cur=c.execute("INSERT INTO customer_addresses(customer_id,label,area,address,is_default,created_at) VALUES(?,?,?,?,?,?)",(cid,label,area,addr,is_default,now_iso()))
                audit(c,uid,"add_address","customer",cid,{"label":label,"area":area});self.send(201,{"ok":True,"id":cur.lastrowid});return
            if path=="/api/users" and method=="GET":
                _,e=self.require(c,{"admin"})
                if e:self.send(*e);return
                self.send(200,{"items":[{"id":x["id"],"username":x["username"],"role":x["role"],"role_label":ROLE_LABELS.get(x["role"]),"active":x["active"],"created_at":x["created_at"]} for x in c.execute("SELECT id,username,role,active,created_at FROM users ORDER BY id")]});return
            if path=="/api/users" and method=="POST":
                _,e=self.require(c,{"admin"})
                if e:self.send(*e);return
                username=str(data.get("username") or "").strip();password=str(data.get("password") or "");role=str(data.get("role") or "cashier")
                if len(username)<3 or len(password)<8 or role not in ROLE_LABELS:self.send(400,{"error":"اسم المستخدم 3 أحرف على الأقل، وكلمة المرور 8 أحرف على الأقل، واختر دورًا صحيحًا."});return
                if c.execute("SELECT id FROM users WHERE username=?",(username,)).fetchone():self.send(409,{"error":"اسم المستخدم مسجل بالفعل"});return
                cur=c.execute("INSERT INTO users(username,password_hash,role,active,created_at) VALUES(?,?,?,?,?)",(username,password_hash(password),role,1,now_iso()));audit(c,uid,"create","user",cur.lastrowid,{"username":username,"role":role});self.send(201,{"id":cur.lastrowid,"username":username});return
            m=re.fullmatch(r"/api/users/(\d+)/active",path)
            if m and method=="PATCH":
                _,e=self.require(c,{"admin"})
                if e:self.send(*e);return
                target=int(m.group(1));active=1 if data.get("active") else 0
                target_user=c.execute("SELECT id,role,active FROM users WHERE id=?",(target,)).fetchone()
                if not target_user:self.send(404,{"error":"المستخدم غير موجود"});return
                if target==uid and not active:self.send(400,{"error":"لا يمكنك إيقاف حسابك أثناء استخدامه"});return
                if target_user["role"]=="admin" and active==0 and c.execute("SELECT COUNT(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]<=1:self.send(409,{"error":"لا يمكن إيقاف آخر مدير نظام نشط"});return
                c.execute("UPDATE users SET active=? WHERE id=?",(active,target));audit(c,uid,"user_active_change","user",target,{"active":active});self.send(200,{"ok":True});return
            if path=="/api/password" and method=="PUT":
                old=str(data.get("old_password") or "");new=str(data.get("new_password") or "")
                full=c.execute("SELECT password_hash FROM users WHERE id=?",(uid,)).fetchone()
                if not password_matches(old,full["password_hash"]):self.send(400,{"error":"كلمة المرور الحالية غير صحيحة"});return
                if len(new)<8:self.send(400,{"error":"كلمة المرور الجديدة يجب ألا تقل عن 8 أحرف"});return
                c.execute("UPDATE users SET password_hash=? WHERE id=?",(password_hash(new),uid));audit(c,uid,"password_change","user",uid);self.send(200,{"ok":True});return
            if path=="/api/customers" and method=="POST":
                _,e=self.require(c,{"cashier","manager","delivery"})
                if e:self.send(*e);return
                name=str(data.get("name","")).strip();phone=str(data.get("phone","")).strip() or None
                if not name:self.send(400,{"error":"اسم العميل مطلوب"});return
                if phone:
                    exists=c.execute("SELECT id,code,name FROM customers WHERE phone=?",(phone,)).fetchone()
                    if exists:self.send(409,{"error":"رقم الهاتف مسجل بالفعل","existing":dict(exists)});return
                code="C"+datetime.now().strftime("%y%m%d%H%M%S")+secrets.token_hex(2).upper()
                cur=c.execute("INSERT INTO customers(code,name,phone,address,area,notes,created_at) VALUES(?,?,?,?,?,?,?)",(code,name,phone,str(data.get("address") or "").strip(),str(data.get("area") or "").strip(),str(data.get("notes") or "").strip(),now_iso()));audit(c,uid,"create","customer",cur.lastrowid,{"code":code,"name":name});self.send(201,{"id":cur.lastrowid,"code":code});return
            if path=="/api/orders" and method=="POST":
                _,e=self.require(c,{"cashier","manager"})
                if e:self.send(*e);return
                items=data.get("items")
                if not isinstance(items,list) or not items:self.send(400,{"error":"أضف صنفًا واحدًا على الأقل"});return
                typ=str(data.get("order_type") or "takeaway")
                if typ not in ("dine_in","takeaway","delivery","preorder"):self.send(400,{"error":"نوع الطلب غير صحيح"});return
                request_id=str(data.get("client_request_id") or "").strip() or None
                if request_id:
                    previous=c.execute("SELECT id,order_no,daily_no,total,status,created_at FROM orders WHERE client_request_id=?",(request_id,)).fetchone()
                    if previous:self.send(200,{"ok":True,"reused":True,"order_id":previous["id"],"order_no":previous["order_no"],"daily_no":previous["daily_no"],"total":previous["total"],"status":previous["status"],"created_at":previous["created_at"]});return
                try:
                    c.execute("BEGIN IMMEDIATE")
                    if request_id:
                        previous=c.execute("SELECT id,order_no,daily_no,total,status,created_at FROM orders WHERE client_request_id=?",(request_id,)).fetchone()
                        if previous:
                            c.rollback();self.send(200,{"ok":True,"reused":True,"order_id":previous["id"],"order_no":previous["order_no"],"daily_no":previous["daily_no"],"total":previous["total"],"status":previous["status"],"created_at":previous["created_at"]});return
                    shift=c.execute("SELECT id FROM shifts WHERE closed_at IS NULL ORDER BY id DESC LIMIT 1").fetchone()
                    if not shift:c.rollback();self.send(409,{"error":"يجب فتح الوردية قبل تسجيل البيع"});return
                    day=today_iso();daily=c.execute("SELECT COALESCE(MAX(daily_no),0)+1 FROM orders WHERE order_date=?",(day,)).fetchone()[0];order_no=f"{daily:03d}"
                    normalized=[];subtotal=0.0
                    for item in items:
                        pid=int(item.get("product_id"));qty=float(item.get("qty",1))
                        if qty<=0:raise ValueError("الكمية يجب أن تكون أكبر من صفر")
                        p=c.execute("SELECT * FROM products WHERE id=? AND active=1",(pid,)).fetchone()
                        if not p:raise ValueError("أحد الأصناف غير موجود أو موقوف")
                        if "unit_price" in item and u["role"] not in ("manager","admin"):raise ValueError("تغيير سعر الصنف يحتاج صلاحية المدير")
                        price=float(item.get("unit_price",p["price"]))
                        if price<0:raise ValueError("السعر غير صحيح")
                        line=round(qty*price,2);cost=calculate_item_cost(c,pid,qty,float(p["cost"]));subtotal+=line;normalized.append((p,qty,price,line,cost,str(item.get("notes") or "").strip()))
                    discount=round(float(data.get("discount",0) or 0),2);fee=round(float(data.get("delivery_fee",0) or 0),2)
                    if discount<0 or fee<0 or discount>subtotal:raise ValueError("راجع الخصم ورسوم التوصيل")
                    total=round(subtotal-discount+fee,2);cid=int(data["customer_id"]) if data.get("customer_id") not in (None,"") else None
                    cname=str(data.get("customer_name") or "").strip() or None;cphone=str(data.get("customer_phone") or "").strip() or None
                    if cid:
                        cust=c.execute("SELECT * FROM customers WHERE id=?",(cid,)).fetchone()
                        if not cust:raise ValueError("العميل غير موجود")
                        cname=cname or cust["name"];cphone=cphone or cust["phone"]
                    elif cphone:
                        cust=c.execute("SELECT * FROM customers WHERE phone=?",(cphone,)).fetchone()
                        if cust:
                            cid=cust["id"];cname=cname or cust["name"]
                        elif cname:
                            customer_code="C"+datetime.now().strftime("%y%m%d%H%M%S")+secrets.token_hex(2).upper()
                            customer_cur=c.execute("INSERT INTO customers(code,name,phone,created_at) VALUES(?,?,?,?)",(customer_code,cname,cphone,now_iso()))
                            cid=customer_cur.lastrowid;audit(c,uid,"auto_create_from_pos","customer",cid,{"code":customer_code,"name":cname})
                    payment=str(data.get("payment_method") or "cash")
                    if payment not in ("cash","card","wallet","other"):raise ValueError("طريقة الدفع غير صحيحة")
                    cur=c.execute("INSERT INTO orders(order_no,daily_no,order_date,order_type,customer_id,customer_name,customer_phone,address,delivery_fee,subtotal,discount,total,payment_method,status,notes,created_by,shift_id,created_at,client_request_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(order_no,daily,day,typ,cid,cname,cphone,str(data.get("address") or "").strip(),fee,round(subtotal,2),discount,total,payment,"new",str(data.get("notes") or "").strip(),uid,shift["id"],now_iso(),request_id))
                    oid=cur.lastrowid
                    for p,qty,price,line,cost,notes in normalized:
                        c.execute("INSERT INTO order_items(order_id,product_id,name_snapshot,qty,unit_price,line_total,cost_total,unit_snapshot,notes) VALUES(?,?,?,?,?,?,?,?,?)",(oid,p["id"],p["name"],qty,price,line,cost,p["sell_unit"],notes));deduct_recipe_stock(c,p["id"],qty,order_no,uid)
                    if cid:c.execute("UPDATE customers SET total_spent=total_spent+?,orders_count=orders_count+1,last_order_at=? WHERE id=?",(total,now_iso(),cid))
                    audit(c,uid,"create","order",oid,{"order_no":order_no,"total":total,"items":len(normalized)});c.commit();self.send(201,{"ok":True,"order_id":oid,"order_no":order_no,"daily_no":daily,"total":total,"status":"new","created_at":now_iso()});return
                except ValueError as ex:c.rollback();self.send(409,{"error":str(ex)});return
                except Exception as ex:c.rollback();print("order save failed",repr(ex));self.send(500,{"error":"تعذر حفظ الطلب. لم يتم تأكيد البيع؛ تحقق من حالة الطلبات ثم حاول مرة أخرى."});return
            if path=="/api/orders" and method=="GET":
                _,e=self.require(c,{"cashier","manager","accountant","delivery"})
                if e:self.send(*e);return
                clauses=[];params=[]
                if query.get("date"):
                    clauses.append("o.order_date=?");params.append(query["date"][0])
                elif not query.get("customer_id") and not query.get("all"):
                    clauses.append("o.order_date=?");params.append(today_iso())
                if query.get("customer_id"):
                    clauses.append("o.customer_id=?");params.append(int(query["customer_id"][0]))
                if query.get("status"):
                    clauses.append("o.status=?");params.append(query["status"][0])
                if query.get("order_type"):
                    clauses.append("o.order_type=?");params.append(query["order_type"][0])
                if u["role"]=="delivery":
                    clauses.append("o.order_type='delivery'")
                where=("WHERE "+" AND ".join(clauses)) if clauses else ""
                sql=f"SELECT o.*,u.username cashier FROM orders o JOIN users u ON u.id=o.created_by {where} ORDER BY o.id DESC LIMIT 500"
                self.send(200,{"items":[dict(x) for x in c.execute(sql,params)]});return
            m=re.fullmatch(r"/api/orders/(\d+)",path)
            if m and method=="GET":
                _,e=self.require(c,{"cashier","manager","accountant","delivery"})
                if e:self.send(*e);return
                oid=int(m.group(1));o=c.execute("SELECT o.*,u.username cashier FROM orders o JOIN users u ON u.id=o.created_by WHERE o.id=?",(oid,)).fetchone()
                if not o:self.send(404,{"error":"الطلب غير موجود"});return
                if u["role"]=="delivery" and o["order_type"]!="delivery":self.send(403,{"error":"مسؤول الدليفري يمكنه عرض طلبات التوصيل فقط"});return
                self.send(200,{"order":dict(o),"items":[dict(x) for x in c.execute("SELECT * FROM order_items WHERE order_id=? ORDER BY id",(oid,))]});return
            m=re.fullmatch(r"/api/orders/(\d+)/status",path)
            if m and method=="PATCH":
                _,e=self.require(c,{"kitchen","manager","cashier","delivery"})
                if e:self.send(*e);return
                oid=int(m.group(1));status=str(data.get("status") or "");allowed={"new","preparing","ready","delivered","cancelled","returned"}
                if status not in allowed:self.send(400,{"error":"حالة الطلب غير صحيحة"});return
                old=c.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
                if not old:self.send(404,{"error":"الطلب غير موجود"});return
                if u["role"]=="delivery" and (old["order_type"]!="delivery" or status!="delivered"):
                    self.send(403,{"error":"مسؤول الدليفري يمكنه تسجيل تسليم طلبات التوصيل فقط"});return
                if status in ("cancelled","returned") and u["role"] not in ("manager","admin"):
                    self.send(403,{"error":"إلغاء أو مرتجع الطلب يحتاج صلاحية المدير"});return
                if status in ("cancelled","returned") and not str(data.get("reason") or "").strip():
                    self.send(400,{"error":"اكتب سبب الإلغاء أو المرتجع"});return
                transitions={"new":{"preparing"},"preparing":{"ready"},"ready":{"delivered"},"delivered":set(),"cancelled":set(),"returned":set()}
                if old["status"] in ("cancelled","returned"):
                    self.send(409,{"error":"الطلب منتهٍ ولا يمكن تغيير حالته مرة أخرى"});return
                if status not in ("cancelled","returned") and status!=old["status"] and status not in transitions.get(old["status"],set()):
                    self.send(409,{"error":"انتقال حالة الطلب غير مسموح. راجع تسلسل حالات المطبخ."});return
                c.execute("BEGIN IMMEDIATE")
                try:
                    stock_restored=False
                    if status=="cancelled" and old["status"]=="new":
                        # Restore recipe stock only when the kitchen has not started preparation.
                        for item in c.execute("SELECT product_id,qty FROM order_items WHERE order_id=? AND product_id IS NOT NULL",(oid,)).fetchall():
                            recipe=c.execute("SELECT id FROM recipes WHERE product_id=?",(item["product_id"],)).fetchone()
                            if recipe:
                                for line in c.execute("SELECT inventory_item_id,qty FROM recipe_lines WHERE recipe_id=?",(recipe["id"],)).fetchall():
                                    restored=float(line["qty"])*float(item["qty"])
                                    c.execute("UPDATE inventory_items SET stock=stock+?,updated_at=? WHERE id=?",(restored,now_iso(),line["inventory_item_id"]))
                                    c.execute("INSERT INTO stock_movements(inventory_item_id,movement_type,qty,reference,note,created_by,created_at) VALUES(?,?,?,?,?,?,?)",(line["inventory_item_id"],"cancel_restore",restored,old["order_no"],"إعادة مكونات طلب ملغي قبل بدء التجهيز",uid,now_iso()))
                                    stock_restored=True
                    if status in ("cancelled","returned") and old["customer_id"]:
                        c.execute("UPDATE customers SET total_spent=ROUND(MAX(0,total_spent-?),2),orders_count=MAX(0,orders_count-1) WHERE id=?",(old["total"],old["customer_id"]))
                    driver_name=str(data.get("driver_name",old["driver_name"] or "")).strip() or None
                    delivery_collected=1 if data.get("delivery_collected",old["delivery_collected"]) else 0
                    delivered_at=now_iso() if status=="delivered" else old["delivered_at"]
                    c.execute("UPDATE orders SET status=?,cancelled_reason=?,driver_name=?,delivery_collected=?,delivered_at=? WHERE id=?",(status,str(data.get("reason") or "").strip() or None,driver_name,delivery_collected,delivered_at,oid))
                    audit(c,uid,"status_change","order",oid,{"from":old["status"],"to":status,"reason":data.get("reason"),"stock_restored":stock_restored,"driver_name":driver_name})
                    c.commit();self.send(200,{"ok":True,"stock_restored":stock_restored,"status":status});return
                except Exception as ex:
                    c.rollback();raise ex
            if path=="/api/kitchen" and method=="GET":
                _,e=self.require(c,{"kitchen","cashier","manager"})
                if e:self.send(*e);return
                out=[]
                for o in c.execute("SELECT * FROM orders WHERE order_date=? AND status IN ('new','preparing','ready') ORDER BY id ASC",(today_iso(),)):
                    out.append({"order":dict(o),"items":[dict(x) for x in c.execute("SELECT name_snapshot,qty,unit_snapshot,notes FROM order_items WHERE order_id=? ORDER BY id",(o["id"],))]})
                self.send(200,{"items":out});return
            if path=="/api/shifts/summary" and method=="GET":
                _,e=self.require(c,{"cashier","manager","accountant"})
                if e:self.send(*e);return
                shift=c.execute("SELECT * FROM shifts WHERE closed_at IS NULL ORDER BY id DESC LIMIT 1").fetchone()
                if not shift:self.send(200,{"open":False,"opening_cash":0,"cash_sales":0,"card_sales":0,"wallet_sales":0,"other_sales_method":0,"other_sales":0,"expenses":0,"withdrawals":0,"income":0,"deposits":0,"cash_income":0,"expected_cash":0});return
                cash=c.execute("SELECT COALESCE(SUM(total),0) FROM orders WHERE shift_id=? AND payment_method='cash' AND status NOT IN ('cancelled','returned')",(shift["id"],)).fetchone()[0]
                card=c.execute("SELECT COALESCE(SUM(total),0) FROM orders WHERE shift_id=? AND payment_method='card' AND status NOT IN ('cancelled','returned')",(shift["id"],)).fetchone()[0]
                wallet=c.execute("SELECT COALESCE(SUM(total),0) FROM orders WHERE shift_id=? AND payment_method='wallet' AND status NOT IN ('cancelled','returned')",(shift["id"],)).fetchone()[0]
                other_m=c.execute("SELECT COALESCE(SUM(total),0) FROM orders WHERE shift_id=? AND payment_method='other' AND status NOT IN ('cancelled','returned')",(shift["id"],)).fetchone()[0]
                other=card+wallet+other_m
                exp_only=c.execute("SELECT COALESCE(SUM(amount),0) FROM cash_movements WHERE shift_id=? AND kind='expense'",(shift["id"],)).fetchone()[0]
                withdrawals=c.execute("SELECT COALESCE(SUM(amount),0) FROM cash_movements WHERE shift_id=? AND kind='withdrawal'",(shift["id"],)).fetchone()[0]
                inc_only=c.execute("SELECT COALESCE(SUM(amount),0) FROM cash_movements WHERE shift_id=? AND kind='income'",(shift["id"],)).fetchone()[0]
                deposits=c.execute("SELECT COALESCE(SUM(amount),0) FROM cash_movements WHERE shift_id=? AND kind='deposit'",(shift["id"],)).fetchone()[0]
                expenses=exp_only+withdrawals
                income=inc_only+deposits
                expected=round(float(shift["opening_cash"])+float(cash)+float(income)-float(expenses),2)
                self.send(200,{"open":True,"shift_id":shift["id"],"opening_cash":round(float(shift["opening_cash"]),2),"cash_sales":round(cash,2),"card_sales":round(card,2),"wallet_sales":round(wallet,2),"other_sales_method":round(other_m,2),"other_sales":round(other,2),"expense_only":round(exp_only,2),"withdrawals":round(withdrawals,2),"expenses":round(expenses,2),"income_only":round(inc_only,2),"deposits":round(deposits,2),"cash_income":round(income,2),"expected_cash":expected});return
            if path=="/api/shifts" and method=="GET":
                _,e=self.require(c,{"cashier","manager","accountant"})
                if e:self.send(*e);return
                self.send(200,{"items":[dict(x) for x in c.execute("SELECT s.*,u.username opened_by_name FROM shifts s JOIN users u ON u.id=s.opened_by ORDER BY s.id DESC LIMIT 100")]});return
            if path=="/api/cash-movements" and method=="GET":
                _,e=self.require(c,{"cashier","manager","accountant"})
                if e:self.send(*e);return
                sid=query.get("shift_id",[None])[0]
                if sid:rows=c.execute("SELECT cm.*,u.username FROM cash_movements cm JOIN users u ON u.id=cm.created_by WHERE cm.shift_id=? ORDER BY cm.id DESC LIMIT 200",(int(sid),))
                else:rows=c.execute("SELECT cm.*,u.username FROM cash_movements cm JOIN users u ON u.id=cm.created_by ORDER BY cm.id DESC LIMIT 200")
                self.send(200,{"items":[dict(x) for x in rows]});return
            if path=="/api/shifts/open" and method=="POST":
                _,e=self.require(c,{"cashier","manager"})
                if e:self.send(*e);return
                opening=float(data.get("opening_cash",0))
                if opening<0:self.send(400,{"error":"رصيد البداية لا يمكن أن يكون سالبًا"});return
                try:
                    c.execute("BEGIN IMMEDIATE");cur=c.execute("INSERT INTO shifts(opened_by,opened_at,opening_cash) VALUES(?,?,?)",(uid,now_iso(),opening));audit(c,uid,"open","shift",cur.lastrowid,{"opening_cash":opening});c.commit();self.send(201,{"ok":True,"shift_id":cur.lastrowid});return
                except sqlite3.IntegrityError:c.rollback();self.send(409,{"error":"توجد وردية مفتوحة بالفعل"});return
            if path=="/api/shifts/close" and method=="POST":
                _,e=self.require(c,{"cashier","manager"})
                if e:self.send(*e);return
                closing=float(data.get("closing_cash"));
                if closing<0:self.send(400,{"error":"النقدية لا يمكن أن تكون سالبة"});return
                s=c.execute("SELECT * FROM shifts WHERE closed_at IS NULL ORDER BY id DESC LIMIT 1").fetchone()
                if not s:self.send(404,{"error":"لا توجد وردية مفتوحة"});return
                paid=c.execute("SELECT COALESCE(SUM(total),0) FROM orders WHERE shift_id=? AND payment_method='cash' AND status NOT IN ('cancelled','returned')",(s["id"],)).fetchone()[0]
                expenses=c.execute("SELECT COALESCE(SUM(amount),0) FROM cash_movements WHERE shift_id=? AND kind IN ('expense','withdrawal')",(s["id"],)).fetchone()[0]
                income=c.execute("SELECT COALESCE(SUM(amount),0) FROM cash_movements WHERE shift_id=? AND kind IN ('income','deposit')",(s["id"],)).fetchone()[0]
                expected=round(float(s["opening_cash"])+float(paid)+float(income)-float(expenses),2);diff=round(closing-expected,2)
                c.execute("UPDATE shifts SET closed_by=?,closed_at=?,closing_cash=?,expected_cash=?,difference=?,notes=? WHERE id=?",(uid,now_iso(),closing,expected,diff,str(data.get("notes") or ""),s["id"]));audit(c,uid,"close","shift",s["id"],{"expected":expected,"actual":closing,"difference":diff});self.send(200,{"ok":True,"expected_cash":expected,"difference":diff});return
            if path=="/api/cash-movements" and method=="POST":
                _,e=self.require(c,{"cashier","manager","accountant"})
                if e:self.send(*e);return
                kind=str(data.get("kind") or "expense");desc=str(data.get("description") or "").strip();amount=float(data.get("amount",0))
                if kind not in ("expense","income","deposit","withdrawal") or amount<=0 or not desc:self.send(400,{"error":"أدخل نوع الحركة والمبلغ والبيان بشكل صحيح"});return
                s=c.execute("SELECT id FROM shifts WHERE closed_at IS NULL").fetchone()
                if not s:self.send(409,{"error":"افتح الوردية أولاً"});return
                cur=c.execute("INSERT INTO cash_movements(shift_id,kind,amount,description,created_by,created_at) VALUES(?,?,?,?,?,?)",(s["id"],kind,amount,desc,uid,now_iso()));audit(c,uid,"create","cash_movement",cur.lastrowid,{"kind":kind,"amount":amount});self.send(201,{"ok":True,"id":cur.lastrowid});return
            if path=="/api/inventory" and method=="GET":
                _,e=self.require(c,{"inventory","manager","accountant"})
                if e:self.send(*e);return
                self.send(200,{"items":[dict(x) for x in c.execute("SELECT * FROM inventory_items WHERE active=1 ORDER BY name")]});return
            if path=="/api/inventory" and method=="POST":
                _,e=self.require(c,{"inventory","manager"})
                if e:self.send(*e);return
                name=str(data.get("name") or "").strip();unit=str(data.get("unit") or "كجم").strip();stock=float(data.get("stock",0));minimum=float(data.get("min_stock",0));cost=float(data.get("unit_cost",0))
                prod_dt=str(data.get("production_date") or "").strip() or None
                exp_dt=str(data.get("expiry_date") or "").strip() or None
                if prod_dt and exp_dt and exp_dt<prod_dt:self.send(400,{"error":"تاريخ الانتهاء لا يمكن أن يكون قبل تاريخ الإنتاج"});return
                if not name or min(stock,minimum,cost)<0:self.send(400,{"error":"راجع اسم الصنف والكميات والتكلفة"});return
                cur=c.execute("INSERT INTO inventory_items(name,unit,stock,min_stock,unit_cost,production_date,expiry_date,updated_at) VALUES(?,?,?,?,?,?,?,?)",(name,unit,stock,minimum,cost,prod_dt,exp_dt,now_iso()))
                if stock:c.execute("INSERT INTO stock_movements(inventory_item_id,movement_type,qty,reference,note,created_by,created_at) VALUES(?,?,?,?,?,?,?)",(cur.lastrowid,"opening",stock,"opening","رصيد افتتاحي",uid,now_iso()))
                audit(c,uid,"create","inventory_item",cur.lastrowid,{"name":name,"stock":stock});self.send(201,{"id":cur.lastrowid});return
            if path=="/api/inventory/movements" and method=="GET":
                _,e=self.require(c,{"inventory","manager","accountant"})
                if e:self.send(*e);return
                iid=query.get("item_id",[None])[0]
                if iid:rows=c.execute("SELECT sm.*,ii.name item_name,ii.unit,ii.unit_cost,u.username FROM stock_movements sm JOIN inventory_items ii ON ii.id=sm.inventory_item_id LEFT JOIN users u ON u.id=sm.created_by WHERE sm.inventory_item_id=? ORDER BY sm.id DESC LIMIT 200",(int(iid),))
                else:rows=c.execute("SELECT sm.*,ii.name item_name,ii.unit,ii.unit_cost,u.username FROM stock_movements sm JOIN inventory_items ii ON ii.id=sm.inventory_item_id LEFT JOIN users u ON u.id=sm.created_by ORDER BY sm.id DESC LIMIT 200")
                self.send(200,{"items":[dict(x) for x in rows]});return
            dm=re.fullmatch(r"/api/inventory/(\d+)/dates",path)
            if dm and method=="PUT":
                u,e=self.require(c,{"inventory","manager"})
                if e:self.send(*e);return
                iid=int(dm.group(1))
                it=c.execute("SELECT id,name,production_date,expiry_date FROM inventory_items WHERE id=? AND active=1",(iid,)).fetchone()
                if not it:self.send(404,{"error":"صنف المخزون غير موجود"});return
                prod_dt=str(data.get("production_date") or "").strip() or None
                exp_dt=str(data.get("expiry_date") or "").strip() or None
                if prod_dt and exp_dt and exp_dt<prod_dt:self.send(400,{"error":"تاريخ الانتهاء لا يمكن أن يكون قبل تاريخ الإنتاج"});return
                c.execute("UPDATE inventory_items SET production_date=?,expiry_date=?,updated_at=? WHERE id=?",(prod_dt,exp_dt,now_iso(),iid))
                audit(c,u["id"],"update_dates","inventory_item",iid,{"production_date":prod_dt,"expiry_date":exp_dt})
                c.commit();self.send(200,{"ok":True,"id":iid,"production_date":prod_dt,"expiry_date":exp_dt});return
            if path=="/api/inventory/adjust" and method=="POST":
                _,e=self.require(c,{"inventory","manager"})
                if e:self.send(*e);return
                iid=int(data.get("inventory_item_id"));qty=float(data.get("qty"));typ=str(data.get("movement_type") or "adjustment")
                if typ not in ("purchase_in","return_in","waste_out","production_out","purchase_return","adjustment","stocktake"):self.send(400,{"error":"نوع الحركة أو الكمية غير صحيحة"});return
                if typ!="stocktake" and qty==0:self.send(400,{"error":"الكمية يجب ألا تساوي صفرًا"});return
                it=c.execute("SELECT * FROM inventory_items WHERE id=? AND active=1",(iid,)).fetchone()
                if not it:self.send(404,{"error":"صنف المخزون غير موجود"});return
                prev=float(it["stock"])
                if typ=="stocktake":
                    if qty<0:self.send(400,{"error":"رصيد الجرد لا يمكن أن يكون سالبًا"});return
                    delta=round(qty-prev,4)
                elif typ in ("purchase_in","return_in"):delta=abs(qty)
                elif typ in ("waste_out","production_out","purchase_return"):delta=-abs(qty)
                else:delta=qty
                new_stock=round(prev+delta,4)
                if new_stock<0:self.send(409,{"error":"الرصيد لا يسمح بهذه التسوية"});return
                new_cost=float(it["unit_cost"])
                if "unit_cost" in data and data.get("unit_cost") not in (None,""):
                    new_cost=float(data.get("unit_cost"))
                    if new_cost<0:self.send(400,{"error":"تكلفة الوحدة غير صحيحة"});return
                ref=str(data.get("reference") or "manual").strip()
                old_cost=float(it["unit_cost"] or 0)
                exp_val=str(data.get("expiry_date") or it["expiry_date"] or "").strip() or None
                prod_val=str(data.get("production_date") or it["production_date"] or "").strip() or None
                if prod_val and exp_val and exp_val<prod_val:self.send(400,{"error":"تاريخ الانتهاء لا يمكن أن يكون قبل تاريخ الإنتاج"});return
                c.execute("UPDATE inventory_items SET stock=?,unit_cost=?,production_date=?,expiry_date=?,updated_at=? WHERE id=?",(new_stock,new_cost,prod_val,exp_val,now_iso(),iid))
                _pa_alert=None
                if abs(new_cost-old_cost)>=0.01 and old_cost>0 and typ in ("purchase_in","adjustment"):
                    chg_pct=round(((new_cost-old_cost)/old_cost)*100.0,1)
                    c.execute("INSERT INTO price_alerts(inventory_item_id,old_cost,new_cost,change_pct,resolved,created_at) VALUES(?,?,?,?,0,?)",(iid,old_cost,new_cost,chg_pct,now_iso()))
                    for rp in c.execute("SELECT DISTINCT r.product_id FROM recipes r JOIN recipe_lines rl ON rl.recipe_id=r.id WHERE rl.inventory_item_id=?",(iid,)):
                        pid=rp["product_id"]
                        rc=c.execute("SELECT SUM(rl.qty*ii.unit_cost) sc FROM recipe_lines rl JOIN inventory_items ii ON ii.id=rl.inventory_item_id WHERE rl.recipe_id=(SELECT id FROM recipes WHERE product_id=?)",(pid,)).fetchone()["sc"] or 0
                        c.execute("UPDATE products SET cost=? WHERE id=?",(round(float(rc),2),pid))
                    _pa_alert={"item_name":it["name"],"old_cost":old_cost,"new_cost":new_cost,"change_pct":chg_pct}
                c.execute("INSERT INTO stock_movements(inventory_item_id,movement_type,qty,reference,note,created_by,created_at) VALUES(?,?,?,?,?,?,?)",(iid,typ,delta,ref,str(data.get("note") or ""),uid,now_iso()))
                audit(c,uid,"adjust","inventory_item",iid,{"delta":delta,"type":typ,"previous":prev,"new_stock":new_stock,"reference":ref})
                self.send(200,{"ok":True,"previous_stock":prev,"delta":delta,"new_stock":new_stock});return
            if path=="/api/menu-photos" and method=="GET":
                photo_labels={
                    "kofta.jpg":"كفتة مشوية",
                    "shish_tawook.jpg":"شيش طاووق",
                    "kofta_combo.jpg":"وجبة كفتة كومبو",
                    "family_offer.jpg":"عرض العيلة مشويات",
                    "tahina.jpg":"سلطة طحينة",
                    "baladi_bread.jpg":"عيش بلدي",
                    "cola_can.jpg":"مشروب بارد كانز",
                    "hawawshi.jpg":"حواوشي بلدي",
                    "grilled_chicken.jpg":"فراخ مشوية على الفحم",
                    "kebab_ribs.jpg":"كباب وريش ضاني",
                    "tarb.jpg":"طرب مشوي",
                    "basmati_rice.jpg":"أرز بسمتي بالزعفران",
                }
                mdir=os.path.join(BASE_DIR,"static","images","menu")
                items=[]
                if os.path.isdir(mdir):
                    for fn in sorted(os.listdir(mdir)):
                        if fn.lower().endswith((".jpg",".jpeg",".png",".webp")):
                            items.append({"filename":fn,"label":photo_labels.get(fn,fn),"url":f"/static/images/menu/{fn}"})
                self.send(200,{"items":items});return
            if path=="/api/smart-offers" and method=="GET":
                _,e=self.require(c,{"inventory","manager","accountant","cashier"})
                if e:self.send(*e);return
                from datetime import date as _d
                today=_d.today()
                invs=[dict(x) for x in c.execute("SELECT * FROM inventory_items WHERE active=1 ORDER BY name")]
                prods={x["id"]:dict(x) for x in c.execute("SELECT * FROM products WHERE active=1")}
                # Map inventory_item_id -> list of products using it
                inv_to_prods={}
                for rr in c.execute("SELECT r.product_id,rl.inventory_item_id,rl.qty FROM recipes r JOIN recipe_lines rl ON rl.recipe_id=r.id"):
                    inv_to_prods.setdefault(rr["inventory_item_id"],[]).append((rr["product_id"],float(rr["qty"])))
                suggestions=[]
                for it in invs:
                    stock=float(it["stock"] or 0);min_s=float(it["min_stock"] or 0)
                    exp_s=(it.get("expiry_date") or "").strip()
                    days_left=None
                    if exp_s:
                        try:
                            days_left=(_d.fromisoformat(exp_s[:10])-today).days
                        except Exception:
                            days_left=None
                    reason=None;severity="normal";disc_pct=0
                    if days_left is not None and days_left<=7:
                        reason=f"قريبة الصلاحية ({max(days_left,0)} يوم متبقٍ)" if days_left>=0 else "منتهية الصلاحية — مراجعة فورية"
                        severity="urgent";disc_pct=25 if days_left>=2 else 35
                    elif min_s>0 and stock>=min_s*1.8:
                        ratio=round(stock/min_s,1)
                        reason=f"رواقد مخزون ({ratio}× الحد الأدنى)"
                        severity="overstock";disc_pct=15 if ratio<3 else 20
                    if not reason:
                        continue
                    linked=[]
                    for pid,q in inv_to_prods.get(it["id"],[]):
                        p=prods.get(pid)
                        if not p:continue
                        price=float(p["price"] or 0);cost=float(p["cost"] or 0)
                        new_price=round(price*(1-disc_pct/100.0),2)
                        if new_price<cost and cost>0:
                            new_price=round(cost*1.05,2)
                        linked.append({
                            "product_id":pid,"product_name":p["name"],"price":price,"cost":cost,
                            "image_url":p.get("image_url") or "","is_offer":bool(p.get("is_offer")),
                            "suggested_discount_pct":disc_pct,"suggested_price":new_price,
                            "profit_after":round(new_price-cost,2),"qty_used":q,
                        })
                    if linked:
                        suggestions.append({
                            "inventory_item_id":it["id"],"item_name":it["name"],"unit":it["unit"],
                            "stock":stock,"min_stock":min_s,"expiry_date":exp_s,"days_left":days_left,
                            "reason":reason,"severity":severity,"suggested_discount_pct":disc_pct,
                            "products":linked,
                        })
                # Active price-change alerts
                alerts=[]
                for al in c.execute("SELECT pa.*,ii.name item_name,ii.unit FROM price_alerts pa JOIN inventory_items ii ON ii.id=pa.inventory_item_id WHERE pa.resolved=0 ORDER BY pa.id DESC LIMIT 25"):
                    ad=dict(al);diff=round(float(ad["new_cost"])-float(ad["old_cost"]),2)
                    affected=[]
                    for pid,q in inv_to_prods.get(ad["inventory_item_id"],[]):
                        p=prods.get(pid)
                        if not p:continue
                        old_p=float(p["price"] or 0);new_cost=float(p["cost"] or 0);cost_delta=round(diff*q,2)
                        old_cost=max(round(new_cost-cost_delta,2),0.01)
                        inc_pct=round((cost_delta/old_p)*100.0,1) if old_p>0 else 0
                        if diff>0:
                            inc_pct=max(inc_pct,round(float(ad["change_pct"])*(cost_delta/max(new_cost,1)),1))
                            suggested_p=round(old_p+cost_delta*1.25,2)
                        else:
                            suggested_p=old_p
                        affected.append({
                            "product_id":pid,"product_name":p["name"],"old_price":old_p,
                            "cost_delta":cost_delta,"suggested_increase_pct":round(((suggested_p-old_p)/old_p)*100.0,1) if old_p>0 else 0,
                            "suggested_price":suggested_p,
                        })
                    ad["cost_diff"]=diff;ad["affected_products"]=affected
                    alerts.append(ad)
                self.send(200,{"suggestions":suggestions,"alerts":alerts});return
            if path=="/api/smart-offers/apply" and method=="POST":
                u,e=self.require(c,{"manager","inventory"})
                if e:self.send(*e);return
                pid=int(data.get("product_id"));new_price=round(float(data.get("new_price",0)),2)
                mark_offer=1 if data.get("mark_offer") else 0
                if new_price<0:self.send(400,{"error":"السعر غير صحيح"});return
                p=c.execute("SELECT * FROM products WHERE id=? AND active=1",(pid,)).fetchone()
                if not p:self.send(404,{"error":"الصنف غير موجود"});return
                c.execute("UPDATE products SET price=?,is_offer=CASE WHEN ?=1 THEN 1 ELSE is_offer END WHERE id=?",(new_price,mark_offer,pid))
                audit(c,u["id"],"smart_offer_apply","product",pid,{"old_price":p["price"],"new_price":new_price,"mark_offer":mark_offer})
                c.commit();self.send(200,{"ok":True,"product_id":pid,"price":new_price});return
            am=re.fullmatch(r"/api/smart-offers/alerts/(\d+)/dismiss",path)
            if am and method=="POST":
                _,e=self.require(c,{"manager","inventory"})
                if e:self.send(*e);return
                c.execute("UPDATE price_alerts SET resolved=1 WHERE id=?",(int(am.group(1)),));c.commit()
                self.send(200,{"ok":True});return
            if path=="/api/recipes" and method=="GET":
                _,e=self.require(c,{"inventory","manager","accountant"})
                if e:self.send(*e);return
                recs=[]
                for r in c.execute("SELECT r.id,r.product_id,r.notes,p.name product_name,p.price FROM recipes r JOIN products p ON p.id=r.product_id ORDER BY p.name"):
                    lines=[dict(x) for x in c.execute("SELECT rl.inventory_item_id,rl.qty,ii.name item_name,ii.unit,ii.unit_cost FROM recipe_lines rl JOIN inventory_items ii ON ii.id=rl.inventory_item_id WHERE rl.recipe_id=?",(r["id"],))]
                    rec_cost=round(sum(float(x["qty"])*float(x["unit_cost"]) for x in lines),2)
                    recs.append({**dict(r),"lines":lines,"cost":rec_cost})
                self.send(200,{"items":recs});return
            m=re.fullmatch(r"/api/recipes/(\d+)",path)
            if m and method=="GET":
                _,e=self.require(c,{"inventory","manager","accountant"})
                if e:self.send(*e);return
                pid=int(m.group(1));r=c.execute("SELECT * FROM recipes WHERE product_id=?",(pid,)).fetchone()
                if not r:self.send(200,{"product_id":pid,"lines":[],"cost":0});return
                lines=[dict(x) for x in c.execute("SELECT rl.inventory_item_id,rl.qty,ii.name item_name,ii.unit,ii.unit_cost FROM recipe_lines rl JOIN inventory_items ii ON ii.id=rl.inventory_item_id WHERE rl.recipe_id=?",(r["id"],))]
                self.send(200,{"product_id":pid,"lines":lines,"cost":round(sum(float(x["qty"])*float(x["unit_cost"]) for x in lines),2)});return
            if path=="/api/suppliers" and method=="GET":
                _,e=self.require(c,{"inventory","manager","accountant"})
                if e:self.send(*e);return
                self.send(200,{"items":[dict(x) for x in c.execute("SELECT * FROM suppliers WHERE active=1 ORDER BY name")]});return
            if path=="/api/suppliers" and method=="POST":
                _,e=self.require(c,{"inventory","manager"})
                if e:self.send(*e);return
                name=str(data.get("name") or "").strip()
                if not name:self.send(400,{"error":"اسم المورد مطلوب"});return
                cur=c.execute("INSERT INTO suppliers(name,phone,address,notes,balance,active,created_at) VALUES(?,?,?,?,?,1,?)",(name,str(data.get("phone") or "").strip(),str(data.get("address") or "").strip(),str(data.get("notes") or "").strip(),float(data.get("balance",0) or 0),now_iso()))
                audit(c,uid,"create","supplier",cur.lastrowid,{"name":name});self.send(201,{"ok":True,"id":cur.lastrowid});return
            m=re.fullmatch(r"/api/suppliers/(\d+)",path)
            if m and method=="PUT":
                _,e=self.require(c,{"inventory","manager","accountant"})
                if e:self.send(*e);return
                sid=int(m.group(1));old=c.execute("SELECT * FROM suppliers WHERE id=?",(sid,)).fetchone()
                if not old:self.send(404,{"error":"المورد غير موجود"});return
                name=str(data.get("name",old["name"])).strip()
                balance=float(data.get("balance",old["balance"] if old["balance"] is not None else 0))
                c.execute("UPDATE suppliers SET name=?,phone=?,address=?,notes=?,balance=? WHERE id=?",(name,str(data.get("phone",old["phone"] or "")).strip(),str(data.get("address",old["address"] or "")).strip(),str(data.get("notes",old["notes"] or "")).strip(),round(balance,2),sid))
                audit(c,uid,"update","supplier",sid,{"name":name,"balance":balance});self.send(200,{"ok":True});return
            if path=="/api/recipes/seed-defaults" and method=="POST":
                u,e=self.require(c,{"inventory","manager"})
                if e:self.send(*e);return
                prods=c.execute("SELECT id,name,is_offer,is_weighted FROM products WHERE active=1 ORDER BY id").fetchall()
                if not prods:
                    self.send(400,{"error":"لا توجد أصناف أو عروض بعد — أضف الأصناف أولاً ثم اضغط تعبئة المكونات الافتراضية"});return
                c.execute("BEGIN IMMEDIATE")
                created_recipes=0;created_ingredients=0;skipped_existing=0
                try:
                    for p in prods:
                        existing=c.execute("SELECT r.id, (SELECT COUNT(*) FROM recipe_lines rl WHERE rl.recipe_id=r.id) cnt FROM recipes r WHERE r.product_id=?",(p["id"],)).fetchone()
                        if existing and int(existing["cnt"] or 0)>0:
                            skipped_existing+=1
                            continue
                        lines=guess_default_recipe_lines(p["name"],bool(p["is_offer"]),bool(p["is_weighted"]))
                        lines=[(nm,q) for nm,q in lines if q>0]
                        if not lines:
                            continue
                        c.execute("INSERT OR IGNORE INTO recipes(product_id,notes) VALUES(?,?)",(p["id"],"مكونات افتراضية تلقائية"))
                        r=c.execute("SELECT id FROM recipes WHERE product_id=?",(p["id"],)).fetchone()
                        c.execute("DELETE FROM recipe_lines WHERE recipe_id=?",(r["id"],))
                        rec_cost=0.0
                        for nm,qty in lines:
                            inv=c.execute("SELECT id,unit_cost FROM inventory_items WHERE name=? LIMIT 1",(nm,)).fetchone()
                            if not inv:
                                unit,ucost,mstock=DEFAULT_INGREDIENT_CATALOG.get(nm,("قطعة",10.0,5.0))
                                cur=c.execute("INSERT INTO inventory_items(name,unit,stock,min_stock,unit_cost,active,updated_at) VALUES(?,?,0,?,?,1,?)",(nm,unit,mstock,ucost,now_iso()))
                                inv_id=cur.lastrowid;inv_cost=ucost;created_ingredients+=1
                            else:
                                inv_id=inv["id"];inv_cost=float(inv["unit_cost"] or 0)
                            c.execute("INSERT INTO recipe_lines(recipe_id,inventory_item_id,qty) VALUES(?,?,?)",(r["id"],inv_id,qty))
                            rec_cost+=qty*inv_cost
                        c.execute("UPDATE products SET cost=? WHERE id=?",(round(rec_cost,2),p["id"]))
                        created_recipes+=1
                    audit(c,u["id"],"seed_default_recipes","recipes",None,{"created_recipes":created_recipes,"created_ingredients":created_ingredients,"skipped_existing":skipped_existing})
                    c.commit()
                except Exception as ex:
                    c.rollback();self.send(400,{"error":str(ex)});return
                self.send(200,{"ok":True,"created_recipes":created_recipes,"created_ingredients":created_ingredients,"skipped_existing":skipped_existing,"total_products":len(prods)});return
            if path=="/api/recipes" and method=="POST":
                _,e=self.require(c,{"inventory","manager"})
                if e:self.send(*e);return
                pid=int(data.get("product_id"));lines=data.get("lines",[])
                if not isinstance(lines,list):self.send(400,{"error":"مكونات الوصفة غير صحيحة"});return
                if not c.execute("SELECT id FROM products WHERE id=? AND active=1",(pid,)).fetchone():self.send(404,{"error":"صنف البيع غير موجود"});return
                c.execute("BEGIN IMMEDIATE")
                try:
                    c.execute("INSERT OR IGNORE INTO recipes(product_id) VALUES(?)",(pid,));r=c.execute("SELECT id FROM recipes WHERE product_id=?",(pid,)).fetchone();c.execute("DELETE FROM recipe_lines WHERE recipe_id=?",(r["id"],))
                    rec_cost=0.0
                    for x in lines:
                        iid=int(x.get("inventory_item_id"));qty=float(x.get("qty",0))
                        inv_row=c.execute("SELECT id,unit_cost FROM inventory_items WHERE id=? AND active=1",(iid,)).fetchone()
                        if qty<=0 or not inv_row:raise ValueError("راجع مكونات الوصفة والكميات")
                        c.execute("INSERT INTO recipe_lines(recipe_id,inventory_item_id,qty) VALUES(?,?,?)",(r["id"],iid,qty))
                        rec_cost+=qty*float(inv_row["unit_cost"] or 0)
                    rec_cost=round(rec_cost,2)
                    c.execute("UPDATE products SET cost=? WHERE id=?",(rec_cost,pid))
                    updated_price=None
                    if data.get("sale_price") not in (None,""):
                        sp=round(float(data.get("sale_price")),2)
                        if sp<0:raise ValueError("سعر البيع يجب أن يكون 0 أو أكثر")
                        c.execute("UPDATE products SET price=? WHERE id=?",(sp,pid))
                        updated_price=sp
                    if data.get("image_url") not in (None,""):
                        c.execute("UPDATE products SET image_url=? WHERE id=?",(str(data.get("image_url")).strip(),pid))
                    audit(c,uid,"save","recipe",r["id"],{"product_id":pid,"line_count":len(lines),"cost":rec_cost,"sale_price":updated_price});c.commit();self.send(200,{"ok":True,"cost":rec_cost,"price":updated_price});return
                except Exception as ex:c.rollback();self.send(400,{"error":str(ex)});return
            if path=="/api/reports/daily" and method=="GET":
                _,e=self.require(c,{"manager","accountant"})
                if e:self.send(*e);return
                day=query.get("date",[today_iso()])[0]
                t=c.execute("SELECT COUNT(*) order_count,COALESCE(SUM(subtotal),0) gross,COALESCE(SUM(discount),0) discounts,COALESCE(SUM(delivery_fee),0) delivery_fees,COALESCE(SUM(total),0) net FROM orders WHERE order_date=? AND status NOT IN ('cancelled','returned')",(day,)).fetchone()
                ret=c.execute("SELECT COUNT(*) count,COALESCE(SUM(subtotal),0) subtotal,COALESCE(SUM(discount),0) discounts,COALESCE(SUM(total),0) total FROM orders WHERE order_date=? AND status='returned'",(day,)).fetchone()
                canc=c.execute("SELECT COUNT(*) count,COALESCE(SUM(total),0) total FROM orders WHERE order_date=? AND status='cancelled'",(day,)).fetchone()
                cost=c.execute("SELECT COALESCE(SUM(oi.cost_total),0) FROM order_items oi JOIN orders o ON o.id=oi.order_id WHERE o.order_date=? AND o.status NOT IN ('cancelled','returned')",(day,)).fetchone()[0]
                exp=c.execute("SELECT COALESCE(SUM(amount),0) FROM cash_movements WHERE substr(created_at,1,10)=? AND kind='expense'",(day,)).fetchone()[0]
                other_inc=c.execute("SELECT COALESCE(SUM(amount),0) FROM cash_movements WHERE substr(created_at,1,10)=? AND kind='income'",(day,)).fetchone()[0]
                deposits=c.execute("SELECT COALESCE(SUM(amount),0) FROM cash_movements WHERE substr(created_at,1,10)=? AND kind='deposit'",(day,)).fetchone()[0]
                withdrawals=c.execute("SELECT COALESCE(SUM(amount),0) FROM cash_movements WHERE substr(created_at,1,10)=? AND kind='withdrawal'",(day,)).fetchone()[0]
                inv_val=c.execute("SELECT COALESCE(SUM(stock*unit_cost),0) FROM inventory_items WHERE active=1").fetchone()[0]
                by=[dict(x) for x in c.execute("SELECT payment_method,COUNT(*) count,COALESCE(SUM(total),0) total FROM orders WHERE order_date=? AND status NOT IN ('cancelled','returned') GROUP BY payment_method",(day,))]
                top=[dict(x) for x in c.execute("SELECT oi.name_snapshot name,SUM(oi.qty) qty,SUM(oi.line_total) total FROM order_items oi JOIN orders o ON o.id=oi.order_id WHERE o.order_date=? AND o.status NOT IN ('cancelled','returned') GROUP BY oi.name_snapshot ORDER BY qty DESC LIMIT 10",(day,))]
                net=round(float(t["net"]),2);cost=round(float(cost),2);exp=round(float(exp),2)
                gross_profit=round(net-cost,2);net_profit=round(gross_profit-exp,2)
                totals_dict={"order_count":t["order_count"],"gross":round(float(t["gross"]),2),"discounts":round(float(t["discounts"]),2),"delivery_fees":round(float(t["delivery_fees"]),2),"net":net,"net_product_sales":round(float(t["gross"])-float(t["discounts"]),2),"returns_count":ret["count"],"returns_total":round(float(ret["total"]),2),"cancelled_count":canc["count"],"cancelled_total":round(float(canc["total"]),2)}
                self.send(200,{"date":day,"totals":totals_dict,"cost_of_goods_sold":cost,"expenses":exp,"other_income":round(float(other_inc),2),"deposits":round(float(deposits),2),"withdrawals":round(float(withdrawals),2),"gross_profit":gross_profit,"net_profit":net_profit,"net_with_other_income":round(net_profit+float(other_inc),2),"inventory_value":round(float(inv_val),2),"by_payment":by,"top_items":top,"note":"الأرباح تقديرية بقدر إدخال تكلفة الصنف أو وصفته؛ راجع اكتمال تكاليف الأصناف قبل الاعتماد المحاسبي."});return
            if path=="/api/settings" and method=="GET":self.send(200,{"settings":{x["key"]:x["value"] for x in c.execute("SELECT key,value FROM settings")}});return
            if path=="/api/settings" and method=="PUT":
                _,e=self.require(c,{"manager"})
                if e:self.send(*e);return
                allowed={"shop_name","shop_phone","shop_address","receipt_width","menu_card_size","menu_columns","show_images","theme","whatsapp_template"}
                for k,v in data.items():
                    if k in allowed:c.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(k,str(v)))
                audit(c,uid,"update","settings",None,{k:v for k,v in data.items() if k in allowed});self.send(200,{"ok":True});return
            if path=="/api/backup" and method=="POST":
                _,e=self.require(c,{"manager"})
                if e:self.send(*e);return
                stamp=datetime.now().strftime("%Y%m%d_%H%M%S_%f");dest=BACKUP_DIR/f"grill_smart_{stamp}.db";target=sqlite3.connect(dest)
                try:c.backup(target)
                finally:target.close()
                audit(c,uid,"backup","database",dest.name);self.send(200,{"ok":True,"file":dest.name,"size":dest.stat().st_size});return
            if path=="/api/backups" and method=="GET":
                _,e=self.require(c,{"manager"})
                if e:self.send(*e);return
                files=sorted(BACKUP_DIR.glob("grill_smart_*.db"),key=lambda p:p.stat().st_mtime,reverse=True)
                self.send(200,{"items":[{"name":p.name,"size":p.stat().st_size,"modified":datetime.fromtimestamp(p.stat().st_mtime).astimezone().isoformat(timespec="seconds")} for p in files[:50]]});return
            m=re.fullmatch(r"/api/backups/([^/]+)/download",path)
            if m and method=="GET":
                _,e=self.require(c,{"manager"})
                if e:self.send(*e);return
                name=m.group(1);dest=(BACKUP_DIR/name).resolve()
                if dest.parent!=BACKUP_DIR.resolve() or not dest.name.startswith("grill_smart_") or dest.suffix!=".db" or not dest.exists():self.send(404,{"error":"ملف النسخة غير موجود"});return
                self.send_file(dest,"application/octet-stream",dest.name);return
            m=re.fullmatch(r"/api/backups/([^/]+)/verify",path)
            if m and method=="GET":
                _,e=self.require(c,{"manager"})
                if e:self.send(*e);return
                name=m.group(1);dest=(BACKUP_DIR/name).resolve()
                if dest.parent!=BACKUP_DIR.resolve() or not dest.name.startswith("grill_smart_") or dest.suffix!=".db" or not dest.exists():self.send(404,{"error":"ملف النسخة غير موجود"});return
                chk=sqlite3.connect(dest)
                try:
                    integ=chk.execute("PRAGMA integrity_check").fetchone()[0]
                    orders_cnt=chk.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
                    products_cnt=chk.execute("SELECT COUNT(*) FROM products").fetchone()[0]
                finally:chk.close()
                self.send(200,{"ok":integ=="ok","file":dest.name,"integrity":integ,"orders_count":orders_cnt,"products_count":products_cnt,"size":dest.stat().st_size});return
            if path=="/api/audit-logs" and method=="GET":
                _,e=self.require(c,{"admin","manager","accountant"})
                if e:self.send(*e);return
                rows=c.execute("SELECT a.*,u.username FROM audit_logs a LEFT JOIN users u ON u.id=a.user_id ORDER BY a.id DESC LIMIT 200")
                self.send(200,{"items":[dict(x) for x in rows]});return
            self.send(404,{"error":"المسار غير موجود"})
        except sqlite3.IntegrityError as ex:self.send(409,{"error":"تعذر حفظ البيانات بسبب تعارض أو تكرار: "+str(ex)})
        except (ValueError,TypeError) as ex:self.send(400,{"error":"راجع البيانات المدخلة: "+str(ex)})
        except Exception as ex:print("request error",repr(ex));self.send(500,{"error":"حدث خطأ داخلي في السيرفر"})
        finally:
            if c:
                try:c.close()
                except Exception:pass

def automatic_backup_worker():
    """Create one SQLite-consistent automatic snapshot per local calendar day."""
    while True:
        try:
            moment=datetime.now().astimezone()
            day_key=date.today().strftime("%Y%m%d")
            destination=BACKUP_DIR/f"grill_smart_auto_{day_key}.db"
            # Take the daily snapshot near closing time; if the server starts later, take it on its first check.
            if moment.hour*60+moment.minute >= (23*60+55) and not destination.exists():
                source=db();target=sqlite3.connect(destination)
                try:source.backup(target)
                finally:target.close();source.close()
                print("تم إنشاء النسخة اليومية التلقائية:",destination.name)
            cutoff=time.time()-60*86400
            for old in BACKUP_DIR.glob("grill_smart_auto_*.db"):
                if old.stat().st_mtime<cutoff:
                    try:old.unlink()
                    except OSError:pass
        except Exception as exc:
            print("تعذر إنشاء النسخة اليومية التلقائية:",repr(exc))
        time.sleep(60)

def automatic_update_worker():
    """Check the configured release manifest periodically and stage verified updates automatically."""
    while True:
        try:
            c=db()
            try:
                row=c.execute("SELECT value FROM settings WHERE key='update_manifest_url'").fetchone()
                manifest_url=row[0] if row else ""
            finally:c.close()
            if manifest_url:
                manifest=fetch_update_manifest(manifest_url)
                if version_tuple(manifest["version"])>version_tuple(APP_VERSION):
                    already=False
                    if PENDING_UPDATE_META.exists():
                        try: already=json.loads(PENDING_UPDATE_META.read_text(encoding="utf-8")).get("version")==manifest["version"]
                        except Exception: pass
                    if not already:
                        metadata=download_and_stage_update(manifest)
                        print("تم تنزيل تحديث جديد وتجهيزه للتثبيت عند إعادة التشغيل:",metadata["version"])
        except Exception as exc:
            print("فحص التحديث التلقائي لم يكتمل:",repr(exc))
        time.sleep(6*60*60)


if __name__=="__main__":
    if _installed_update:
        print("تم تثبيت التحديث. يعاد تشغيل السيرفر لتحميل الكود الجديد...")
        os.execv(os.sys.executable,[os.sys.executable,str(BASE_DIR/"server.py")])
    threading.Thread(target=automatic_backup_worker,daemon=True,name="daily-backup").start()
    threading.Thread(target=automatic_update_worker,daemon=True,name="automatic-updater").start()
    print("\n=== مشويات سمارت | السيرفر المحلي ===")
    print("قاعدة البيانات:",DB_PATH)
    if INITIAL_PASSWORD:
        print("بيانات الدخول الأولية — احفظها الآن:")
        print("اسم المستخدم: admin")
        print("كلمة المرور:",INITIAL_PASSWORD)
        print("لن تظهر مرة أخرى تلقائيًا. غيّرها يدويًا في مرحلة تالية/احفظها بأمان.\n")
    port=int(os.environ.get("PORT","5000"))
    server=ThreadingHTTPServer(("0.0.0.0",port),Handler)
    server.daemon_threads=True
    print(f"افتح على جهاز الكاشير: http://127.0.0.1:{port}")
    print(f"ومن الأجهزة الأخرى: http://IP-الكاشير:{port}")
    print("اترك هذه النافذة مفتوحة طوال تشغيل البرنامج.\n")
    try:server.serve_forever()
    except KeyboardInterrupt:print("\nإيقاف السيرفر...")
    finally:server.server_close()
