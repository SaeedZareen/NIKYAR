"""
دسترسی به فایل ذخیره‌شده: بارگذارنده، صاحب امضا، شرکت‌کننده/بیننده‌ی رکوردی که فایل را واقعاً
نگه می‌دارد (ثبت فرم، درخواست گردش کار، تعریف فرم، رکورد ماژول) و لوگوی جاری سازمان برای همه.
دانستن شناسه‌ی فایل به‌تنهایی دسترسی نمی‌آورد و تایپ آن در متن ثبت خود کاربر هم ارجاع نیست
(ارجاع واقعی در references.py سنجیده می‌شود، نه جست‌وجوی متنی).

مرز هسته/ماژول (بسته‌ی ۱۶): فایل رکورد ماژول را خود ماژول با تابع اعلام‌شده در رجیستری
(nikyar_file_owners) داوری می‌کند؛ هسته هیچ ماژولی را import نمی‌کند و ماژول خارج از
لایسنس اصلاً صدا زده نمی‌شود.
"""

import logging

from django.utils.module_loading import import_string

from core.kernel.registry import file_access_checkers
from core.settings.service import read as read_settings

logger = logging.getLogger(__name__)

from . import references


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

    # صاحب‌های ارجاع از جدول ارجاع (بسته‌ی ۱۵)؛ دیدن رکورد صاحب همچنان با همان قاعده‌های قبلی سنجیده می‌شود.
    submission_ids = references.owner_ids(stored.pk, "submission")
    if submission_ids and form_service.visible_submissions(user).filter(pk__in=submission_ids).exists():
        return True
    version_ids = references.owner_ids(stored.pk, "form_version")
    versions = FormVersion.objects.filter(pk__in=version_ids).select_related("form") if version_ids else []
    if any(form_service.can_design(user) or form_service.can_fill(user, v.form) or form_service.can_view(user, v.form) for v in versions):
        return True

    from core.workflow import discussion
    from core.workflow.models import Event, Request

    request_ids = references.owner_ids(stored.pk, "request")
    requests = Request.objects.filter(pk__in=request_ids) if request_ids else []
    if any(r.created_by_id == user.pk or r.requester_id == user.pk or discussion.can_discuss(user, r) for r in requests):
        return True
    # امضای تأییدکننده در پیگیری درخواست برای شرکت‌کنندگان همان درخواست دیده می‌شود.
    events = Event.objects.filter(actor__signature=stored).select_related("request")
    if any(discussion.can_discuss(user, e.request) for e in events):
        return True

    from core.licensing.service import module_enabled

    for path, module_code in file_access_checkers():
        if module_code and not module_enabled(module_code):
            continue
        try:
            if import_string(path)(user, stored):
                return True
        except Exception:
            # داور ماژول که شکست بخورد دسترسی نمی‌دهد؛ خطا در لاگ می‌ماند و بقیه‌ی داورها سنجیده می‌شوند.
            logger.exception("داوری دسترسی فایل ماژول شکست خورد: %s", path)
    return False
