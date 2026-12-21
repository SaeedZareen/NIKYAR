"""
سقف نگه‌داری داده‌های رشدکننده (بسته‌ی اصلاحی ۱۵، DB-05): اعلان خوانده‌شده، گزارش ارسال،
سوابق تغییرات و پیش‌نویس درخواست گردش کار مدت نگه‌داری قابل تنظیم در «تنظیمات › سامانه و امنیت»
دارند و چالش ورود و پیوند یک‌کلیکی منقضی/مصرف‌شده پاک می‌شوند. تاریخچه‌ی درخواست و ثبت نهایی
هرگز پاک نمی‌شود؛ اعلان خوانده‌نشده و ارسال در صف هم می‌مانند.
"""

from __future__ import annotations

from datetime import timedelta

from django.db import transaction
from django.db.models import Q
from django.utils import timezone


def run(now=None) -> dict[str, int]:
    from core.accounts.models import LoginChallenge
    from core.audit.models import AuditLog
    from core.files import service as files
    from core.forms import engine as form_engine
    from core.messaging.models import Delivery
    from core.notifications.models import Notification
    from core.public.models import PublicToken
    from core.settings.service import read as read_settings
    from core.workflow.models import QuickAction, Request

    now = now or timezone.now()
    system = read_settings("system")

    def cutoff(days: int):
        return now - timedelta(days=days)

    result = {}
    result["notifications"] = Notification.objects.filter(read_at__isnull=False, read_at__lt=cutoff(system["notifications_keep_days"])).delete()[0]
    result["deliveries"] = Delivery.objects.filter(
        status__in=[Delivery.Status.SENT, Delivery.Status.FAILED], created_at__lt=cutoff(system["deliveries_keep_days"])
    ).delete()[0]
    result["audit"] = AuditLog.objects.filter(at__lt=cutoff(system["audit_keep_days"])).delete()[0]
    result["login_challenges"] = LoginChallenge.objects.filter(Q(expires_at__lt=now) | Q(used=True)).delete()[0]
    result["quick_actions"] = QuickAction.objects.filter(Q(expires_at__lt=now) | Q(used_at__isnull=False)).delete()[0]
    # نشانه‌ی پیگیری باطل‌شده‌ی کهنه پاک می‌شود (پاسخش با ناموجود یکی است)؛ نشانه‌ی اصالت
    # باطل‌شده می‌ماند تا صفحه‌ی سند چاپی برای همیشه «باطل‌شده» بگوید، نه «پیدا نشد».
    result["public_tokens"] = PublicToken.objects.filter(purpose=PublicToken.Purpose.TRACKING, revoked_at__lt=cutoff(system["public_code_days"])).delete()[0]
    # سابقه‌ی ارسال وب‌هوک (6.10) مثل گزارش ارسال پیامک/ایمیل نگه داشته می‌شود؛ رویداد در صف هرگز پاک نمی‌شود
    from core.integrations.models import ExternalCall, WebhookDelivery, WebhookEvent

    result["webhook_events"] = (
        WebhookEvent.objects.filter(created_at__lt=cutoff(system["deliveries_keep_days"])).exclude(deliveries__status=WebhookDelivery.Status.QUEUED).delete()[0]
    )
    # سابقه‌ی فراخوانی بیرونی فرایند (6.10 گام دوم) هم همان مدت؛ در صف هرگز پاک نمی‌شود
    result["external_calls"] = (
        ExternalCall.objects.filter(created_at__lt=cutoff(system["deliveries_keep_days"])).exclude(status=ExternalCall.Status.QUEUED).delete()[0]
    )

    drafts = Request.objects.filter(status=Request.Status.DRAFT, updated_at__lt=cutoff(system["request_draft_days"])).select_related("version__form_version")
    removed = 0
    for draft in drafts:
        form_version = draft.version.form_version if draft.version_id else None
        ids = form_engine.file_ids(form_version.definition if form_version else {}, draft.data)
        with transaction.atomic():
            draft.delete()
            for file_id in ids:
                transaction.on_commit(lambda file_id=file_id: files.release(file_id))
        removed += 1
    result["request_drafts"] = removed
    return result
