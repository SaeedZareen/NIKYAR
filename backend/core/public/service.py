"""
پیگیری عمومی درخواست و اصالت سند چاپی (6.9).

دو نشانه‌ی جدا: کد پیگیری ۲۰ نویسه‌ای متقاضی و نشانه‌ی طولانی داخل QR اصالت؛
یک کد هر دو کار را نمی‌کند تا عکس سند وضعیت درخواست را لو ندهد. هر دو پیش‌فرض
خاموش‌اند (پیگیری برای هر فرایند، اصالت برای هر نوع سند) و در پایگاه فقط هش
SHA-256 می‌نشیند. پاسخ کد ناموجود/منقضی/باطل/فرایند خاموش یکسان است و سقف
تلاش فقط ناموفق‌ها را می‌شمارد تا سازمان پشت NAT قفل نشود.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from datetime import timedelta
from urllib.parse import urlparse

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from rest_framework.throttling import SimpleRateThrottle

from core.kernel.api import BusinessError
from core.kernel.registry import public_documents
from core.licensing.service import module_enabled
from core.licensing.service import status as license_status
from core.settings.service import read as read_settings

from .models import PublicToken

# الفبای Crockford Base32: بدون I/L/O/U اشتباه‌پذیر؛ ۲۰ نویسه = ۱۰۰ بیت
ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_LENGTH = 20
FAIL_WINDOW = 600  # ۱۰ دقیقه
FAIL_HOUR_WINDOW = 3600
SUCCESS_LIMIT = 60  # سقف موفق سبک در دقیقه از هر IP، تا سیل درخواست سرور را نخواباند
SUCCESS_WINDOW = 60

LIMITATION = (
    "این صفحه فقط نشان می‌دهد شماره و تاریخ این سند در سامانه‌ی سازمان ثبت شده است؛ "
    "اصل بودن کاغذ در دست شما را ثابت نمی‌کند و فتوکپی سند واقعی هم همین پاسخ را می‌گیرد. "
    "شماره و تاریخ روی کاغذ را با این صفحه مقایسه کنید."
)


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _derive(purpose: str, kind: str, subject_id: int, generation: int) -> bytes:
    """
    متن نشانه از کلید سامانه مشتق می‌شود (HMAC) و در پایگاه فقط هشش می‌نشیند؛
    پس صفحه‌ی متقاضی و چاپ دوباره همان کد/QR را نشان می‌دهند بی نگه‌داری متن،
    و نشت پایگاه به‌تنهایی هیچ کدی را لو نمی‌دهد.
    """
    message = f"nikyar-public:{purpose}:{kind}:{subject_id}:{generation}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), message, hashlib.sha256).digest()


def _code_of(subject_id: int, generation: int) -> str:
    number = int.from_bytes(_derive("tracking", "request", subject_id, generation)[:13], "big") >> 4  # ۱۰۰ بیت
    raw = "".join(ALPHABET[(number >> (5 * i)) & 31] for i in reversed(range(CODE_LENGTH)))
    return "-".join(raw[i : i + 4] for i in range(0, CODE_LENGTH, 4))


def _token_of(kind: str, subject_id: int, generation: int) -> str:
    return base64.urlsafe_b64encode(_derive("authenticity", kind, subject_id, generation)).rstrip(b"=").decode()


def _next_generation(purpose: str, kind: str, subject_id: int) -> int:
    last = (
        PublicToken.objects.filter(purpose=purpose, subject_kind=kind, subject_id=subject_id)
        .order_by("-generation")
        .values_list("generation", flat=True)
        .first()
    )
    return (last or 0) + 1


def normalize_code(value: str) -> str:
    """کد تایپ‌شده را یکدست می‌کند: حروف بزرگ، بی خط تیره و فاصله، و برگرداندن حروف اشتباه‌پذیر."""
    text = "".join(ch for ch in str(value or "").upper() if ch.isalnum())
    return text.translate(str.maketrans({"I": "1", "L": "1", "O": "0", "U": "V"}))


def _org() -> dict:
    profile = read_settings("org-profile")
    logo = f"/api/files/{profile['logo']}/download/?inline=1" if profile.get("logo") else ""
    return {"org_name": profile.get("name") or "", "logo_url": logo}


def _active(purpose: str, kind: str, subject_id: int) -> PublicToken | None:
    return (
        PublicToken.objects.filter(purpose=purpose, subject_kind=kind, subject_id=subject_id, revoked_at__isnull=True)
        .order_by("-created_at", "-pk")
        .first()
    )


def _revoke(purpose: str, kind: str, subject_id: int) -> None:
    PublicToken.objects.filter(purpose=purpose, subject_kind=kind, subject_id=subject_id, revoked_at__isnull=True).update(revoked_at=timezone.now())


# ─── کد پیگیری درخواست ────────────────────────────────────────────────────


def issue_tracking(request) -> str:
    """
    صدور کد پیگیری هنگام ارسال نهایی؛ خالی یعنی پیگیری این فرایند خاموش است یا
    لایسنس منقضی است (صدور کد تازه در انقضا نه، ولی پیگیری کد موجود باز می‌ماند).
    متن کد فقط همین یک بار برمی‌گردد و جایی ذخیره نمی‌شود.
    """
    if request.status == "draft" or not request.process.public_tracking or license_status().expired:
        return ""
    return _issue_tracking(request)


def _issue_tracking(request) -> str:
    with transaction.atomic():
        _revoke(PublicToken.Purpose.TRACKING, "request", request.pk)
        generation = _next_generation(PublicToken.Purpose.TRACKING, "request", request.pk)
        code = _code_of(request.pk, generation)
        PublicToken.objects.create(
            purpose=PublicToken.Purpose.TRACKING,
            subject_kind="request",
            subject_id=request.pk,
            token_hash=_hash(normalize_code(code)),
            generation=generation,
        )
    return code


def reissue_tracking(request) -> str:
    """صدور دوباره از صفحه‌ی درخواست خود متقاضی؛ کد قبلی باطل می‌شود."""
    if not request.process.public_tracking:
        raise BusinessError("پیگیری عمومی برای این فرایند روشن نیست.")
    if request.status == "draft":
        raise BusinessError("برای پیش‌نویس کد پیگیری صادر نمی‌شود؛ ابتدا درخواست را ارسال کنید.")
    if license_status().expired:
        raise BusinessError("اعتبار لایسنس سامانه تمام شده و صدور کد پیگیری تازه ممکن نیست؛ کد موجود همچنان کار می‌کند.")
    return _issue_tracking(request)


def tracking_state(request, user=None) -> dict:
    """وضعیت کد پیگیری برای صفحه‌ی درخواست؛ متن کد فقط برای خود متقاضی/ثبت‌کننده."""
    token = _active(PublicToken.Purpose.TRACKING, "request", request.pk)
    expires = None
    if request.finished_at:
        expires = request.finished_at + timedelta(days=read_settings("system")["public_code_days"])
    active = bool(token) and (expires is None or expires > timezone.now())
    mine = user is not None and user.pk in (request.requester_id, request.created_by_id)
    return {
        "enabled": bool(request.process.public_tracking),
        "active": active,
        "code": _code_of(request.pk, token.generation) if active and mine else "",
        "issued_at": token.created_at if token else None,
        "expires_at": expires,
    }


def _overall_status(request) -> tuple[str, str]:
    if request.status == "running":
        last = request.events.filter(kind="task").order_by("-at", "-pk").values_list("decision", flat=True).first()
        if last == "return":
            return "returned", "بازگشت برای اصلاح"
        return "running", "در حال بررسی"
    return {
        "completed": ("completed", "پایان‌یافته"),
        "rejected": ("rejected", "ردشده"),
        "cancelled": ("cancelled", "لغوشده"),
    }.get(request.status, ("running", "در حال بررسی"))


def track(code: str) -> dict | None:
    """
    وضعیت کلی درخواست برای کد معتبر؛ None برای هر حالت دیگر (ناموجود، منقضی،
    باطل، فرایند خاموش، ماژول خاموش) تا پاسخ بیرونی در همه یکسان باشد.
    """
    from core.workflow.models import Request
    from core.workflow.service import process_module

    raw = normalize_code(code)
    if len(raw) != CODE_LENGTH:
        return None
    token = PublicToken.objects.filter(purpose=PublicToken.Purpose.TRACKING, token_hash=_hash(raw)).first()
    if token is None or token.revoked_at is not None:
        return None
    request = Request.objects.select_related("process").filter(pk=token.subject_id).first()
    if request is None or request.status == Request.Status.DRAFT or not request.process.public_tracking:
        return None
    module = process_module(request.process)
    if module and not module_enabled(module):
        return None
    if request.finished_at and request.finished_at + timedelta(days=read_settings("system")["public_code_days"]) <= timezone.now():
        return None
    PublicToken.objects.filter(pk=token.pk).update(last_used_at=timezone.now())
    status, label = _overall_status(request)
    return {
        **_org(),
        "process_title": request.process.title,
        "number": request.number,
        "submitted_at": request.submitted_at,
        "status": status,
        "status_label": label,
        "updated_at": request.updated_at,
    }


# ─── اصالت سند و QR ───────────────────────────────────────────────────────


def site_url() -> str:
    """نشانی عمومی سازمان فقط وقتی HTTPS است برای QR به کار می‌رود؛ وگرنه خالی."""
    url = (read_settings("messaging").get("site_url") or "").rstrip("/")
    parsed = urlparse(url)
    return url if parsed.scheme == "https" and parsed.netloc else ""


def _document(kind: str, subject_id: int, user=None) -> dict | None:
    """
    سند برای QR/اصالت: {doc_type, number, issued_on, module, valid} یا None.
    با user فقط سندی که کاربر می‌بیند؛ بی user (صفحه‌ی عمومی) فقط وجود و اعتبار.
    نوع‌های ماژولی از رجیستری می‌آیند تا هسته ماژول را import نکند.
    """
    if kind == "request":
        from core.workflow.discussion import can_discuss
        from core.workflow.models import Request
        from core.workflow.service import process_module

        request = Request.objects.select_related("process").filter(pk=subject_id).first()
        if request is None or request.status == Request.Status.DRAFT:
            return None
        if user is not None and not can_discuss(user, request):
            return None
        return {
            "doc_type": f"درخواست {request.process.title}",
            "number": request.number,
            "issued_on": request.submitted_at.date() if request.submitted_at else None,
            "module": process_module(request.process) or "",
            "valid": request.status != Request.Status.CANCELLED,
        }
    if kind == "submission":
        from core.forms.models import Submission
        from core.forms.service import visible_submissions

        qs = visible_submissions(user) if user is not None else Submission.objects.select_related("form")
        sub = qs.filter(pk=subject_id, status=Submission.Status.SUBMITTED).first()
        if sub is None:
            return None
        return {
            "doc_type": f"ثبت فرم {sub.form.title}",
            "number": sub.number,
            "issued_on": sub.submitted_at.date() if sub.submitted_at else None,
            "module": "",
            "valid": True,
        }
    spec = public_documents().get(kind)
    if spec is None:
        return None
    return spec.provider_fn()(subject_id, user)


def document_qr(user, kind: str, subject_id: int, reissue: bool = False) -> dict:
    """
    نشانی QR اصالت برای برگه‌ی چاپ کاربر واردشده؛ خالی با دلیل فارسی وقتی اصالت
    این نوع سند خاموش است یا نشانی عمومی HTTPS تنظیم نشده. چاپ دوباره همان QR
    را می‌دهد؛ صدور نسخه‌ی تازه (reissue) نشانه‌های قبلی را باطل می‌کند.
    """
    doc = _document(kind, subject_id, user)
    if doc is None:
        return {"url": "", "reason": "", "missing": True}
    if not read_settings("system").get(f"public_doc_{kind}", False):
        return {"url": "", "reason": "اصالت سند برای این نوع سند در «تنظیمات › سامانه و امنیت» روشن نیست.", "missing": False}
    base = site_url()
    if not base:
        return {
            "url": "",
            "reason": "برای چاپ QR اصالت، «نشانی سامانه» در «تنظیمات › پیامک و ایمیل» باید نشانی عمومی HTTPS باشد.",
            "missing": False,
        }
    if license_status().expired and reissue:
        raise BusinessError("اعتبار لایسنس سامانه تمام شده و صدور نشانه‌ی اصالت تازه ممکن نیست؛ QR چاپ‌شده همچنان کار می‌کند.")
    with transaction.atomic():
        active = _active(PublicToken.Purpose.AUTHENTICITY, kind, subject_id)
        if active is not None and not reissue:
            raw = _token_of(kind, subject_id, active.generation)
            if _hash(raw) == active.token_hash:
                return {"url": f"{base}/verify/{raw}", "reason": "", "missing": False}
            # کلید سامانه عوض شده: نشانه‌ی تازه کنار قبلی، تا کاغذهای قبلی باطل نشوند
        if reissue:
            _revoke(PublicToken.Purpose.AUTHENTICITY, kind, subject_id)
        generation = _next_generation(PublicToken.Purpose.AUTHENTICITY, kind, subject_id)
        raw = _token_of(kind, subject_id, generation)
        PublicToken.objects.create(
            purpose=PublicToken.Purpose.AUTHENTICITY,
            subject_kind=kind,
            subject_id=subject_id,
            token_hash=_hash(raw),
            doc_type=doc["doc_type"],
            doc_number=doc["number"],
            issued_on=doc["issued_on"],
            module_code=doc["module"],
            generation=generation,
        )
    return {"url": f"{base}/verify/{raw}", "reason": "", "missing": False}


def revoke_document(user, kind: str, subject_id: int) -> None:
    """ابطال همه‌ی نشانه‌های اصالت یک سند؛ صفحه‌ی عمومی پس از آن «باطل‌شده» می‌گوید."""
    if _document(kind, subject_id, user) is None:
        raise BusinessError("سند پیدا نشد.")
    _revoke(PublicToken.Purpose.AUTHENTICITY, kind, subject_id)


def verify(raw: str) -> dict | None:
    """
    اصالت سند برای نشانه‌ی QR؛ None یعنی نشانه ناشناخته یا ماژول سند خاموش است.
    سند باطل‌شده/لغوشده/حذف‌شده پاسخ «باطل‌شده» می‌گیرد، چون خود کاغذ وجودش را لو داده.
    """
    token = PublicToken.objects.filter(purpose=PublicToken.Purpose.AUTHENTICITY, token_hash=_hash(str(raw or ""))).first()
    if token is None:
        return None
    if token.module_code and not module_enabled(token.module_code):
        return None
    doc = _document(token.subject_kind, token.subject_id)
    valid = token.revoked_at is None and doc is not None and doc["valid"]
    PublicToken.objects.filter(pk=token.pk).update(last_used_at=timezone.now())
    return {
        **_org(),
        "document_type": token.doc_type,
        "number": token.doc_number,
        "issued_on": token.issued_on,
        "validity": "valid" if valid else "revoked",
        "validity_label": "معتبر" if valid else "باطل‌شده",
        "limitation": LIMITATION,
    }


# ─── سقف تلاش (فقط ناموفق) ────────────────────────────────────────────────


class _Ident(SimpleRateThrottle):
    scope = "public"
    rate = "1000/min"


def _ident(request) -> str:
    # همان منطق DRF برای IP واقعی پشت پروکسی معتبر (NIKYAR_NUM_PROXIES)
    return _Ident().get_ident(request)


def _history(key: str, window: int) -> list[float]:
    now = time.time()
    return [at for at in cache.get(key, []) if at > now - window]


def _wait_for(request, buckets) -> int:
    ident = _ident(request)
    for name, window, cap in buckets:
        history = _history(f"{name}:{ident}", window)
        if len(history) >= cap:
            return max(1, int(window - (time.time() - history[0])) + 1)
    return 0


def fail_wait(request) -> int:
    """ثانیه‌ی انتظار سقف تلاش ناموفق این IP؛ فقط پاسخ ناموفق را می‌بندد، کد معتبر قفل نمی‌شود."""
    limit = read_settings("system")["public_fail_limit"]
    return _wait_for(request, (("public-fail-10m", FAIL_WINDOW, limit), ("public-fail-1h", FAIL_HOUR_WINDOW, limit * 5)))


def success_wait(request) -> int:
    """سقف موفق سبک ضد سیل درخواست از هر IP."""
    return _wait_for(request, (("public-ok-1m", SUCCESS_WINDOW, SUCCESS_LIMIT),))


def record_attempt(request, success: bool) -> None:
    ident = _ident(request)
    now = time.time()
    if success:
        key = f"public-ok-1m:{ident}"
        cache.set(key, [*_history(key, SUCCESS_WINDOW), now], SUCCESS_WINDOW)
        return
    for key, window in ((f"public-fail-10m:{ident}", FAIL_WINDOW), (f"public-fail-1h:{ident}", FAIL_HOUR_WINDOW)):
        cache.set(key, [*_history(key, window), now], window)
