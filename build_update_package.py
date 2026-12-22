from __future__ import annotations
import hashlib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIST = ROOT / "dist"
ROOT_FILES = [
    "server.py", "VERSION", "requirements.txt", "start.bat",
    "firewall_private_network.bat", "README_AR.md", "TEST_REPORT_AR.md",
    "build_update_package.py",
]
FOLDERS = ["static", "templates", "tests"]


def main() -> None:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if not version or any(not x.isdigit() for x in version.split(".")) or len(version.split(".")) != 3:
        raise SystemExit("VERSION يجب أن يكون بصيغة رقمية مثل 0.2.1")
    DIST.mkdir(exist_ok=True)
    package = DIST / f"grill-smart-update-{version}.zip"
    digest = hashlib.sha256()
    with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in ROOT_FILES:
            path = ROOT / name
            if not path.is_file():
                raise SystemExit(f"ملف أساسي غير موجود: {name}")
            archive.write(path, name)
        for folder_name in FOLDERS:
            folder = ROOT / folder_name
            for path in sorted(folder.rglob("*")):
                if not path.is_file() or "__pycache__" in path.parts or path.suffix == ".pyc":
                    continue
                archive.write(path, path.relative_to(ROOT).as_posix())
    with package.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    checksum = digest.hexdigest()
    (DIST / f"grill-smart-update-{version}.sha256.txt").write_text(
        f"{checksum}  {package.name}\n", encoding="utf-8"
    )
    print(f"تم إنشاء حزمة التحديث: {package}")
    print(f"SHA-256: {checksum}")
    print("ارفع ملف ZIP على استضافة HTTPS، ثم حدّث manifest.json برابطه والبصمة أعلاه.")


if __name__ == "__main__":
    main()
