"""6.10 گام دوم: اقدام «فراخوانی بیرونی» در طراح فرایند.

فراخوانی اطلاع‌رسانی پس‌زمینه است نه دروازه‌ی تصمیم: درخواست جلو می‌رود، ارسال از صف
کار با تلاش دوباره انجام می‌شود، مقصد خاموش/خطادار تأیید مدیر را گیر نمی‌اندازد و
ناموفقی نهایی به مدیران اتصال اعلان می‌رود. مقصد فقط از مقصدهای تعریف‌شده‌ی سازمان
انتخاب می‌شود (نه نشانی آزاد) و مرز SSRF/امضا/سابقه‌ی گام اول دوباره استفاده می‌شود.
"""

import hashlib
import hmac
import json
from datetime import timedelta

import pytest
from django.db import transaction
from django.utils import timezone

from core.forms.models import Form, FormVersion
from core.jobs.models import Job
from core.jobs.service import recover_interrupted, run_next
from core.kernel.api import BusinessError
from core.notifications.models import Notification
from core.workflow import service as workflow_service
from core.workflow.models import Process, ProcessVersion, Request, Task
from tests.test_workflow_engine import document, flow, user_task
from tests.test_workflow_routing import service_task

MGMT = "/api/integrations"
FIELDS = [
    {"id": "subject", "type": "text", "label": "موضوع", "required": True},
    {"id": "amount", "type": "amount", "label": "مبلغ"},
    {"id": "external_code", "type": "text", "label": "کد نرم‌افزار بیرونی"},
    {"id": "secret_note", "type": "text", "label": "یادداشت داخلی"},
]


@pytest.fixture(autouse=True)
def fake_dns(monkeypatch):
    """حل نام قطعی مثل گام اول: example.com عمومی است و بقیه حل نمی‌شوند."""
    import ipaddress

    def resolve(hostname):
        if hostname.endswith("example.com"):
            return [ipaddress.ip_address("93.184.216.34")]
        return []

    monkeypatch.setattr("core.integrations.service._resolve", resolve)


@pytest.fixture
def form(db):
    form = Form.objects.create(code="call-form", title="فرم فراخوانی", fill_by_everyone=True)
    FormVersion.objects.create(form=form, number=1, status=FormVersion.Status.PUBLISHED, definition={"sections": [{"id": "s", "fields": FIELDS}]})
    return form


@pytest.fixture
def manager(make_user):
    return make_user("integrator2", permissions=["integrations.manage"])


@pytest.fixture
def sent(monkeypatch):
    """گیرنده‌ی جعلی: (نشانی، بدنه، سرآیندها) ثبت و پاسخ (کد، بدنه) قابل تنظیم است."""
    box = {"calls": [], "status": 200, "body": b'{"data": {"code": "EXT-42"}}', "error": None}

    def fake_send(url, body, headers):
        box["calls"].append({"url": url, "body": body, "headers": headers})
        if box["error"] is not None:
            raise box["error"]
        return box["status"], box["body"]

    monkeypatch.setattr("core.integrations.service._send_http_full", fake_send)
    return box


def external_calls(sent):
    return [c for c in sent["calls"] if "X-Nikyar-Call-Id" in c["headers"]]


def enable(client, **over):
    body = {"enabled": True, "rate_per_minute": 60, "webhook_max_attempts": 5, **over}
    r = client.put(f"{MGMT}/config/", body, format="json")
    assert r.status_code == 200, r.content


def make_destination(client, **over):
    body = {"name": "حسابداری", "url": "https://hooks.example.com/call", "events": ["request.created"], **over}
    r = client.post(f"{MGMT}/destinations/", body, format="json")
    assert r.status_code == 201, r.content
    return r.json()


def drain():
    while run_next():
        pass


def notified(user):
    """اعلان ناموفقی نهایی (outbox اعلان پس از commit مادی می‌شود؛ در آزمون جاروبش می‌کنیم)."""
    from core.notifications.service import sweep_outbox

    sweep_outbox()
    return Notification.objects.filter(user=user, kind="integrations.external_call_failed")


def backdate_jobs():
    Job.objects.filter(status=Job.Status.QUEUED).update(run_after=timezone.now() - timedelta(seconds=1))


def action_for(destination_id, **over):
    return {
        "type": "external_call",
        "destination": destination_id,
        "map": {"title": "subject", "total": "amount"},
        "response_field": "external_code",
        "response_path": "data.code",
        **over,
    }


def publish_process(form, admin, boss, action):
    """شروع ← تأیید مدیر ← فراخوانی بیرونی ← پایان."""
    text = document(
        '<bpmn:startEvent id="start"><bpmn:outgoing>f0</bpmn:outgoing></bpmn:startEvent>',
        user_task("review", "تأیید مدیر", {"type": "user", "user": boss.pk}, ["f0"], ["f1"]),
        service_task("call", "ثبت در حسابداری", action, ["f1"], ["f2"]),
        '<bpmn:endEvent id="end"><bpmn:incoming>f2</bpmn:incoming></bpmn:endEvent>',
        flow("f0", "start", "review"),
        flow("f1", "review", "call"),
        flow("f2", "call", "end"),
    )
    process = Process.objects.create(code=f"call{Process.objects.count()}", title="خرید", form=form, start_by_everyone=True)
    workflow_service.publish(ProcessVersion.objects.create(process=process, number=1, bpmn=text), admin)
    return process


@pytest.fixture
def setup(form, admin, manager, client_for, make_user):
    enable(client_for(manager))
    destination = make_destination(client_for(manager))
    boss = make_user("boss2")
    clerk = make_user("clerk2")
    process = publish_process(form, admin, boss, action_for(destination["id"]))
    return {"destination": destination, "boss": boss, "clerk": clerk, "process": process}


def start_and_approve(setup):
    request = workflow_service.start(setup["process"], setup["clerk"], {"subject": "میز اداری", "amount": 3_000_000, "secret_note": "داخلی"})
    task = request.tasks.get(element="review", status=Task.Status.OPEN)
    return workflow_service.complete(task, setup["boss"], "approve")


# ─── انتشار: مقصد ناموجود/خاموش و نگاشت خراب پیش از انتشار گرفته می‌شود ───


@pytest.mark.parametrize(
    "over, message",
    [
        ({"destination": 999_999}, "مقصد"),
        ({"destination": None}, "مقصد"),
        ({"url": "https://evil.example.com/x"}, "نشانی آزاد"),
        ({"map": {"title": "nope"}}, "نگاشت"),
        ({"map": {"bad key!": "subject"}}, "نگاشت"),
        ({"map": "subject"}, "نگاشت"),
        ({"response_field": "nope"}, "فیلد پاسخ"),
        ({"response_field": "amount", "response_path": "data..code"}, "مسیر پاسخ"),
        ({"response_path": "data.code; DROP"}, "مسیر پاسخ"),
    ],
)
def test_publish_validation(form, admin, manager, client_for, make_user, over, message):
    enable(client_for(manager))
    destination = make_destination(client_for(manager))
    with pytest.raises(BusinessError) as exc:
        publish_process(form, admin, make_user("boss-v"), action_for(destination["id"], **over))
    assert message in exc.value.fields["call"]


def test_publish_rejects_inactive_destination(form, admin, manager, client_for, make_user):
    enable(client_for(manager))
    destination = make_destination(client_for(manager), is_active=False)
    with pytest.raises(BusinessError) as exc:
        publish_process(form, admin, make_user("boss-i"), action_for(destination["id"]))
    assert "غیرفعال" in exc.value.fields["call"]


# ─── مسیر خوش: درخواست جلو می‌رود، فراخوانی در پس‌زمینه، پاسخ فیلد را پر می‌کند ───


def test_call_runs_in_background_and_response_fills_field(setup, sent, client_for):
    from core.integrations.models import ExternalCall

    request = start_and_approve(setup)
    # تأیید مدیر تمام شده و درخواست به پایان رسیده، بی آن‌که فراخوانی هنوز فرستاده شده باشد
    assert request.status == Request.Status.COMPLETED
    assert external_calls(sent) == []
    call = ExternalCall.objects.get(request=request)
    assert call.status == "queued" and call.destination_name == "حسابداری" and call.title == "ثبت در حسابداری"

    drain()
    call.refresh_from_db()
    assert call.status == "delivered" and call.attempts == 1 and call.last_status_code == 200
    (sent_call,) = external_calls(sent)
    body = json.loads(sent_call["body"])
    assert body["type"] == "external_call" and body["id"] == str(call.call_id)
    assert body["data"] == {"title": "میز اداری", "total": 3_000_000}
    assert "داخلی" not in sent_call["body"].decode()  # فیلد نگاشت‌نشده بیرون نمی‌رود
    assert body["request"]["process"]["title"] == "خرید" and body["request"]["status"] == "completed"
    # امضا با همان راز مقصد و همان قالب وب‌هوک سنجیده می‌شود
    secret = setup["destination"]["secret"]
    timestamp = sent_call["headers"]["X-Nikyar-Timestamp"]
    expected = "sha256=" + hmac.new(secret.encode(), f"{timestamp}.".encode() + sent_call["body"], hashlib.sha256).hexdigest()
    assert hmac.compare_digest(expected, sent_call["headers"]["X-Nikyar-Signature"])
    assert sent_call["headers"]["X-Nikyar-Call-Id"] == str(call.call_id)
    # پاسخ فیلد ساده را پر کرده و نتیجه روی درخواست دیده می‌شود
    request.refresh_from_db()
    assert request.data["external_code"] == "EXT-42"
    track = client_for(setup["clerk"]).get(f"/api/workflow/requests/{request.pk}/track/").json()
    (shown,) = track["external_calls"]
    assert shown["status"] == "delivered" and shown["destination_name"] == "حسابداری" and shown["title"] == "ثبت در حسابداری"


def test_call_record_rolls_back_with_request_transaction(setup):
    from core.integrations.models import ExternalCall

    with pytest.raises(RuntimeError), transaction.atomic():
        start_and_approve(setup)
        raise RuntimeError("rollback")
    assert not ExternalCall.objects.exists()
    assert not Job.objects.filter(name="integrations.external_call").exists()


# ─── مقصد خطادار: تلاش دوباره، ناموفقی نهایی و اعلان مدیر؛ درخواست گیر نمی‌کند ───


def test_failing_destination_retries_then_notifies_manager(setup, sent, manager, client_for):
    from core.integrations.models import ExternalCall

    enable(client_for(manager), webhook_max_attempts=2)
    sent["status"] = 500
    request = start_and_approve(setup)
    assert request.status == Request.Status.COMPLETED  # تأیید مدیر گیر نکرده است
    drain()
    call = ExternalCall.objects.get(request=request)
    assert call.status == "queued" and call.attempts == 1 and call.next_attempt_at is not None
    backdate_jobs()
    drain()
    call.refresh_from_db()
    assert call.status == "failed" and call.attempts == 2 and call.last_status_code == 500
    note = notified(manager).get()
    assert "حسابداری" in note.text
    request.refresh_from_db()
    assert "external_code" not in request.data
    # ارسال دوباره‌ی دستی پس از درست‌شدن مقصد
    sent["status"] = 200
    r = client_for(manager).post(f"{MGMT}/calls/{call.pk}/resend/", {}, format="json")
    assert r.status_code == 200, r.content
    drain()
    call.refresh_from_db()
    assert call.status == "delivered"


def test_worker_death_keeps_same_call_id(setup, sent):
    from core.integrations.models import ExternalCall

    request = start_and_approve(setup)
    Job.objects.filter(name="integrations.external_call").update(
        status=Job.Status.RUNNING, attempts=1, lease_owner="dead", lease_expires_at=timezone.now() - timedelta(seconds=1), started_at=timezone.now()
    )
    assert recover_interrupted() >= 1
    sent["error"] = ConnectionError("died mid-send")
    run_next()
    # کار وب‌هوک هم در صف است؛ کار فراخوانی را جلو بینداز تا نوبتش شود
    sent["error"] = None
    backdate_jobs()
    drain()
    call = ExternalCall.objects.get(request=request)
    assert call.status == "delivered"
    ids = {c["headers"]["X-Nikyar-Call-Id"] for c in external_calls(sent)}
    assert ids == {str(call.call_id)}


def test_bad_response_fails_without_filling_field(setup, sent, manager, client_for):
    from core.integrations.models import ExternalCall

    enable(client_for(manager), webhook_max_attempts=1)
    sent["body"] = b'{"data": {"other": 1}}'  # مسیر پاسخ در پاسخ نیست
    request = start_and_approve(setup)
    drain()
    call = ExternalCall.objects.get(request=request)
    assert call.status == "failed" and "پاسخ" in call.last_error
    request.refresh_from_db()
    assert "external_code" not in request.data
    assert notified(manager).exists()


# ─── خاموشی کلید اصلی، انقضای لایسنس و مقصد غیرفعال‌شده پس از انتشار ───


def test_master_off_fails_call_clearly_and_resend_after_enabling(setup, sent, manager, client_for):
    from core.integrations.models import ExternalCall

    client_for(manager).put(f"{MGMT}/config/", {"enabled": False, "rate_per_minute": 60, "webhook_max_attempts": 5}, format="json")
    request = start_and_approve(setup)  # خود فرایند و تأیید مدیر کار می‌کند
    assert request.status == Request.Status.COMPLETED
    drain()
    call = ExternalCall.objects.get(request=request)
    assert external_calls(sent) == []
    assert call.status == "failed" and "خاموش" in call.last_error
    assert notified(manager).exists()
    enable(client_for(manager))
    assert client_for(manager).post(f"{MGMT}/calls/{call.pk}/resend/", {}, format="json").status_code == 200
    drain()
    call.refresh_from_db()
    assert call.status == "delivered"


def test_license_expired_fails_call_like_step1(setup, sent, manager, monkeypatch):
    from core.integrations.models import ExternalCall
    from core.licensing import service as licensing

    request = start_and_approve(setup)
    monkeypatch.setattr(licensing, "status", lambda: type("S", (), {"expired": True, "modules": []})())
    drain()
    call = ExternalCall.objects.get(request=request)
    assert external_calls(sent) == []
    assert call.status == "failed" and "لایسنس" in call.last_error


def test_destination_deactivated_after_publish_does_not_block_approval(setup, sent, manager, client_for):
    from core.integrations.models import ExternalCall, WebhookDestination

    WebhookDestination.objects.filter(pk=setup["destination"]["id"]).update(is_active=False)
    workflow_service._compile.cache_clear()  # مثل راه‌اندازی دوباره‌ی سرور: بررسی انتشار نباید درخواست در جریان را بشکند
    request = start_and_approve(setup)
    assert request.status == Request.Status.COMPLETED
    drain()
    call = ExternalCall.objects.get(request=request)
    assert external_calls(sent) == []
    assert call.status == "failed" and "غیرفعال" in call.last_error
    assert notified(manager).exists()


def test_ssrf_boundary_rechecked_at_send_time(setup, sent):
    from core.integrations.models import ExternalCall, WebhookDestination

    request = start_and_approve(setup)
    # نشانی مقصد پس از ساخت به فراداده‌ی ابری عوض شده است؛ هنگام ارسال دوباره سنجیده می‌شود
    WebhookDestination.objects.filter(pk=setup["destination"]["id"]).update(url="http://169.254.169.254/latest/meta-data/")
    drain()
    call = ExternalCall.objects.get(request=request)
    assert external_calls(sent) == []
    assert call.status == "failed"


# ─── سطح مدیریت و طراح ───


def test_designer_destination_options_and_action_type(setup, make_user, client_for):
    designer = make_user("designer2", permissions=["workflow.design"])
    rows = client_for(designer).get("/api/workflow/processes/external-destinations/").json()
    assert rows == [{"id": setup["destination"]["id"], "name": "حسابداری", "is_active": True}]  # بی نشانی و راز
    assert client_for(setup["clerk"]).get("/api/workflow/processes/external-destinations/").status_code == 403
    types = {a["code"]: a["title"] for a in client_for(designer).get("/api/workflow/processes/action-types/").json()}
    assert types["external_call"] == "فراخوانی بیرونی"


def test_calls_list_requires_integrations_manage(setup, manager, client_for):
    request = start_and_approve(setup)
    rows = client_for(manager).get(f"{MGMT}/calls/").json()
    assert len(rows) == 1 and rows[0]["request"] == request.pk and rows[0]["status"] == "queued"
    assert client_for(setup["clerk"]).get(f"{MGMT}/calls/").status_code == 403
    # ارسال دوباره‌ی فراخوانی در صف رد می‌شود
    r = client_for(manager).post(f"{MGMT}/calls/{rows[0]['id']}/resend/", {}, format="json")
    assert r.status_code == 400 and r.json()["code"] == "already_queued"
