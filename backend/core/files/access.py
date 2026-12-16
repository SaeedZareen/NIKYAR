"""
دسترسی به فایل ذخیره‌شده: بارگذارنده، صاحب امضا، شرکت‌کننده/بیننده‌ی رکوردی که فایل را نگه می‌دارد
(ثبت فرم، درخواست گردش کار، تعریف فرم، پرونده‌ی پرسنلی) و لوگوی جاری سازمان برای همه.
دانستن شناسه‌ی فایل به‌تنهایی دسترسی نمی‌آورد.
"""

from django.db.models import TextField
from django.db.models.functions import Cast

from core.settings.service import read as read_settings


def _json_contains(queryset, field: str, file_id) -> bool:
    return queryset.annotate(_text=Cast(field, TextField())).filter(_text__icontains=str(file_id)).exists()


def is_current_logo(stored) -> bool:
    """فقط لوگوی جاری سازمان عمومی است؛ پرچم is_public به‌تنهایی چیزی را عمومی نمی‌کند."""
    return str(stored.pk) == str(read_settings("org-profile").get("logo") or "")


def can_access(user, stored) -> bool:
    if is_current_logo(stored):
        return True
    if not user.is_authenticated:
        return False
    if user.is_superuser or stored.uploaded_by_id == user.pk:
        return True
    if user.signature_id == stored.pk:
        return True

    from core.forms import service as form_service
    from core.forms.models import FormVersion

    if _json_contains(form_service.visible_submissions(user), "data", stored.pk):
        return True
    versions = FormVersion.objects.select_related("form").annotate(_text=Cast("definition", TextField())).filter(_text__icontains=str(stored.pk))
    if any(form_service.can_design(user) or form_service.can_fill(user, v.form) or form_service.can_view(user, v.form) for v in versions):
        return True

    from core.workflow import discussion
    from core.workflow.models import Event, Request

    requests = Request.objects.annotate(_text=Cast("data", TextField())).filter(_text__icontains=str(stored.pk))
    if any(r.created_by_id == user.pk or r.requester_id == user.pk or discussion.can_discuss(user, r) for r in requests):
        return True
    # امضای تأییدکننده در پیگیری درخواست برای شرکت‌کنندگان همان درخواست دیده می‌شود.
    events = Event.objects.filter(actor__signature=stored).select_related("request")
    if any(discussion.can_discuss(user, e.request) for e in events):
        return True

    try:
        from modules.hr import access as hr_access
        from modules.hr.models import Document, Education
    except Exception:  # ماژول پرسنلی در این نصب نیست
        return False
    readable = hr_access.readable(user)
    if readable.filter(photo=stored).exists() or _json_contains(readable, "extra", stored.pk):
        return True
    if Education.objects.filter(certificate=stored, employee__in=readable).exists():
        return True
    return Document.objects.filter(file=stored, employee__in=readable).exists()
