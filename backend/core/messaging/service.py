"""
فرستادن پیامک و ایمیل از طریق صف کارها (با تلاش دوباره) و ثبت در سابقه‌ی ارسال‌ها.

    from core.messaging.service import queue
    queue("sms", user, text, kind="accounts.password_changed")
"""

import contextlib
import re
from datetime import timedelta

from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from core.jobs.models import Job
from core.jobs.service import enqueue
from core.kernel.registry import notification_kinds
from core.kernel.secrets import decrypt
from core.settings.service import read as read_settings

from . import providers
from .models import Delivery

_DIGITS = re.compile(r"[0-9۰-۹٠-٩]{4,}")

# claim ارسال پس از این مدت کهنه است (فرستنده مرده) و ارسال دوباره ممکن می‌شود.
CLAIM_STALE_SECONDS = 120
# ارسال در صفِ بی کار ارسال، پس از این مهلت یتیم شمرده و جاروب می‌شود.
ORPHAN_GRACE_SECONDS = 60


def is_direct(kind: str) -> bool:
    """نوع direct (کد ورود/بازیابی)؛ متن و متغیرهایش راز است و در سابقه نمی‌ماند."""
    return any(k.code == kind and k.direct for k in notification_kinds())


def mask_text(text: str) -> str:
    return _DIGITS.sub("******", text or "")


def mask_values(values: list) -> list:
    return [[name, "******"] for name, _value in values or []]


def config() -> dict:
    return read_settings("messaging")


def available(channel: str) -> bool:
    cfg = config()
    return bool(cfg["sms_provider"]) if channel == "sms" else bool(cfg["email_enabled"])


def address(channel: str, user) -> str:
    return (user.mobile if channel == "sms" else user.email) or ""


def _sender_name() -> str:
    org = read_settings("org-profile")
    return org["short_name"] or org["name"] or "نیک‌یار"


def _subject(title: str) -> str:
    return f"{_sender_name()}: {title}"


def queue(channel: str, user, text: str, *, kind: str = "", title: str = "", url: str = "", pattern: str = "", values: list | None = None) -> Delivery | None:
    """
    ارسال در صف؛ اگر کانال تنظیم نشده یا کاربر شماره/ایمیل ندارد، چیزی فرستاده نمی‌شود. pattern و values برای پیامک
    الگویی (کد الگوی درگاه و [(نام، مقدار)، …])؛ متن همچنان در سابقه‌ی ارسال‌ها می‌ماند.
    """
    to = address(channel, user)
    if not to or not available(channel):
        return None
    site = config()["site_url"].rstrip("/")
    body = f"{text}\n{site}{url}" if site and url and channel == "email" else text
    sms_pattern = pattern if channel == "sms" else ""
    direct = is_direct(kind)
    fields = dict(
        channel=channel,
        user=user,
        to=to,
        kind=kind,
        subject=_subject(title) if channel == "email" else "",
        # نوع direct بی‌درنگ فرستاده می‌شود (send_immediately)؛ در صف هم متن راز ذخیره نمی‌شود.
        text=mask_text(body) if direct else body,
        pattern=sms_pattern,
        values=mask_values(values) if direct and sms_pattern else ([list(v) for v in values or []] if sms_pattern else []),
    )
    if direct:
        delivery = Delivery.objects.create(**fields)
        # متن واقعی در پایگاه نیست، پس ارسال direct همیشه بی‌درنگ است و در صف نمی‌ماند.
        delivery._real_text, delivery._real_values = body, [list(v) for v in values or []]
        send_now(delivery)
    else:
        # ردیف ارسال و کار صف در یک تراکنش‌اند؛ خرابی میان آن‌ها ارسال یتیم نمی‌سازد.
        with transaction.atomic():
            delivery = Delivery.objects.create(**fields)
            enqueue("messaging.send", delivery_id=delivery.pk)
    return delivery


def send_now(delivery: Delivery) -> bool:
    """یک ارسال؛ خطا (DeliveryError) ثبت و دوباره پرتاب می‌شود تا صف کارها دوباره تلاش کند.

    ارسال پیش از صدا زدن درگاه claim می‌شود و تلاش همان‌جا ثبت می‌شود؛ اجرای دوباره‌ی کار روی ارسال
    انجام‌شده یا در حال ارسال، پیام را دوباره نمی‌فرستد (False یعنی همین ارسال انجام نشد).
    """
    now = timezone.now()
    claimed = (
        Delivery.objects.filter(pk=delivery.pk, status__in=[Delivery.Status.QUEUED, Delivery.Status.FAILED])
        .filter(Q(claimed_at__isnull=True) | Q(claimed_at__lte=now - timedelta(seconds=CLAIM_STALE_SECONDS)))
        .update(claimed_at=now, attempts=F("attempts") + 1)
    )
    if not claimed:
        delivery.refresh_from_db()
        return False
    delivery.attempts += 1
    delivery.claimed_at = now
    cfg = config()
    # متن واقعی نوع direct فقط در حافظه‌ی همین ارسال است و در پایگاه پوشیده ذخیره شده.
    text = getattr(delivery, "_real_text", delivery.text)
    values = getattr(delivery, "_real_values", delivery.values)
    try:
        if delivery.channel == "sms":
            providers.send_sms(cfg, decrypt(cfg["sms_api_key"]), delivery.to, text, delivery.pattern, values)
        else:
            providers.send_email(cfg, decrypt(cfg["smtp_password"]), delivery.to, delivery.subject, text, _sender_name())
    except providers.DeliveryError as e:
        delivery.status, delivery.error, delivery.claimed_at = Delivery.Status.FAILED, str(e)[:500], None
        delivery.save(update_fields=["status", "error", "claimed_at"])
        raise
    except Exception:
        Delivery.objects.filter(pk=delivery.pk, claimed_at=now).update(claimed_at=None)
        delivery.claimed_at = None
        raise
    delivery.status, delivery.error, delivery.sent_at, delivery.claimed_at = Delivery.Status.SENT, "", timezone.now(), None
    delivery.save(update_fields=["status", "error", "sent_at", "claimed_at"])
    return True


def sweep_orphans(now=None) -> int:
    """ارسال‌های در صفِ بی کار ارسال (یتیمِ خرابی قدیمی) را دوباره در صف می‌گذارد.

    ارسال direct هرگز جاروب نمی‌شود (متنش پوشیده است) و ارسالی که کار فعال دارد دوباره صف نمی‌شود.
    """
    now = now or timezone.now()
    direct_kinds = [k.code for k in notification_kinds() if k.direct]
    candidates = (
        Delivery.objects.filter(status=Delivery.Status.QUEUED, created_at__lte=now - timedelta(seconds=ORPHAN_GRACE_SECONDS))
        .exclude(kind__in=direct_kinds)
        .filter(Q(claimed_at__isnull=True) | Q(claimed_at__lte=now - timedelta(seconds=CLAIM_STALE_SECONDS)))
        .order_by("id")
        .values_list("id", flat=True)[:100]
    )
    swept = 0
    for delivery_id in list(candidates):
        with transaction.atomic():
            delivery = Delivery.objects.select_for_update().filter(pk=delivery_id, status=Delivery.Status.QUEUED).first()
            if delivery is None or is_direct(delivery.kind):
                continue
            active = Job.objects.filter(name="messaging.send", status__in=[Job.Status.QUEUED, Job.Status.RUNNING], payload__delivery_id=delivery_id).exists()
            if not active:
                enqueue("messaging.send", delivery_id=delivery_id)
                swept += 1
    return swept


def send_immediately(user, text: str, *, kind: str, pattern: str = "", values: list | None = None) -> Delivery:
    """
    پیامک بی‌درنگ (بی صف؛ مثل کد ورود که کاربر منتظرش است). DeliveryError با پیام فارسی اگر درگاه نپذیرد؛ ارسال در
    گزارش ارسال‌ها ثبت می‌شود.
    """
    direct = is_direct(kind)
    delivery = Delivery.objects.create(
        channel="sms",
        user=user,
        to=user.mobile,
        kind=kind,
        text=mask_text(text) if direct else text,
        pattern=pattern,
        values=mask_values(values) if direct and pattern else ([list(v) for v in values or []] if pattern else []),
    )
    if direct:
        delivery._real_text, delivery._real_values = text, [list(v) for v in values or []]
    send_now(delivery)
    return delivery


def check_connection() -> str:
    """«آزمون اتصال» درگاه پیامک با تنظیمات ذخیره‌شده: اعتبار حساب، یا DeliveryError با پیام درگاه."""
    cfg = config()
    return providers.credit(cfg, decrypt(cfg["sms_api_key"]))


def test(channel: str, to: str) -> Delivery:
    """ارسال آزمایشی بی‌درنگ (بدون صف) تا خطا همان لحظه دیده شود."""
    text = "پیام آزمایشی نیک‌یار: تنظیمات پیامک درست است." if channel == "sms" else "پیام آزمایشی نیک‌یار: تنظیمات ایمیل درست است."
    delivery = Delivery.objects.create(channel=channel, to=to, kind="", subject=_subject("پیام آزمایشی") if channel == "email" else "", text=text)
    with contextlib.suppress(providers.DeliveryError):
        send_now(delivery)
    return delivery
