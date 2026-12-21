"""6.10 گام اول: کلید API، سطح بیرونی /api/v1/ و وب‌هوک — معیارهای پذیرش ۱ تا ۸ گزارش طراحی.

همه‌چیز پیش‌فرض خاموش است؛ کلید و راز وب‌هوک فقط یک بار نشان داده می‌شوند و متن کلید
در پایگاه و حسابرسی نیست؛ رویداد وب‌هوک و تغییر داده در یک تراکنش ثبت می‌شوند (outbox).
"""

import hashlib
import hmac
import json
from datetime import timedelta

import pytest
from django.db import transaction
from django.utils import timezone
from rest_framework.test import APIClient

from core.audit.models import AuditLog
from core.forms.models import Form, FormVersion, Submission
from core.jobs.models import Job
from core.jobs.service import recover_interrupted, run_next
from core.notifications.models import Notification
from core.workflow import service as workflow_service
from core.workflow.models import Request
from tests.test_workflow_routing import form, linear, org, publish  # noqa: F401

MGMT = "/api/integrations"
V1 = "/api/v1"


@pytest.fixture(autouse=True)
def fake_dns(monkeypatch):
    """حل نام قطعی در آزمون: example.com عمومی است و بقیه‌ی نام‌ها حل نمی‌شوند (به DNS محیط وابسته نیستیم)."""
    import ipaddress

    def resolve(hostname):
        if hostname.endswith("example.com"):
            return [ipaddress.ip_address("93.184.216.34")]
        return []

    monkeypatch.setattr("core.integrations.service._resolve", resolve)


@pytest.fixture
def people(org):  # noqa: F811
    return org


@pytest.fixture
def process(form, admin, people):  # noqa: F811
    p = publish(form, linear(("review", "بررسی مدیر", {"type": "user", "user": people["fin_mgr"].pk}, {})), admin)
    p.number_pattern = "خ-{seq:3}"
    p.save(update_fields=["number_pattern"])
    workflow_service.sync_numbering(p)
    return p


@pytest.fixture
def manager(make_user):
    return make_user("integrator", permissions=["integrations.manage"])


def enable(client, **over):
    body = {"enabled": True, "rate_per_minute": 60, "webhook_max_attempts": 5, **over}
    r = client.put(f"{MGMT}/config/", body, format="json")
    assert r.status_code == 200, r.content
    return r.json()


def make_key(client, user, scopes=("read", "start", "submit_form"), processes=(), all_processes=True, **over):
    body = {
        "name": over.pop("name", "نرم‌افزار حسابداری"),
        "user": user.pk,
        "scopes": list(scopes),
        "all_processes": all_processes,
        "processes": [p.pk if hasattr(p, "pk") else p for p in processes],
        **over,
    }
    r = client.post(f"{MGMT}/keys/", body, format="json")
    assert r.status_code == 201, r.content
    return r.json()


def ext(key):
    c = APIClient()
    c.credentials(HTTP_X_API_KEY=key)
    return c


def make_destination(client, url="https://hooks.example.com/nikyar", events=None, **over):
    body = {
        "name": over.pop("name", "حسابداری"),
        "url": url,
        "events": events or ["request.created", "request.stage_changed", "request.finished", "form.submitted"],
        **over,
    }
    r = client.post(f"{MGMT}/destinations/", body, format="json")
    assert r.status_code == 201, r.content
    return r.json()


@pytest.fixture
def sent(monkeypatch):
    """گیرنده‌ی وب‌هوک جعلی: هر ارسال (نشانی، بدنه، سرآیندها) ثبت و پاسخ قابل تنظیم است."""
    box = {"calls": [], "status": 200, "error": None}

    def fake_send(url, body, headers):
        box["calls"].append({"url": url, "body": body, "headers": headers})
        if box["error"] is not None:
            raise box["error"]
        return box["status"]

    monkeypatch.setattr("core.integrations.service._send_http", fake_send)
    return box


def drain():
    while run_next():
        pass


# ─── معیار ۱: پیش‌فرض خاموش؛ روشن‌کردن و ساخت کلید فقط با مجوز تازه ───


def test_master_switch_off_closes_v1_and_webhook(api, manager, client_for, process, people, make_user):
    # پیش‌فرض خاموش: ساخت کلید و مقصد هم تا روشن‌کردن بسته است
    r = client_for(manager).post(f"{MGMT}/keys/", {"name": "x", "user": people["clerk"].pk, "scopes": ["read"]}, format="json")
    assert r.status_code == 403 and r.json()["code"] == "integrations_disabled"
    r = client_for(manager).post(f"{MGMT}/destinations/", {"name": "x", "url": "https://hooks.example.com/x", "events": ["request.created"]}, format="json")
    assert r.status_code == 403 and r.json()["code"] == "integrations_disabled"
    assert APIClient().get(f"{V1}/ping/").status_code == 403
    # ثبت درخواست انسانی هم رویداد وب‌هوک نمی‌سازد
    workflow_service.start(process, people["clerk"], {"subject": "خرید"})
    from core.integrations.models import WebhookDelivery, WebhookEvent

    assert not WebhookEvent.objects.exists() and not WebhookDelivery.objects.exists()
    # مجوز تنظیمات به‌تنهایی کافی نیست؛ کارمند عادی هم نه
    settings_admin = make_user("settings-admin", permissions=["settings.manage"])
    assert client_for(settings_admin).put(f"{MGMT}/config/", {"enabled": True}, format="json").status_code == 403
    assert client_for(settings_admin).post(f"{MGMT}/keys/", {}, format="json").status_code == 403
    assert client_for(people["clerk"]).get(f"{MGMT}/keys/").status_code == 403
    # روشن‌کردن و ساخت فقط با مجوز تازه
    enable(client_for(manager))
    key = make_key(client_for(manager), people["clerk"])["key"]
    dest = make_destination(client_for(manager))
    assert ext(key).get(f"{V1}/ping/").status_code == 200
    assert dest["secret"]  # راز فقط هنگام ساخت آمده است


def test_turning_master_off_again_closes_everything(manager, client_for, process, people, sent):
    enable(client_for(manager))
    key = make_key(client_for(manager), people["clerk"])["key"]
    make_destination(client_for(manager))
    workflow_service.start(process, people["clerk"], {"subject": "خرید"})
    from core.integrations.models import WebhookDelivery

    delivery = WebhookDelivery.objects.get()
    assert delivery.status == "queued"
    client_for(manager).put(f"{MGMT}/config/", {"enabled": False, "rate_per_minute": 60, "webhook_max_attempts": 5}, format="json")
    assert ext(key).get(f"{V1}/ping/").status_code == 403
    drain()
    delivery.refresh_from_db()
    assert sent["calls"] == [] and delivery.status == "failed" and "خاموش" in delivery.last_error
    # روشن‌کردن دوباره + ارسال دستی همان رویداد را می‌فرستد
    enable(client_for(manager))
    r = client_for(manager).post(f"{MGMT}/deliveries/{delivery.pk}/resend/", {}, format="json")
    assert r.status_code == 200, r.content
    drain()
    delivery.refresh_from_db()
    assert delivery.status == "delivered" and len(sent["calls"]) == 1


# ─── معیار ۲: هش فقط، ابطال فوری، دامنه و فرایند مجاز ───


def test_key_shown_once_hash_only_and_revoke_is_immediate(manager, client_for, people):
    enable(client_for(manager))
    created = make_key(client_for(manager), people["clerk"])
    key = created["key"]
    assert key.startswith("nky_") and len(key) >= 40
    from core.integrations.models import ApiKey

    row = ApiKey.objects.get(pk=created["id"])
    assert row.key_hash == hashlib.sha256(key.encode()).hexdigest()
    assert key not in str(list(ApiKey.objects.values()))
    # فهرست کلیدها متن کامل را برنمی‌گرداند
    listed = client_for(manager).get(f"{MGMT}/keys/").json()
    assert key not in json.dumps(listed) and listed[0]["prefix"] == key[:12]
    # حسابرسی ساخت هست ولی متن کلید در آن نیست
    assert AuditLog.objects.filter(model="integrations.apikey").exists()
    assert key not in json.dumps(list(AuditLog.objects.values("changes", "object_repr")), ensure_ascii=False)
    assert ext(key).get(f"{V1}/ping/").status_code == 200
    r = client_for(manager).post(f"{MGMT}/keys/{created['id']}/revoke/", {}, format="json")
    assert r.status_code == 200, r.content
    r = ext(key).get(f"{V1}/ping/")
    assert r.status_code == 401 and r.json()["code"] == "invalid_api_key"


def test_scopes_process_limit_expiry_and_header_only(manager, client_for, process, people, form, admin):  # noqa: F811
    enable(client_for(manager))
    other = publish(form, linear(("review", "بررسی", {"type": "user", "user": people["fin_mgr"].pk}, {})), admin)
    read_only = make_key(client_for(manager), people["clerk"], scopes=("read",))["key"]
    r = ext(read_only).post(f"{V1}/processes/{process.code}/requests/", {"data": {"subject": "x"}}, format="json")
    assert r.status_code == 403 and r.json()["code"] == "scope_denied"
    limited = make_key(client_for(manager), people["clerk"], scopes=("start",), processes=[process], all_processes=False)["key"]
    r = ext(limited).post(f"{V1}/processes/{other.code}/requests/", {"data": {"subject": "x"}}, format="json")
    assert r.status_code == 403 and r.json()["code"] == "process_not_allowed"
    assert ext(limited).post(f"{V1}/processes/{process.code}/requests/", {"data": {"subject": "x"}}, format="json").status_code == 201
    expired = make_key(client_for(manager), people["clerk"], expires_at=(timezone.now() - timedelta(minutes=1)).isoformat())["key"]
    assert ext(expired).get(f"{V1}/ping/").status_code == 401
    # کلید در نشانی پذیرفته نمی‌شود، حتی اگر معتبر باشد
    r = APIClient().get(f"{V1}/ping/?api_key={limited}")
    assert r.status_code == 401 and r.json()["code"] == "api_key_in_query"
    # کلید نامعتبر ۴۰۱ و در حسابرسی ثبت می‌شود، بی متن کلید
    bad = "nky_" + "x" * 40
    assert ext(bad).get(f"{V1}/ping/").status_code == 401
    assert bad not in json.dumps(list(AuditLog.objects.values("changes", "object_repr")), ensure_ascii=False)


def test_key_rotation_keeps_old_until_revoked(manager, client_for, people):
    enable(client_for(manager))
    created = make_key(client_for(manager), people["clerk"])
    r = client_for(manager).post(f"{MGMT}/keys/{created['id']}/rotate/", {}, format="json")
    assert r.status_code == 201, r.content
    new_key = r.json()["key"]
    assert new_key != created["key"]
    assert ext(created["key"]).get(f"{V1}/ping/").status_code == 200  # قدیمی تا ابطال کار می‌کند
    assert ext(new_key).get(f"{V1}/ping/").status_code == 200
    client_for(manager).post(f"{MGMT}/keys/{created['id']}/revoke/", {}, format="json")
    assert ext(created["key"]).get(f"{V1}/ping/").status_code == 401
    assert ext(new_key).get(f"{V1}/ping/").status_code == 200


# ─── معیار ۳: شروع درخواست و ثبت فرم با همان قواعد مسیر انسانی ───


def test_start_request_validation_and_system_user(manager, client_for, process, people):
    enable(client_for(manager))
    key = make_key(client_for(manager), people["clerk"], scopes=("read", "start"))["key"]
    c = ext(key)
    listed = c.get(f"{V1}/processes/")
    assert listed.status_code == 200 and [p["code"] for p in listed.json()] == [process.code]
    detail = c.get(f"{V1}/processes/{process.code}/").json()
    assert detail["form"]["code"] == process.form.code
    assert any(f["id"] == "subject" for s in detail["definition"]["sections"] for f in s["fields"])
    bad = c.post(f"{V1}/processes/{process.code}/requests/", {"data": {"amount": "نه عدد"}}, format="json")
    assert bad.status_code == 400 and bad.json()["code"] == "validation_error" and "subject" in bad.json()["fields"]
    ok = c.post(f"{V1}/processes/{process.code}/requests/", {"data": {"subject": "لپ‌تاپ", "amount": 1000}}, format="json")
    assert ok.status_code == 201, ok.content
    body = ok.json()
    assert body["number"] and body["status"] == "running" and body["current_steps"] == ["بررسی مدیر"]
    request = Request.objects.get(pk=body["id"])
    assert request.requester == people["clerk"] and request.created_by == people["clerk"]  # کاربر سامانه‌ای کلید
    read = c.get(f"{V1}/requests/{body['id']}/")
    assert read.status_code == 200 and read.json()["data"]["subject"] == "لپ‌تاپ"


def test_start_respects_process_permission_of_system_user(manager, client_for, process, people):
    enable(client_for(manager))
    process.start_by_everyone = False
    process.save(update_fields=["start_by_everyone"])
    key = make_key(client_for(manager), people["clerk"], scopes=("start",))["key"]  # کلید اجازه دارد ولی کاربر سامانه‌ای نه
    r = ext(key).post(f"{V1}/processes/{process.code}/requests/", {"data": {"subject": "x"}}, format="json")
    assert r.status_code == 403 and r.json()["code"] == "process_not_allowed"
    assert ext(key).get(f"{V1}/processes/").json() == []


def test_read_only_allowed_requests(manager, client_for, process, people, form, admin):  # noqa: F811
    enable(client_for(manager))
    other = publish(form, linear(("review", "بررسی", {"type": "user", "user": people["fin_mgr"].pk}, {})), admin)
    mine = workflow_service.start(process, people["clerk"], {"subject": "مال من"})
    theirs = workflow_service.start(other, people["janitor"], {"subject": "مال دیگری"})
    key = make_key(client_for(manager), people["clerk"], scopes=("read",), processes=[process], all_processes=False)["key"]
    c = ext(key)
    assert c.get(f"{V1}/requests/{mine.pk}/").status_code == 200  # فرایند مجاز سازمان
    assert c.get(f"{V1}/requests/{theirs.pk}/").status_code == 404  # بیرون از اجازه دیده نمی‌شود
    ids = [row["id"] for row in c.get(f"{V1}/requests/").json()["results"]]
    assert mine.pk in ids and theirs.pk not in ids


def test_standalone_form_submission(manager, client_for, people, db):
    enable(client_for(manager))
    standalone = Form.objects.create(code="survey", title="نظرسنجی", fill_by_everyone=True)
    FormVersion.objects.create(
        form=standalone,
        number=1,
        status=FormVersion.Status.PUBLISHED,
        definition={"sections": [{"id": "s", "fields": [{"id": "answer", "type": "text", "label": "پاسخ", "required": True}]}]},
    )
    no_scope = make_key(client_for(manager), people["clerk"], scopes=("read",))["key"]
    assert ext(no_scope).post(f"{V1}/forms/survey/submissions/", {"data": {"answer": "بله"}}, format="json").status_code == 403
    key = make_key(client_for(manager), people["clerk"], scopes=("read", "submit_form"))["key"]
    c = ext(key)
    assert [f["code"] for f in c.get(f"{V1}/forms/").json()] == ["survey"]
    bad = c.post(f"{V1}/forms/survey/submissions/", {"data": {}}, format="json")
    assert bad.status_code == 400 and bad.json()["code"] == "validation_error"
    ok = c.post(f"{V1}/forms/survey/submissions/", {"data": {"answer": "بله"}}, format="json")
    assert ok.status_code == 201, ok.content
    sub = Submission.objects.get(pk=ok.json()["id"])
    assert sub.created_by == people["clerk"] and sub.status == Submission.Status.SUBMITTED
    assert c.get(f"{V1}/submissions/{sub.pk}/").json()["data"]["answer"] == "بله"


def test_no_management_surface_on_v1(manager, client_for, people):
    enable(client_for(manager))
    key = make_key(client_for(manager), people["clerk"])["key"]
    c = ext(key)
    for path in ("users/", "settings/", "license/", "backups/", "files/", "audit/"):
        assert c.get(f"{V1}/{path}").status_code == 404, path


# ─── معیار ۴: سقف نرخ هر کلید ───


def test_rate_limit_per_key_with_retry_after(manager, client_for, people):
    enable(client_for(manager), rate_per_minute=3)
    key = make_key(client_for(manager), people["clerk"])["key"]
    other = make_key(client_for(manager), people["janitor"])["key"]
    c = ext(key)
    for _ in range(3):
        assert c.get(f"{V1}/ping/").status_code == 200
    r = c.get(f"{V1}/ping/")
    assert r.status_code == 429 and r.json()["code"] == "rate_limited" and int(r["Retry-After"]) >= 1
    assert ext(other).get(f"{V1}/ping/").status_code == 200  # سقف هر کلید جداست
    # ورود انسانی قفل نمی‌شود
    assert client_for(people["clerk"]).get("/api/auth/session/").status_code == 200


# ─── معیار ۵: وب‌هوک امضاشده، بی داده پیش‌فرض، تلاش دوباره و اعلان ───


def test_webhook_signed_without_form_data_by_default(manager, client_for, process, people, sent):
    enable(client_for(manager))
    dest = make_destination(client_for(manager))
    assert dest["secret"].startswith("whsec_")
    listed = client_for(manager).get(f"{MGMT}/destinations/").json()
    assert dest["secret"] not in json.dumps(listed)  # راز فقط یک بار
    request = workflow_service.start(process, people["clerk"], {"subject": "محرمانه", "amount": 987654})
    from core.integrations.models import WebhookDelivery

    delivery = WebhookDelivery.objects.get()
    assert delivery.status == "queued" and Job.objects.filter(name="integrations.webhook_deliver").exists()  # outbox در همان تراکنش
    drain()
    delivery.refresh_from_db()
    assert delivery.status == "delivered" and delivery.attempts == 1 and delivery.last_status_code == 200
    call = sent["calls"][0]
    body = json.loads(call["body"])
    assert body["type"] == "request.created" and body["request"]["id"] == request.pk and body["request"]["number"] == request.number
    assert "data" not in body and "محرمانه" not in call["body"].decode() and "987654" not in call["body"].decode()
    assert call["headers"]["X-Nikyar-Event-Id"] == body["id"] == str(delivery.event.event_id)
    timestamp = call["headers"]["X-Nikyar-Timestamp"]
    expected = "sha256=" + hmac.new(dest["secret"].encode(), f"{timestamp}.".encode() + call["body"], hashlib.sha256).hexdigest()
    assert call["headers"]["X-Nikyar-Signature"] == expected


def test_webhook_include_data_only_when_destination_opts_in(manager, client_for, process, people, sent):
    enable(client_for(manager))
    make_destination(client_for(manager), name="بی داده")
    make_destination(client_for(manager), name="با داده", url="https://hooks.example.com/with-data", include_data=True)
    workflow_service.start(process, people["clerk"], {"subject": "موضوع"})
    drain()
    bodies = {call["url"]: json.loads(call["body"]) for call in sent["calls"]}
    assert "data" not in bodies["https://hooks.example.com/nikyar"]
    assert bodies["https://hooks.example.com/with-data"]["data"]["subject"] == "موضوع"


def test_webhook_stage_and_finished_events(manager, client_for, form, admin, people, sent):  # noqa: F811
    enable(client_for(manager))
    make_destination(client_for(manager))
    p = publish(
        form,
        linear(
            ("first", "مرحله‌ی اول", {"type": "user", "user": people["fin_mgr"].pk}, {}),
            ("second", "مرحله‌ی دوم", {"type": "user", "user": people["ceo"].pk}, {}),
        ),
        admin,
    )
    request = workflow_service.start(p, people["clerk"], {"subject": "x"})
    task = request.tasks.get(element="first", status="open")
    workflow_service.complete(task, people["fin_mgr"], "approve")
    task = request.tasks.get(element="second", status="open")
    workflow_service.complete(task, people["ceo"], "approve")
    drain()
    types = [json.loads(call["body"])["type"] for call in sent["calls"]]
    assert types == ["request.created", "request.stage_changed", "request.finished"]
    finished = json.loads(sent["calls"][-1]["body"])
    assert finished["request"]["status"] == "completed"


def test_webhook_retry_backoff_then_failed_and_admin_notified(manager, client_for, process, people, sent):
    enable(client_for(manager), webhook_max_attempts=3)
    make_destination(client_for(manager))
    sent["status"] = 500
    request = workflow_service.start(process, people["clerk"], {"subject": "x"})  # مقصد خاموش درخواست کارمند را گیر نمی‌اندازد
    assert request.status == Request.Status.RUNNING
    from core.integrations.models import WebhookDelivery

    delivery = WebhookDelivery.objects.get()
    before = timezone.now()
    run_next()
    delivery.refresh_from_db()
    assert delivery.status == "queued" and delivery.attempts == 1 and delivery.last_status_code == 500
    assert before + timedelta(seconds=50) <= delivery.next_attempt_at <= before + timedelta(seconds=70)  # فاصله‌ی نخست ۱ دقیقه
    job = Job.objects.filter(name="integrations.webhook_deliver", status=Job.Status.QUEUED).get()
    assert abs((job.run_after - delivery.next_attempt_at).total_seconds()) < 2
    # تلاش‌های بعدی با فاصله‌ی بیشتر، بعد ناموفق + اعلان مدیر اتصال
    for expected_attempts in (2, 3):
        Job.objects.filter(name="integrations.webhook_deliver").update(run_after=timezone.now() - timedelta(seconds=1))
        run_next()
        delivery.refresh_from_db()
        assert delivery.attempts == expected_attempts
    assert delivery.status == "failed"
    from core.notifications.models import NotificationOutbox
    from core.notifications.service import sweep_outbox

    assert NotificationOutbox.objects.filter(user=manager, kind="integrations.webhook_failed").exists()
    sweep_outbox()
    assert Notification.objects.filter(user=manager, kind="integrations.webhook_failed").exists()
    # ارسال دوباره‌ی دستی پس از درست‌شدن مقصد
    sent["status"] = 200
    assert client_for(manager).post(f"{MGMT}/deliveries/{delivery.pk}/resend/", {}, format="json").status_code == 200
    drain()
    delivery.refresh_from_db()
    assert delivery.status == "delivered"


def test_webhook_event_filter_and_form_submitted(manager, client_for, process, people, sent, db):
    enable(client_for(manager))
    make_destination(client_for(manager), events=["form.submitted"])
    workflow_service.start(process, people["clerk"], {"subject": "x"})
    from core.forms import service as form_service
    from core.integrations.models import WebhookEvent

    assert not WebhookEvent.objects.exists()  # رویداد انتخاب‌نشده ساخته نمی‌شود
    standalone = Form.objects.create(code="survey2", title="نظرسنجی", fill_by_everyone=True)
    FormVersion.objects.create(
        form=standalone,
        number=1,
        status=FormVersion.Status.PUBLISHED,
        definition={"sections": [{"id": "s", "fields": [{"id": "answer", "type": "text", "label": "پاسخ"}]}]},
    )
    form_service.save_submission(user=people["clerk"], form=standalone, data={"answer": "بله"}, submit=True)
    drain()
    assert [json.loads(call["body"])["type"] for call in sent["calls"]] == ["form.submitted"]


def test_outbox_rolls_back_with_the_change(manager, client_for, process, people):
    enable(client_for(manager))
    make_destination(client_for(manager))
    with pytest.raises(RuntimeError), transaction.atomic():
        workflow_service.start(process, people["clerk"], {"subject": "برگشتی"})
        raise RuntimeError("rollback")
    from core.integrations.models import WebhookDelivery, WebhookEvent

    assert not Request.objects.exists()
    assert not WebhookEvent.objects.exists() and not WebhookDelivery.objects.exists()
    assert not Job.objects.filter(name="integrations.webhook_deliver").exists()


def test_webhook_secret_rotation(manager, client_for, process, people, sent):
    enable(client_for(manager))
    dest = make_destination(client_for(manager))
    r = client_for(manager).post(f"{MGMT}/destinations/{dest['id']}/rotate-secret/", {}, format="json")
    assert r.status_code == 200, r.content
    new_secret = r.json()["secret"]
    assert new_secret != dest["secret"]
    workflow_service.start(process, people["clerk"], {"subject": "x"})
    drain()
    call = sent["calls"][0]
    timestamp = call["headers"]["X-Nikyar-Timestamp"]
    expected = "sha256=" + hmac.new(new_secret.encode(), f"{timestamp}.".encode() + call["body"], hashlib.sha256).hexdigest()
    assert call["headers"]["X-Nikyar-Signature"] == expected


# ─── معیار ۶: SSRF ───


def test_destination_ssrf_rules(manager, client_for):
    enable(client_for(manager))
    c = client_for(manager)

    def create(url, **over):
        return c.post(f"{MGMT}/destinations/", {"name": "مقصد", "url": url, "events": ["request.created"], **over}, format="json")

    for url in (
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/",
        "http://127.0.0.1:8000/api/",
        "http://localhost:8000/hook",
        "ftp://hooks.example.com/x",
        "https://user:pass@hooks.example.com/x",
    ):
        r = create(url)
        assert r.status_code == 400 and r.json()["code"] == "destination_not_allowed", url
    # مقصد داخلی فقط با تأیید آگاهانه
    r = create("http://192.168.1.10:9000/hook")
    assert r.status_code == 400 and r.json()["code"] == "internal_destination_confirmation_required"
    r = create("http://192.168.1.10:9000/hook", confirm_internal=True)
    assert r.status_code == 201 and r.json()["is_internal"] is True
    r = create("https://8.8.8.8/hook")
    assert r.status_code == 201 and r.json()["is_internal"] is False


def test_redirect_is_not_followed(db):
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    hits = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            hits.append(self.path)
            if self.path == "/start":
                self.send_response(302)
                self.send_header("Location", "/target")
                self.end_headers()
            else:
                self.send_response(200)
                self.end_headers()

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        from core.integrations.service import _send_http

        status = _send_http(f"http://127.0.0.1:{server.server_port}/start", b"{}", {"Content-Type": "application/json"})
    finally:
        server.shutdown()
    assert status == 302 and hits == ["/start"]


# ─── معیار ۷: مرگ اجراکننده رویداد را گم نمی‌کند؛ تکرار همان شناسه را دارد ───


def test_worker_death_recovers_and_duplicate_keeps_event_id(manager, client_for, process, people, sent):
    enable(client_for(manager))
    make_destination(client_for(manager))
    workflow_service.start(process, people["clerk"], {"subject": "x"})
    from core.integrations.models import WebhookDelivery

    delivery = WebhookDelivery.objects.get()
    # اجراکننده وسط ارسال مرده: کار در حال اجرا با lease کهنه مانده است
    Job.objects.filter(name="integrations.webhook_deliver").update(
        status=Job.Status.RUNNING, attempts=1, lease_owner="dead", lease_expires_at=timezone.now() - timedelta(seconds=1), started_at=timezone.now()
    )
    assert recover_interrupted() == 1
    # نخستین تلاش پس از بازیابی هم وسط راه می‌میرد (گیرنده پیام را گرفته ولی پاسخ برنگشته)
    sent["error"] = ConnectionError("died mid-send")
    run_next()
    sent["error"] = None
    Job.objects.filter(name="integrations.webhook_deliver").update(run_after=timezone.now() - timedelta(seconds=1))
    drain()
    delivery.refresh_from_db()
    assert delivery.status == "delivered"
    ids = {json.loads(call["body"])["id"] for call in sent["calls"]}
    assert len(sent["calls"]) == 2 and ids == {str(delivery.event.event_id)}


# ─── معیار ۸: انقضای لایسنس ───


def test_license_expired_read_open_write_closed(manager, client_for, process, people, monkeypatch):
    enable(client_for(manager))
    key = make_key(client_for(manager), people["clerk"])["key"]
    make_destination(client_for(manager))
    request = workflow_service.start(process, people["clerk"], {"subject": "پیش از انقضا"})
    from core.licensing import service as licensing

    monkeypatch.setattr(licensing, "status", lambda: type("S", (), {"expired": True, "modules": []})())
    c = ext(key)
    assert c.get(f"{V1}/requests/{request.pk}/").status_code == 200  # خواندن باز
    r = c.post(f"{V1}/processes/{process.code}/requests/", {"data": {"subject": "x"}}, format="json")
    assert r.status_code == 403 and r.json()["code"] == "license_expired"  # نوشتن بسته
    # وب‌هوک رویداد تازه نمی‌فرستد
    from core.integrations.models import WebhookEvent

    before = WebhookEvent.objects.count()
    task = request.tasks.get(status="open")
    workflow_service.complete(task, people["fin_mgr"], "approve")
    assert WebhookEvent.objects.count() == before
    # خاموش‌کردن اتصال در انقضا هم ممکن است (اقدام ایمنی)، ولی ساخت کلید تازه نه
    r = client_for(manager).put(f"{MGMT}/config/", {"enabled": False, "rate_per_minute": 60, "webhook_max_attempts": 5}, format="json")
    assert r.status_code == 200, r.content
    assert client_for(manager).post(f"{MGMT}/keys/", {"name": "x", "user": people["clerk"].pk, "scopes": ["read"]}, format="json").status_code == 403
