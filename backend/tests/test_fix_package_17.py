"""بسته‌ی اصلاحی ۱۷ — رابط (مدرک: P2-۲، P2-۴، P2-۵ و P3های گزارش رابط بررسی عمیق هسته، ۲۰۲۶-۱۲-۱۸).

سمت بک‌اند این بسته: نسخه‌ی نمایشی با «مرخصی روزانه»ی فعال شروع می‌شود تا سفر اصلی
بی‌درنگ دیده شود، و نام مدیر سامانه در محصول یکدست است (نه «راهبر سامانه» و «مدیر کل»).
بقیه‌ی یافته‌ها فرانت‌اندند و تستشان در vitest و e2e است.
"""

import re
from pathlib import Path

import pytest
from django.conf import settings
from django.core.management import call_command

from core.workflow.models import Process


@pytest.mark.django_db
def test_demo_seed_activates_daily_leave():
    """نسخه‌ی نمایشی خالی نیست: مرخصی روزانه از اول فعال و برای همه قابل ثبت است."""
    call_command("seed_demo", verbosity=0)
    leave = Process.objects.get(ready="hr-leave")
    assert leave.is_active and leave.start_by_everyone
    assert leave.form.versions.filter(published_at__isnull=False).exists()


@pytest.mark.django_db
def test_demo_seed_activates_only_daily_leave_and_is_idempotent():
    """کنترل منفی: بقیه‌ی فرایندهای آماده فعال نمی‌شوند و اجرای دوباره تکراری نمی‌سازد."""
    call_command("seed_demo", verbosity=0)
    call_command("seed_demo", verbosity=0)
    assert Process.objects.filter(ready="hr-leave").count() == 1
    assert list(Process.objects.filter(is_active=True).values_list("ready", flat=True)) == ["hr-leave"]


def test_one_name_for_system_admin_in_product_code():
    """یک نام برای مشتری: «مدیر سامانه»؛ «راهبر» و «مدیر کل» در کد محصول (نه اسناد تاریخی) نیست."""
    root = Path(settings.BASE_DIR).parent
    offenders = []
    for base, patterns in (
        (root / "frontend" / "src", ("*.ts", "*.tsx")),
        (root / "backend" / "core", ("*.py",)),
        (root / "backend" / "modules", ("*.py",)),
        (root / "backend" / "config", ("*.py",)),
    ):
        for pattern in patterns:
            for path in base.rglob(pattern):
                if path.name == "schema.d.ts" or "__pycache__" in path.parts:
                    continue
                text = path.read_text(encoding="utf-8")
                if re.search(r"راهبر|مدیر کل", text):
                    offenders.append(str(path.relative_to(root)))
    assert offenders == []
