from django.apps import AppConfig
from django.conf import settings


class KernelConfig(AppConfig):
    name = "core.kernel"
    label = "kernel"
    verbose_name = "هسته"

    def ready(self):
        from . import checks, collation  # noqa: F401  ثبت system check قرارداد ماژول و مرتب‌سازی فارسی
        from .registry import enum_overrides

        # enum سند API ماژول‌ها را خودشان اعلام می‌کنند؛ تنظیمات هسته نام ماژول را نمی‌شناسد (بسته‌ی ۱۶).
        overrides = settings.SPECTACULAR_SETTINGS.setdefault("ENUM_NAME_OVERRIDES", {})
        overrides.update(enum_overrides())
