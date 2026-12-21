"""
منطق اتصال بیرونی (6.10): تنظیمات، کلید API، مقصد وب‌هوک، صدور رویداد (outbox)، ارسال و
اقدام «فراخوانی بیرونی» طراح فرایند (گام دوم؛ اطلاع‌رسانی پس‌زمینه، نه دروازه‌ی تصمیم).

مرزهای امن:
- کلید اصلی پیش‌فرض خاموش است؛ خاموش یعنی مسیرهای /api/v1/ بسته و هیچ وب‌هوکی فرستاده نمی‌شود،
  حتی با کلید و مقصد ساخته‌شده‌ی قبلی.
- متن کلید فقط هش شده نگه داشته می‌شود؛ راز وب‌هوک رمز شده (برای امضای هر ارسال لازم است).
- مقصد داخلی شبکه‌ی سازمان با هشدار و تأیید آگاهانه مجاز است؛ فراداده‌ی ابری و خود سرور
  نیک‌یار همیشه بسته‌اند و پاسخ تغییرمسیر دنبال نمی‌شود.
- در انقضای لایسنس خواندن با کلید باز است، نوشتن بسته و وب‌هوک رویداد تازه نمی‌فرستد.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import socket
import ssl
import time
import urllib.error
import urllib.request
from datetime import timedelta
from urllib.parse import urlparse

from django.core.cache import cache
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from rest_framework import exceptions

from core.audit.models import AuditLog
from core.audit.service import record
from core.kernel.secrets import decrypt, encrypt
from core.kernel.validators import fa_digits

from .models import EVENTS, SCOPES, ApiKey, ExternalCall, WebhookDelivery, WebhookDestination, WebhookEvent

log = logging.getLogger("nikyar.integrations")

CONFIG_SECTION = "integrations"
# فاصله‌ی تلاش‌های دوباره‌ی وب‌هوک (دقیقه): ۱، ۵، ۱۵، ۶۰ و بعد دو برابر
RETRY_DELAYS_MINUTES = (1, 5, 15, 60)
WEBHOOK_TIMEOUT_SECONDS = 10
DELIVER_TASK = "integrations.webhook_deliver"
CALL_TASK = "integrations.external_call"


class IntegrationError(exceptions.APIException):
    """خطای اتصال بیرونی با کد ماشینی ثابت برای نرم‌افزار بیرونی."""

    status_code = 400

    def __init__(self, message: str, code: str, status_code: int = 400, fields: dict | None = None):
        super().__init__(message)
        self.default_code = code
        self.status_code = status_code
        self.fields = fields or {}


# ─── تنظیمات ─────────────────────────────────────────────────────────────


def read_config() -> dict:
    from core.settings.service import read

    return read(CONFIG_SECTION)


def write_config(request, values: dict) -> dict:
    """ذخیره‌ی تنظیمات اتصال با حسابرسی؛ فقط با مجوز integrations.manage (نما آن را می‌سنجد)."""
    from core.settings.service import write

    return write(request, CONFIG_SECTION, values)


def enabled() -> bool:
    return bool(read_config()["enabled"])


def license_expired() -> bool:
    from core.licensing import service as licensing

    return licensing.status().expired


# ─── کلید API ────────────────────────────────────────────────────────────


def _new_key_text() -> str:
    return "nky_" + secrets.token_urlsafe(36)


def key_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@transaction.atomic
def create_key(request, *, name, user, scopes, all_processes, processes, expires_at=None) -> tuple[ApiKey, str]:
    """ساخت کلید؛ متن کامل فقط در همین پاسخ برمی‌گردد و هیچ‌جا ذخیره نمی‌شود."""
    scopes = [s for s in scopes if s in SCOPES]
    if not scopes:
        raise IntegrationError("دست‌کم یک دامنه‌ی دسترسی انتخاب کنید.", "validation_error", fields={"scopes": "دست‌کم یک دامنه‌ی دسترسی انتخاب کنید."})
    text = _new_key_text()
    key = ApiKey.objects.create(
        name=name,
        user=user,
        key_hash=key_hash(text),
        prefix=text[:12],
        scopes=scopes,
        all_processes=all_processes,
        expires_at=expires_at,
        created_by=request.user if request else None,
    )
    if not all_processes:
        key.processes.set(processes)
    record(
        request,
        AuditLog.Action.CREATE,
        key,
        {"name": {"label": "نام", "old": "", "new": name}, "scopes": {"label": "دامنه", "old": "", "new": "، ".join(scopes)}},
    )
    return key, text


@transaction.atomic
def rotate_key(request, key: ApiKey) -> tuple[ApiKey, str]:
    """چرخش: کلید تازه با همان تنظیمات کنار قبلی ساخته می‌شود؛ قبلی تا ابطال دستی کار می‌کند."""
    return create_key(
        request,
        name=key.name,
        user=key.user,
        scopes=list(key.scopes),
        all_processes=key.all_processes,
        processes=list(key.processes.all()),
        expires_at=key.expires_at,
    )


def revoke_key(request, key: ApiKey) -> ApiKey:
    if key.revoked_at is None:
        key.revoked_at = timezone.now()
        key.save(update_fields=["revoked_at"])
        record(request, AuditLog.Action.UPDATE, key, {"revoked": {"label": "ابطال", "old": "", "new": "باطل شد"}})
    return key


def authenticate_key(text: str) -> ApiKey | None:
    """کلید معتبر (باطل‌نشده، منقضی‌نشده، کاربر سامانه‌ای فعال) یا None؛ مقایسه روی هش است."""
    if not text or not text.startswith("nky_"):
        return None
    key = ApiKey.objects.select_related("user").filter(key_hash=key_hash(text)).first()
    if key is None or key.revoked_at is not None or not key.user.is_active:
        return None
    if key.expires_at is not None and key.expires_at <= timezone.now():
        return None
    return key


def audit_invalid_key(request) -> None:
    """رد شدن کلید نامعتبر در حسابرسی، بی متن کلید و با سقف یک بار در دقیقه از هر نشانی تا سیل نسازد."""
    ip = request.META.get("REMOTE_ADDR", "") if request else ""
    marker = f"integrations:invalid-key-audit:{ip}"
    if cache.get(marker):
        return
    cache.set(marker, 1, 60)
    record(request, AuditLog.Action.LOGIN_FAILED, None, {}, label="کلید API نامعتبر")


def check_rate(key: ApiKey) -> int | None:
    """سقف نرخ هر کلید در دقیقه؛ None یعنی مجاز، وگرنه ثانیه‌های انتظار تا تلاش دوباره."""
    limit = int(read_config()["rate_per_minute"])
    now = int(time.time())
    cache_key = f"integrations:rate:{key.pk}:{now // 60}"
    try:
        count = cache.incr(cache_key)
    except ValueError:
        cache.add(cache_key, 1, 120)
        count = 1
    if count <= limit:
        return None
    return 60 - (now % 60)


def touch_key(key: ApiKey) -> None:
    ApiKey.objects.filter(pk=key.pk).update(last_used_at=timezone.now(), use_count=F("use_count") + 1)


def key_allows_process(key: ApiKey, process) -> bool:
    return key.all_processes or key.processes.filter(pk=process.pk).exists()


# ─── مقصد وب‌هوک و مرز SSRF ──────────────────────────────────────────────

_METADATA_HOSTS = {"metadata.google.internal", "metadata.goog"}
_METADATA_IPS = {"169.254.169.254", "fd00:ec2::254", "100.100.100.200"}


def _resolve(hostname: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    """نشانی‌های IP نام میزبان؛ نام حل‌نشده فهرست خالی می‌دهد (هنگام ارسال دوباره سنجیده می‌شود)."""
    try:
        infos = socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        return []
    addresses = []
    for info in infos:
        try:
            addresses.append(ipaddress.ip_address(info[4][0]))
        except ValueError:
            continue
    return addresses


def _own_addresses() -> set[str]:
    """نشانی‌های خود این سرور (نام میزبان و حل آن)؛ مقصد به خود سرور نیک‌یار همیشه بسته است."""
    names = {socket.gethostname(), socket.getfqdn()}
    addresses = set()
    for name in names:
        addresses.update(str(ip) for ip in _resolve(name))
    return addresses


def classify_destination(url: str) -> bool:
    """
    سنجش نشانی مقصد؛ True یعنی مقصد داخلی شبکه‌ی سازمان (نیازمند تأیید آگاهانه).
    فراداده‌ی ابری، خود سرور و نشانی‌های پیوندمحلی همیشه رد می‌شوند.
    """
    parsed = urlparse(url or "")
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise IntegrationError("نشانی مقصد باید http یا https باشد.", "destination_not_allowed", fields={"url": "نشانی با http:// یا https:// شروع شود."})
    try:
        _ = parsed.port
    except ValueError:
        raise IntegrationError("درگاه نشانی مقصد نامعتبر است.", "destination_not_allowed", fields={"url": "نشانی را بررسی کنید."}) from None
    if parsed.username or parsed.password:
        raise IntegrationError("نام کاربری و گذرواژه در نشانی مقصد مجاز نیست.", "destination_not_allowed", fields={"url": "نام کاربری را از نشانی بردارید."})
    hostname = parsed.hostname.lower().rstrip(".")
    if hostname in _METADATA_HOSTS:
        raise IntegrationError("این نشانی فراداده‌ی ابری است و مقصد وب‌هوک نمی‌شود.", "destination_not_allowed", fields={"url": "نشانی دیگری انتخاب کنید."})
    try:
        literal = ipaddress.ip_address(hostname)
        addresses = [literal]
    except ValueError:
        literal = None
        addresses = _resolve(hostname)
    own = _own_addresses()
    for ip in addresses:
        text = str(ip)
        if text in _METADATA_IPS or ip.is_link_local:
            raise IntegrationError(
                "این نشانی فراداده‌ی ابری یا پیوندمحلی است و مقصد وب‌هوک نمی‌شود.", "destination_not_allowed", fields={"url": "نشانی دیگری انتخاب کنید."}
            )
        if ip.is_loopback or ip.is_unspecified or text in own:
            raise IntegrationError(
                "مقصد وب‌هوک خود سرور نیک‌یار نمی‌شود.", "destination_not_allowed", fields={"url": "نشانی نرم‌افزار مقصد را بدهید، نه خود نیک‌یار."}
            )
    if hostname in ("localhost",) or hostname.endswith(".localhost") or hostname in (socket.gethostname().lower(), socket.getfqdn().lower()):
        raise IntegrationError("مقصد وب‌هوک خود سرور نیک‌یار نمی‌شود.", "destination_not_allowed", fields={"url": "نشانی نرم‌افزار مقصد را بدهید، نه خود نیک‌یار."})
    if literal is not None:
        return not literal.is_global
    if addresses:
        return any(not ip.is_global for ip in addresses)
    # نام حل‌نشد: نام تک‌برچسبی یا پسوند داخلی، داخلی است؛ نام عمومی‌نما هنگام ارسال دوباره
    # سنجیده می‌شود و اگر آن‌وقت به نشانی داخلی حل شود و تأیید نشده باشد ارسال بسته می‌شود.
    return "." not in hostname or hostname.endswith((".local", ".internal", ".lan", ".home", ".corp", ".intranet"))


def validate_destination(url: str, confirm_internal: bool) -> bool:
    is_internal = classify_destination(url)
    if is_internal and not confirm_internal:
        raise IntegrationError(
            "این مقصد داخل شبکه‌ی سازمان است؛ نیک‌یار به نشانی داخلی درخواست می‌فرستد. اگر مطمئنید تأیید کنید.",
            "internal_destination_confirmation_required",
            fields={"url": "مقصد داخلی است و تأیید آگاهانه می‌خواهد."},
        )
    return is_internal


def _new_secret() -> str:
    return "whsec_" + secrets.token_urlsafe(32)


@transaction.atomic
def create_destination(request, *, name, url, events, include_data, is_active, confirm_internal) -> tuple[WebhookDestination, str]:
    events = [e for e in events if e in EVENTS]
    if not events:
        raise IntegrationError("دست‌کم یک رویداد انتخاب کنید.", "validation_error", fields={"events": "دست‌کم یک رویداد انتخاب کنید."})
    is_internal = validate_destination(url, confirm_internal)
    secret = _new_secret()
    destination = WebhookDestination.objects.create(
        name=name,
        url=url,
        events=events,
        include_data=include_data,
        is_active=is_active,
        is_internal=is_internal,
        secret_encrypted=encrypt(secret),
        created_by=request.user if request else None,
    )
    record(request, AuditLog.Action.CREATE, destination, {"url": {"label": "نشانی", "old": "", "new": url}})
    return destination, secret


def rotate_secret(request, destination: WebhookDestination) -> str:
    secret = _new_secret()
    destination.secret_encrypted = encrypt(secret)
    destination.save(update_fields=["secret_encrypted", "updated_at"])
    record(request, AuditLog.Action.UPDATE, destination, {"secret": {"label": "راز امضا", "old": "", "new": "چرخانده شد"}})
    return secret


# ─── صدور رویداد (outbox) ────────────────────────────────────────────────


def _request_payload(request_row, event_type: str) -> dict:
    from core.workflow.models import Task

    steps = list(request_row.tasks.filter(status=Task.Status.OPEN).order_by("created_at", "pk").values_list("title", flat=True))
    return {
        "request": {
            "id": request_row.pk,
            "number": request_row.number,
            "status": request_row.status,
            "current_steps": steps,
            "process": {"code": request_row.process.code, "title": request_row.process.title},
            "created_at": request_row.created_at.isoformat() if request_row.created_at else None,
            "submitted_at": request_row.submitted_at.isoformat() if request_row.submitted_at else None,
            "finished_at": request_row.finished_at.isoformat() if request_row.finished_at else None,
            "url": f"/api/v1/requests/{request_row.pk}/",
        }
    }


def _emit(event_type: str, subject_kind: str, subject_id: int, payload: dict, data: dict) -> WebhookEvent | None:
    """
    ثبت رویداد و ارسال‌هایش در همان تراکنش تغییر داده. کلید اصلی خاموش یا لایسنس
    منقضی یعنی رویداد تازه‌ای ساخته نمی‌شود؛ مقصدی که این رویداد را نمی‌خواهد هم نه.
    """
    if not enabled() or license_expired():
        return None
    destinations = [d for d in WebhookDestination.objects.filter(is_active=True) if event_type in (d.events or [])]
    if not destinations:
        return None
    event = WebhookEvent.objects.create(type=event_type, subject_kind=subject_kind, subject_id=subject_id, payload=payload, data=data or {})
    from core.jobs.service import enqueue

    for destination in destinations:
        delivery = WebhookDelivery.objects.create(event=event, destination=destination, next_attempt_at=timezone.now())
        enqueue(DELIVER_TASK, delivery_id=delivery.pk)
    return event


def emit_request_created(request_row) -> None:
    _emit("request.created", "request", request_row.pk, _request_payload(request_row, "request.created"), dict(request_row.data or {}))
    if request_row.status in ("completed", "rejected", "cancelled"):
        _emit("request.finished", "request", request_row.pk, _request_payload(request_row, "request.finished"), dict(request_row.data or {}))


def request_snapshot(request_row) -> tuple[str, tuple[str, ...]]:
    """(وضعیت، مرحله‌های باز) برای تشخیص تغییر مرحله/پایان پس از یک عمل."""
    from core.workflow.models import Task

    steps = tuple(request_row.tasks.filter(status=Task.Status.OPEN).order_by("element").values_list("element", flat=True))
    return request_row.status, steps


def emit_request_change(request_row, before: tuple[str, tuple[str, ...]]) -> None:
    """پس از عملی که ممکن است مرحله یا وضعیت را عوض کرده باشد: پایان یا تغییر مرحله، نه هر دو."""
    after = request_snapshot(request_row)
    if after == before:
        return
    if request_row.status in ("completed", "rejected", "cancelled") and before[0] not in ("completed", "rejected", "cancelled"):
        _emit("request.finished", "request", request_row.pk, _request_payload(request_row, "request.finished"), dict(request_row.data or {}))
    elif after[1] != before[1]:
        _emit("request.stage_changed", "request", request_row.pk, _request_payload(request_row, "request.stage_changed"), dict(request_row.data or {}))


def emit_form_submitted(submission) -> None:
    payload = {
        "submission": {
            "id": submission.pk,
            "number": submission.number,
            "form": {"code": submission.form.code, "title": submission.form.title},
            "submitted_at": submission.submitted_at.isoformat() if submission.submitted_at else None,
            "url": f"/api/v1/submissions/{submission.pk}/",
        }
    }
    _emit("form.submitted", "submission", submission.pk, payload, dict(submission.data or {}))


# ─── ارسال وب‌هوک ────────────────────────────────────────────────────────


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """پاسخ تغییرمسیر دنبال نمی‌شود؛ همان کد 3xx نتیجه‌ی ارسال است (مرز SSRF)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _send_http_full(url: str, body: bytes, headers: dict) -> tuple[int, bytes]:
    """یک ارسال HTTP با سقف زمان و بی دنبال‌کردن تغییرمسیر؛ (کد پاسخ، بدنه‌ی پاسخ تا ۶۴KB)."""
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))
    try:
        with opener.open(request, timeout=WEBHOOK_TIMEOUT_SECONDS) as response:
            return int(response.status), response.read(65536)
    except urllib.error.HTTPError as exc:
        return int(exc.code), exc.read(65536)


def _send_http(url: str, body: bytes, headers: dict) -> int:
    """ارسال وب‌هوک؛ بدنه‌ی پاسخ لازم نیست."""
    return _send_http_full(url, body, headers)[0]


def _body_bytes(delivery: WebhookDelivery) -> bytes:
    event = delivery.event
    body = {
        "id": str(event.event_id),
        "type": event.type,
        "created_at": event.created_at.isoformat(),
        **event.payload,
    }
    if delivery.destination.include_data:
        body["data"] = event.data
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


def _signature(secret: str, timestamp: str, body: bytes) -> str:
    digest = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _retry_delay(attempts: int) -> timedelta:
    index = min(attempts - 1, len(RETRY_DELAYS_MINUTES) - 1)
    minutes = RETRY_DELAYS_MINUTES[index] if attempts <= len(RETRY_DELAYS_MINUTES) else RETRY_DELAYS_MINUTES[-1] * 2 ** (attempts - len(RETRY_DELAYS_MINUTES))
    return timedelta(minutes=minutes)


def _fail(delivery: WebhookDelivery, error: str, status_code: int | None = None) -> None:
    delivery.status = WebhookDelivery.Status.FAILED
    delivery.last_error = error[:500]
    delivery.last_status_code = status_code
    delivery.next_attempt_at = None
    delivery.save(update_fields=["status", "last_error", "last_status_code", "next_attempt_at", "updated_at"])
    from core.accounts.models import users_with_perm
    from core.notifications.service import notify

    notify(
        users_with_perm("integrations.manage"),
        "integrations.webhook_failed",
        url="/admin/integrations",
        event=delivery.event.type,
        destination=delivery.destination.name,
        attempts=fa_digits(delivery.attempts),
    )


def deliver(delivery_id: int) -> str:
    """
    یک تلاش ارسال. خطای مقصد کار صف را نمی‌کشد: تلاش بعدی با فاصله‌ی افزایشی در صف
    می‌نشیند و پس از سقف تلاش، ارسال ناموفق و به مدیران اتصال اعلان می‌رود.
    مرگ اجراکننده وسط ارسال، کار را به صف برمی‌گرداند و تکرار همان شناسه‌ی رویداد را دارد.
    """
    with transaction.atomic():
        delivery = WebhookDelivery.objects.select_for_update().select_related("event", "destination").filter(pk=delivery_id).first()
        if delivery is None or delivery.status != WebhookDelivery.Status.QUEUED:
            return "ارسال قبلاً تمام شده است."
        delivery.attempts += 1
        delivery.save(update_fields=["attempts", "updated_at"])
    destination = delivery.destination
    if not enabled():
        _fail(delivery, "اتصال بیرونی خاموش است؛ پس از روشن‌کردن، ارسال دستی بزنید.")
        return "اتصال بیرونی خاموش است."
    if not destination.is_active:
        _fail(delivery, "مقصد غیرفعال است.")
        return "مقصد غیرفعال است."
    if license_expired():
        _fail(delivery, "اعتبار لایسنس تمام شده و وب‌هوک رویداد تازه نمی‌فرستد.")
        return "لایسنس منقضی است."
    try:
        # مرز SSRF هنگام ارسال هم سنجیده می‌شود (نشانی مقصد ممکن است از زمان ساخت عوض شده باشد)
        internal_now = classify_destination(destination.url)
    except IntegrationError as exc:
        _fail(delivery, str(exc.detail))
        return "نشانی مقصد مجاز نیست."
    if internal_now and not destination.is_internal:
        _fail(delivery, "نشانی مقصد اکنون داخل شبکه‌ی سازمان است و تأیید آگاهانه ندارد؛ مقصد را بررسی و دوباره تأیید کنید.")
        return "مقصد داخلی تأییدنشده است."
    secret = decrypt(destination.secret_encrypted)
    if not secret:
        _fail(delivery, "راز امضای مقصد خوانا نیست؛ راز را بچرخانید.")
        return "راز مقصد خوانا نیست."
    body = _body_bytes(delivery)
    timestamp = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "NIKYAR-Webhook/1",
        "X-Nikyar-Event": delivery.event.type,
        "X-Nikyar-Event-Id": str(delivery.event.event_id),
        "X-Nikyar-Timestamp": timestamp,
        "X-Nikyar-Signature": _signature(secret, timestamp, body),
    }
    status_code: int | None = None
    error = ""
    try:
        status_code = _send_http(destination.url, body, headers)
        if not 200 <= status_code < 300:
            error = f"مقصد پاسخ {fa_digits(status_code)} داد."
    except Exception as exc:  # noqa: BLE001 — هر خطای شبکه یعنی تلاش دوباره، نه مرگ کار صف
        error = f"ارسال به مقصد ناموفق بود: {type(exc).__name__}"
        log.warning("Webhook delivery %s failed: %s", delivery.pk, exc)
    if not error:
        delivery.status = WebhookDelivery.Status.DELIVERED
        delivery.last_status_code = status_code
        delivery.last_error = ""
        delivery.delivered_at = timezone.now()
        delivery.next_attempt_at = None
        delivery.save(update_fields=["status", "last_status_code", "last_error", "delivered_at", "next_attempt_at", "updated_at"])
        return "رسید."
    max_attempts = int(read_config()["webhook_max_attempts"])
    if delivery.attempts >= max_attempts:
        _fail(delivery, error, status_code)
        return "ناموفق ماند."
    next_at = timezone.now() + _retry_delay(delivery.attempts)
    delivery.last_status_code = status_code
    delivery.last_error = error[:500]
    delivery.next_attempt_at = next_at
    delivery.save(update_fields=["last_status_code", "last_error", "next_attempt_at", "updated_at"])
    from core.jobs.service import enqueue

    enqueue(DELIVER_TASK, delivery_id=delivery.pk, run_after=next_at)
    return "تلاش بعدی در صف نشست."


def resend(request, delivery: WebhookDelivery) -> WebhookDelivery:
    """ارسال دوباره‌ی دستی: شمار تلاش از نو و کار تازه در صف."""
    with transaction.atomic():
        delivery = WebhookDelivery.objects.select_for_update().get(pk=delivery.pk)
        if delivery.status == WebhookDelivery.Status.QUEUED:
            raise IntegrationError("این ارسال هنوز در صف است.", "already_queued")
        delivery.status = WebhookDelivery.Status.QUEUED
        delivery.attempts = 0
        delivery.last_error = ""
        delivery.next_attempt_at = timezone.now()
        delivery.save(update_fields=["status", "attempts", "last_error", "next_attempt_at", "updated_at"])
        from core.jobs.service import enqueue

        enqueue(DELIVER_TASK, delivery_id=delivery.pk)
    record(request, AuditLog.Action.UPDATE, delivery, {"resend": {"label": "ارسال دوباره", "old": "", "new": "در صف نشست"}})
    return delivery


# ─── اقدام «فراخوانی بیرونی» در طراح فرایند (6.10 گام دوم) ────────────────
#
# تنظیم اقدام در تعریف فرایند:
#   {"type": "external_call", "destination": <شناسه‌ی مقصد تعریف‌شده‌ی سازمان>,
#    "map": {"<کلید بدنه>": "<فیلد فرم اصلی>"},                 (اختیاری)
#    "response_field": "<فیلد ساده‌ی فرم>", "response_path": "data.code"}  (اختیاری)
# نشانی آزاد در هر فرایند نیست؛ مقصد همان مقصد وب‌هوک سازمان است با همان مرز SSRF،
# تأیید مقصد داخلی، راز امضا و سابقه. اجرا اطلاع‌رسانی پس‌زمینه است نه دروازه‌ی تصمیم:
# سابقه و کار ارسال در همان تراکنش جلو رفتن درخواست ساخته می‌شوند (outbox) و درخواست
# منتظر پاسخ نمی‌ماند؛ مرحله‌ی انتظار جواب بیرونی بیرون از 6.10 است.

_BODY_KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_RESPONSE_PATH = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*$")
_CALL_KEYS = {"type", "destination", "map", "response_field", "response_path"}


def _form_fields(definition: dict) -> dict[str, dict]:
    from core.forms import engine as form_engine

    return {f["id"]: f for f in form_engine.value_fields(definition)}


def check_external_call(config: dict, definition: dict) -> str | None:
    """بررسی ساختاری اقدام؛ هنگام اجرای نسخه‌ی منتشرشده هم تکرار می‌شود، پس وضعیت زنده نمی‌سنجد."""
    from core.workflow.actions import SETTABLE, UNMAPPABLE

    if "url" in config:
        return "نشانی آزاد در فرایند مجاز نیست؛ مقصد را از مقصدهای تعریف‌شده‌ی سازمان در «اتصال بیرونی» انتخاب کنید."
    unknown = sorted(set(config) - _CALL_KEYS)
    if unknown:
        return f"تنظیم ناشناخته در اقدام فراخوانی بیرونی: {'، '.join(unknown)}."
    destination = config.get("destination")
    if not isinstance(destination, int) or isinstance(destination, bool) or destination <= 0:
        return "مقصد فراخوانی بیرونی را از مقصدهای تعریف‌شده‌ی سازمان انتخاب کنید."
    fields = _form_fields(definition)
    mapping = config.get("map") or {}
    if not isinstance(mapping, dict):
        return "نگاشت فیلدها به بدنه‌ی فراخوانی نامعتبر است."
    for key, source in mapping.items():
        if not isinstance(key, str) or not _BODY_KEY.match(key):
            return f"کلید «{key}» در نگاشت بدنه نامعتبر است؛ کلید با حرف لاتین شروع می‌شود و فقط حرف، رقم و _ دارد."
        if source not in fields or fields[source]["type"] in UNMAPPABLE:
            return f"فیلد «{source}» در نگاشت بدنه، در فرم اصلی نیست یا فرستادنی نیست (پیوست، جدول و مانند آن فرستاده نمی‌شود)."
    response_field = config.get("response_field")
    if response_field and (response_field not in fields or fields[response_field]["type"] not in SETTABLE):
        return "فیلد پاسخ باید یکی از فیلدهای ساده‌ی فرم اصلی باشد."
    response_path = config.get("response_path")
    if response_path and (not isinstance(response_path, str) or len(response_path) > 200 or not _RESPONSE_PATH.match(response_path)):
        return "مسیر پاسخ نامعتبر است؛ مثل data.code با نقطه جدا کنید."
    if response_path and not response_field:
        return "مسیر پاسخ بدون فیلد پاسخ معنا ندارد؛ فیلد ساده‌ای را که پاسخ پر می‌کند انتخاب کنید."
    return None


def check_external_call_publish(config: dict, definition: dict) -> str | None:
    """فقط هنگام انتشار: مقصد باید باشد و فعال باشد؛ خاموش‌شدن بعدی‌اش درخواست در جریان را نمی‌شکند."""
    destination = WebhookDestination.objects.filter(pk=config.get("destination")).first()
    if destination is None:
        return "مقصد فراخوانی بیرونی پیدا نشد؛ مقصد را در «اتصال بیرونی» بسازید یا مقصد دیگری انتخاب کنید."
    if not destination.is_active:
        return f"مقصد «{destination.name}» غیرفعال است؛ آن را در «اتصال بیرونی» فعال کنید یا مقصد دیگری انتخاب کنید."
    return None


def run_external_call(context, config: dict) -> None:
    """
    رسیدن درخواست به اقدام: فقط سابقه و کار ارسال در همان تراکنش ساخته می‌شود و درخواست
    جلو می‌رود. مقصد خاموش/حذف‌شده و کلید اصلی خاموش هم همین‌جا خطا نمی‌دهند؛ ارسال در
    صف ناموفق می‌شود، به مدیران اتصال اعلان می‌رود و پس از رفع وضعیت دستی دوباره فرستاده می‌شود.
    """
    request = context.request
    destination = WebhookDestination.objects.filter(pk=config.get("destination")).first()
    mapping = config.get("map") or {}
    payload = {key: request.data[source] for key, source in mapping.items() if source in request.data}
    call = ExternalCall.objects.create(
        request=request,
        destination=destination,
        destination_name=destination.name if destination else "مقصد حذف‌شده",
        element=getattr(context, "element", "") or "",
        title=getattr(context, "title", "") or "",
        config={k: config[k] for k in ("destination", "map", "response_field", "response_path") if k in config},
        payload=payload,
        next_attempt_at=timezone.now(),
    )
    from core.jobs.service import enqueue

    enqueue(CALL_TASK, call_id=call.pk)


def _fail_call(call: ExternalCall, error: str, status_code: int | None = None) -> None:
    call.status = ExternalCall.Status.FAILED
    call.last_error = error[:500]
    call.last_status_code = status_code
    call.next_attempt_at = None
    call.save(update_fields=["status", "last_error", "last_status_code", "next_attempt_at", "updated_at"])
    from core.accounts.models import users_with_perm
    from core.notifications.service import notify

    notify(
        users_with_perm("integrations.manage"),
        "integrations.external_call_failed",
        url="/admin/integrations",
        title=call.title or "فراخوانی بیرونی",
        destination=call.destination_name,
        attempts=fa_digits(call.attempts),
    )


def _call_body_bytes(call: ExternalCall) -> bytes:
    body = {
        "id": str(call.call_id),
        "type": "external_call",
        "created_at": call.created_at.isoformat(),
        **_request_payload(call.request, "external_call"),
        "data": call.payload,
    }
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()


def _response_value(call: ExternalCall, raw: bytes):
    """
    مقدار پاسخ برای فیلد فرم: JSON پاسخ، مسیر انتخابی و سنجش نوع همان فیلد.
    پاسخ ناخوانا/بی‌مسیر/ناهم‌نوع خطای ارسال است (تلاش دوباره و سرانجام اعلان مدیر)،
    نه پر شدن فیلد با مقدار حدسی.
    """
    from core.forms import engine as form_engine
    from core.forms.fieldtypes import Ctx
    from core.kernel.api import BusinessError

    field = call.config.get("response_field")
    try:
        parsed = json.loads(raw.decode("utf-8")) if raw else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("پاسخ مقصد JSON خوانا نیست.") from None
    value = parsed
    path = call.config.get("response_path")
    if path:
        for part in path.split("."):
            if isinstance(value, dict) and part in value:
                value = value[part]
            elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
                value = value[int(part)]
            else:
                raise ValueError(f"مسیر «{path}» در پاسخ مقصد نیست.")
    if value is None or isinstance(value, (dict, list)):
        raise ValueError("مقدار پاسخ مقصد برای فیلد ساده مناسب نیست.")
    definition = call.request.version.form_version.definition
    try:
        cleaned = form_engine.validate_data(definition, {field: value}, Ctx(partial=True))
    except BusinessError as exc:
        raise ValueError(f"مقدار پاسخ با فیلد فرم نمی‌خواند: {next(iter(exc.fields.values()), str(exc.detail))}") from None
    if field not in cleaned:
        raise ValueError("مقدار پاسخ مقصد برای فیلد ساده مناسب نیست.")
    return cleaned[field]


def execute_call(call_id: int) -> str:
    """
    یک تلاش فراخوانی، بیرون از تراکنش درخواست. همان مرزهای ارسال وب‌هوک: کلید اصلی،
    لایسنس، فعال بودن مقصد، سنجش دوباره‌ی SSRF و امضا با راز همان مقصد؛ تلاش دوباره
    با همان فاصله‌ها و سقف تنظیمات، و ناموفقی نهایی با اعلان به مدیران اتصال.
    """
    with transaction.atomic():
        # of=("self",): مقصد nullable است و PostgreSQL قفل روی سمت nullable پیوند بیرونی نمی‌پذیرد
        call = (
            ExternalCall.objects.select_for_update(of=("self",))
            .select_related("destination", "request__process", "request__version__form_version")
            .filter(pk=call_id)
            .first()
        )
        if call is None or call.status != ExternalCall.Status.QUEUED:
            return "فراخوانی قبلاً تمام شده است."
        call.attempts += 1
        call.save(update_fields=["attempts", "updated_at"])
    destination = call.destination
    if not enabled():
        _fail_call(call, "اتصال بیرونی خاموش است؛ پس از روشن‌کردن، ارسال دستی بزنید.")
        return "اتصال بیرونی خاموش است."
    if destination is None:
        _fail_call(call, "مقصد فراخوانی حذف شده است؛ مقصد را دوباره بسازید و فرایند را با مقصد تازه منتشر کنید.")
        return "مقصد حذف شده است."
    if not destination.is_active:
        _fail_call(call, "مقصد غیرفعال است؛ پس از فعال‌کردن، ارسال دستی بزنید.")
        return "مقصد غیرفعال است."
    if license_expired():
        _fail_call(call, "اعتبار لایسنس تمام شده و فراخوانی بیرونی انجام نمی‌شود.")
        return "لایسنس منقضی است."
    try:
        internal_now = classify_destination(destination.url)
    except IntegrationError as exc:
        _fail_call(call, str(exc.detail))
        return "نشانی مقصد مجاز نیست."
    if internal_now and not destination.is_internal:
        _fail_call(call, "نشانی مقصد اکنون داخل شبکه‌ی سازمان است و تأیید آگاهانه ندارد؛ مقصد را بررسی و دوباره تأیید کنید.")
        return "مقصد داخلی تأییدنشده است."
    secret = decrypt(destination.secret_encrypted)
    if not secret:
        _fail_call(call, "راز امضای مقصد خوانا نیست؛ راز را بچرخانید.")
        return "راز مقصد خوانا نیست."
    body = _call_body_bytes(call)
    timestamp = str(int(time.time()))
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "NIKYAR-External-Call/1",
        "X-Nikyar-Event": "external_call",
        "X-Nikyar-Call-Id": str(call.call_id),
        "X-Nikyar-Timestamp": timestamp,
        "X-Nikyar-Signature": _signature(secret, timestamp, body),
    }
    status_code: int | None = None
    error = ""
    value = None
    try:
        status_code, raw = _send_http_full(destination.url, body, headers)
        if not 200 <= status_code < 300:
            error = f"مقصد پاسخ {fa_digits(status_code)} داد."
        elif call.config.get("response_field"):
            value = _response_value(call, raw)
    except ValueError as exc:
        error = str(exc)
    except Exception as exc:  # noqa: BLE001 — هر خطای شبکه یعنی تلاش دوباره، نه مرگ کار صف
        error = f"فراخوانی مقصد ناموفق بود: {type(exc).__name__}"
        log.warning("External call %s failed: %s", call.pk, exc)
    if not error:
        if call.config.get("response_field"):
            from core.workflow.models import Request

            with transaction.atomic():
                request = Request.objects.select_for_update().get(pk=call.request_id)
                request.data = {**(request.data or {}), call.config["response_field"]: value}
                request.save(update_fields=["data", "updated_at"])
            call.response_value = value
        call.status = ExternalCall.Status.DELIVERED
        call.last_status_code = status_code
        call.last_error = ""
        call.delivered_at = timezone.now()
        call.next_attempt_at = None
        call.save(update_fields=["status", "last_status_code", "last_error", "response_value", "delivered_at", "next_attempt_at", "updated_at"])
        return "رسید."
    max_attempts = int(read_config()["webhook_max_attempts"])
    if call.attempts >= max_attempts:
        _fail_call(call, error, status_code)
        return "ناموفق ماند."
    next_at = timezone.now() + _retry_delay(call.attempts)
    call.last_status_code = status_code
    call.last_error = error[:500]
    call.next_attempt_at = next_at
    call.save(update_fields=["last_status_code", "last_error", "next_attempt_at", "updated_at"])
    from core.jobs.service import enqueue

    enqueue(CALL_TASK, call_id=call.pk, run_after=next_at)
    return "تلاش بعدی در صف نشست."


def resend_call(request, call: ExternalCall) -> ExternalCall:
    """ارسال دوباره‌ی دستی فراخوانی ناموفق: شمار تلاش از نو و کار تازه در صف."""
    with transaction.atomic():
        call = ExternalCall.objects.select_for_update().get(pk=call.pk)
        if call.status == ExternalCall.Status.QUEUED:
            raise IntegrationError("این فراخوانی هنوز در صف است.", "already_queued")
        call.status = ExternalCall.Status.QUEUED
        call.attempts = 0
        call.last_error = ""
        call.next_attempt_at = timezone.now()
        call.save(update_fields=["status", "attempts", "last_error", "next_attempt_at", "updated_at"])
        from core.jobs.service import enqueue

        enqueue(CALL_TASK, call_id=call.pk)
    record(request, AuditLog.Action.UPDATE, call, {"resend": {"label": "ارسال دوباره", "old": "", "new": "در صف نشست"}})
    return call
