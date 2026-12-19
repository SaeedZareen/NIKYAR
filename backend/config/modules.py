"""
کشف خودکار ماژول‌های قابل فروش (بسته‌ی اصلاحی ۱۶).

هر پوشه‌ی backend/modules/<نام> که بسته‌ی پایتون باشد و apps.py داشته باشد، یک برنامه‌ی
Django است و بی ویرایش دستی INSTALLED_APPS یا نشانی‌های API به سامانه افزوده می‌شود؛
پیشوند API از nikyar_api_prefix روی AppConfig ماژول می‌آید و پیش‌فرضش برچسب برنامه است
(config/urls.py). پوشه‌ی زیرخط‌دار یا ناقص (بی __init__.py یا apps.py) ماژول نیست.
ترتیب الفبایی است تا راه‌اندازی در همه‌ی نصب‌ها یکسان باشد.
"""

from pathlib import Path


def discover_modules(base_dir) -> list[str]:
    modules_dir = Path(base_dir) / "modules"
    if not modules_dir.is_dir():
        return []
    return [
        f"modules.{child.name}"
        for child in sorted(modules_dir.iterdir(), key=lambda p: p.name)
        if child.is_dir()
        and child.name.isidentifier()
        and not child.name.startswith("_")
        and (child / "__init__.py").is_file()
        and (child / "apps.py").is_file()
    ]
