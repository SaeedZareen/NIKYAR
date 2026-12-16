"""پیش‌فشرده‌سازی رابط کاربری ساخته‌شده (frontend/dist) برای سرو gzip.

WhiteNoise فایل‌های ریشه‌ی dist را خودش فشرده نمی‌کند، ولی اگر کنار هر فایل نسخه‌ی
`.gz` باشد همان را با `Content-Encoding: gzip` می‌فرستد. این اسکریپت پس از بیلد در
install و update اجرا می‌شود:

    python compress_frontend.py [مسیر dist]
"""

import gzip
import pathlib
import shutil
import sys

# فقط قالب‌های متنی؛ تصویر و فونت از پیش فشرده‌اند
COMPRESSIBLE = {".js", ".css", ".html", ".json", ".svg", ".txt", ".webmanifest", ".map"}
MIN_SIZE = 1024


def compress_dist(dist: pathlib.Path) -> int:
    """کنار هر فایل متنی dist یک .gz می‌سازد و شمار فایل‌های فشرده‌شده را برمی‌گرداند."""
    count = 0
    for path in sorted(dist.rglob("*")):
        if not path.is_file() or path.suffix not in COMPRESSIBLE or path.stat().st_size < MIN_SIZE:
            continue
        target = path.with_name(path.name + ".gz")
        with path.open("rb") as source, target.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", compresslevel=9, fileobj=raw, mtime=0) as packed:
            shutil.copyfileobj(source, packed)
        count += 1
    return count


def main() -> None:
    dist = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent / "frontend" / "dist"
    if not dist.is_dir():
        sys.exit(f"Frontend build not found: {dist}")
    print(f"Compressed {compress_dist(dist)} frontend files (gzip).")


if __name__ == "__main__":
    main()
