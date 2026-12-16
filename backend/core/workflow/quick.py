"""
تأیید با یک کلیک از ایمیل (4.6b، از Gravity Flow): در ایمیل «کار تازه»، برای هر تصمیمی که یادداشت الزامی ندارد پیوندی
یک‌بارمصرف و زمان‌دار می‌آید. پیوند صفحه‌ی عمومی تأیید را باز می‌کند (/quick/<نشانه>) و با «ثبت» همان تصمیم به نام
گیرنده‌ی ایمیل انجام می‌شود (با همان بررسی‌های انجام کار: گیرنده یا جانشین، کار هنوز منتظر). نشانی سامانه از تنظیمات
«پیامک و ایمیل» (site_url) است؛ بی آن پیوندی ساخته نمی‌شود.
"""

from __future__ import annotations

import secrets
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from core.kernel.api import BusinessError
from core.kernel.validators import fa_digits
from core.messaging.service import config as messaging_config
from core.settings.service import read as read_settings

from .models import QuickAction, Task

COMMENT = "ثبت با پیوند ایمیل"


def eligible(decisions: list[dict]) -> list[dict]:
    return [d for d in decisions if d.get("comment") != "required"]


def email_links(task: Task, decisions: list[dict], fields: dict | None = None, data: dict | None = None):
    """تابع متن افزوده‌ی ایمیل هر گیرنده (برای notify(email_extra=...)).

    مرحله‌ای که فیلد الزامیِ پرنشده دارد پیوند یک‌کلیکی نمی‌گیرد؛ انجام‌دهنده باید از کارتابل فیلد را پر کند.
    """
    choices = eligible(decisions)
    if any(mode == "required" and not (data or {}).get(fid) for fid, mode in (fields or {}).items()):
        choices = []

    def extra(user) -> str:
        site = (messaging_config().get("site_url") or "").rstrip("/")
        if not site or not choices:
            return ""
        days = read_settings("system")["quick_link_days"]
        lines = [f"تصمیم بدون ورود به سامانه (پیوند یک‌بارمصرف، تا {fa_digits(days)} روز):"]
        for d in choices:
            token = secrets.token_urlsafe(32)
            QuickAction.objects.create(token=token, task=task, user=user, decision=d["value"], expires_at=timezone.now() + timedelta(days=days))
            lines.append(f"{d['label']}: {site}/quick/{token}")
        return "\n".join(lines)

    return extra


def state(action: QuickAction | None) -> str:
    if action is None:
        return "invalid"
    if action.used_at:
        return "used"
    if action.expires_at <= timezone.now():
        return "expired"
    if action.task.status != Task.Status.OPEN:
        return "closed"
    return "ready"


def find(token: str) -> QuickAction | None:
    return QuickAction.objects.select_related("task__request__process", "task__request__requester", "user").filter(token=token).first()


def use(token: str) -> QuickAction:
    from core.kernel.api import LicenseBlocked
    from core.licensing.service import status as license_status

    from . import service

    # پس از انقضای لایسنس تصمیم تازه با پیوند ایمیل هم اجرا نمی‌شود؛ خواندن وضعیت پیوند باز است.
    if license_status().expired:
        raise LicenseBlocked("اعتبار لایسنس سامانه تمام شده و فقط مشاهده‌ی اطلاعات ممکن است؛ برای تمدید با راهبر سامانه تماس بگیرید.")
    with transaction.atomic():
        action = QuickAction.objects.select_for_update().filter(token=token).first()
        if state(action) != "ready":
            raise BusinessError(MESSAGES[state(action)])
        try:
            service.complete(action.task, action.user, action.decision, COMMENT)
        except PermissionDenied:
            raise BusinessError("این کار دیگر به شما سپرده نیست (مثلاً همکار دیگری آن را برداشته است).") from None
        # پیوندهای دیگر همان ایمیل (تصمیم‌های دیگر همین کار) هم بسته می‌شوند؛ در «همه‌ی گیرنده‌ها» کار پس از نظر باز می‌ماند
        QuickAction.objects.filter(task_id=action.task_id, user_id=action.user_id, used_at=None).update(used_at=timezone.now())
    return find(token)


MESSAGES = {
    "invalid": "این پیوند معتبر نیست.",
    "used": "این پیوند پیش‌تر استفاده شده است.",
    "expired": "مهلت این پیوند گذشته است؛ کار را از کارتابل انجام دهید.",
    "closed": "این کار دیگر منتظر نیست (انجام شده یا لغو شده است).",
    "ready": "",
}
