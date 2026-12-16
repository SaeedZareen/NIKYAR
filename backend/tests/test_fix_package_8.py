"""بسته‌ی اصلاحی ۸: بازگشت برای اصلاح در فرایندهای آماده، لغو رسمی تا تصمیم نهایی، بنر انقضا از ۷ روز مانده.

پیش‌فرض‌های پذیرفته‌شده‌ی سعید (2026-12-16): لغو تا پیش از تصمیم نهایی؛ بنر فقط از ۷ روز مانده یا گذشته.
"""

from datetime import date, datetime, time, timedelta

import pytest
from django.utils import timezone

from core.kernel.api import BusinessError
from core.licensing.models import LicenseState
from core.notifications.models import Notification
from core.workflow import bpmn, service
from core.workflow.models import Event, Process, Request, Task
from modules.hr.models import EmployeeEvent
from tests.test_hr_ready import jal, next_working, setup  # noqa: F401
from tests.test_workflow_engine import document, flow, form_definition, user_task
from tests.test_workflow_routing import form, linear, open_task, org, publish  # noqa: F401

pytestmark = pytest.mark.django_db
REQUESTS = "/api/workflow/requests/"


def submit_leave(setup, days=2):  # noqa: F811
    start, end = next_working(date.today(), days)
    process = Process.objects.get(ready="hr-leave")
    request = service.start(process, setup["clerk"], {"leave_type": "annual", "period": {"start": jal(start), "end": jal(end)}, "note": "سفر"})
    service.complete(open_task(request, "Task_manager"), setup["fin_mgr"], "approve")
    return request


# ─── ۸-الف) بازگشت برای اصلاح ──────────────────────────────────────────


def test_leave_return_for_correction_round_trip(setup, client_for, django_capture_on_commit_callbacks):  # noqa: F811
    # مأموریت هم در مرحله‌ی منابع انسانی تصمیم بازگشت دارد
    mission = Process.objects.get(ready="hr-mission").current_version()
    assert "return" in [d["value"] for d in service.decisions_for(mission, "Task_hr")]

    request = submit_leave(setup)
    hr_task = open_task(request, "Task_hr")
    assert [d["value"] for d in service.decisions_of(hr_task)] == ["approve", "return", "reject"]
    # بازگشت بی‌یادداشت رد می‌شود
    with pytest.raises(BusinessError) as exc:
        service.complete(hr_task, setup["auditor"], "return")
    assert "comment" in exc.value.fields
    with django_capture_on_commit_callbacks(execute=True):
        service.complete(hr_task, setup["auditor"], "return", "بازه‌ی مرخصی را با تعطیلات هماهنگ کنید")
    # همان درخواست، کار اصلاح نزد خود کارمند، با اعلان
    request.refresh_from_db()
    assert request.status == Request.Status.RUNNING
    fix = request.tasks.get(status=Task.Status.OPEN)
    assert fix.title == "اصلاح درخواست" and [u.username for u in fix.candidates.all()] == ["clerk"]
    assert Notification.objects.filter(user=setup["clerk"], kind="workflow.task").exists()
    # کارمند در صفحه‌ی درخواست وضعیت روشن و یادداشت منابع انسانی را می‌بیند
    page = client_for(setup["clerk"]).get(f"{REQUESTS}{request.pk}/track/").json()
    assert page["current_step"] == "اصلاح درخواست"
    assert page["waiting"][0]["mine"] is True
    returned = [h for h in page["history"] if h["decision"] == "بازگشت برای اصلاح"]
    assert len(returned) == 1 and returned[0]["comment"] == "بازه‌ی مرخصی را با تعطیلات هماهنگ کنید" and returned[0]["actor"] == str(setup["auditor"])
    # ارسال دوباره قاعده‌های فرایند آماده را دور نمی‌زند (مرخصی ازدواج حداکثر ۳ روز)
    start, end = next_working(date.today(), 4)
    bad = {**request.data, "leave_type": "marriage", "period": {"start": jal(start), "end": jal(end)}}
    with pytest.raises(BusinessError):
        service.complete(fix, setup["clerk"], "resubmit", "", bad)
    # اصلاح و ارسال دوباره‌ی همان درخواست؛ برگشت نزد منابع انسانی
    start, end = next_working(date.today(), 3)
    fixed = {**request.data, "period": {"start": jal(start), "end": jal(end)}, "note": "هماهنگ شد"}
    service.complete(fix, setup["clerk"], "resubmit", "", fixed)
    request.refresh_from_db()
    assert request.data["note"] == "هماهنگ شد" and request.data["period"] == {"start": jal(start), "end": jal(end)}
    hr_task = open_task(request, "Task_hr")
    service.complete(hr_task, setup["auditor"], "approve")
    request.refresh_from_db()
    assert request.status == Request.Status.COMPLETED
    assert EmployeeEvent.objects.get(request=request).days == 3
    # تاریخچه هر سه قدم رفت‌وبرگشت را با تصمیم و یادداشت نشان می‌دهد
    page = client_for(setup["clerk"]).get(f"{REQUESTS}{request.pk}/track/").json()
    assert [h["decision"] for h in page["history"] if h["kind"] == "task"] == ["تأیید", "بازگشت برای اصلاح", "ارسال دوباره", "تأیید"]


def test_designer_direct_return_loop_error_is_persian_and_guiding():
    """مسیر برگشت مستقیم از یک مرحله (دو مسیر خروجی) خطای فارسی راهنما می‌دهد، نه متن انگلیسی موتور."""
    text = document(
        '<bpmn:startEvent id="start"><bpmn:outgoing>f1</bpmn:outgoing></bpmn:startEvent>',
        user_task("t1", "ثبت و اصلاح", {"type": "requester"}, ["f1", "f4"], ["f2"]),
        user_task("t2", "بررسی مدیر", {"type": "requester_manager"}, ["f2"], ["f3", "f4"]),
        '<bpmn:endEvent id="end"><bpmn:incoming>f3</bpmn:incoming></bpmn:endEvent>',
        flow("f1", "start", "t1"),
        flow("f2", "t1", "t2"),
        flow("f3", "t2", "end"),
        flow("f4", "t2", "t1"),
    )
    with pytest.raises(BusinessError) as exc:
        bpmn.check(text, form_definition())
    message = exc.value.fields["t2"]
    assert "دروازه" in message and "تصمیم" in message
    assert "Multiple" not in message and "outgoing" not in message


# ─── ۸-ب) لغو رسمی تا تصمیم نهایی ──────────────────────────────────────


@pytest.fixture
def two_step(org, form, admin):  # noqa: F811
    text = linear(
        ("t1", "بررسی حسابدار", {"type": "user", "user": org["clerk"].pk}, {}),
        ("t2", "تأیید مدیر مالی", {"type": "user", "user": org["fin_mgr"].pk}, {}),
    )
    return publish(form, text, admin)


def test_cancel_after_first_step_closes_open_task_and_notifies(two_step, org, client_for, django_capture_on_commit_callbacks):  # noqa: F811
    request = service.start(two_step, org["ceo"], {"subject": "خرید میز"})
    service.complete(open_task(request, "t1"), org["clerk"], "approve")
    ceo = client_for(org["ceo"])
    assert ceo.get(f"{REQUESTS}{request.pk}/track/").json()["can_cancel"] is True
    with django_capture_on_commit_callbacks(execute=True):
        page = ceo.post(f"{REQUESTS}{request.pk}/cancel/", {"reason": "دیگر لازم نیست"}, format="json").json()
    assert page["status"] == "cancelled" and page["waiting"] == []
    request.refresh_from_db()
    assert request.status == Request.Status.CANCELLED and not request.tasks.filter(status=Task.Status.OPEN).exists()
    assert request.events.get(kind=Event.Kind.CANCELLED).comment == "دیگر لازم نیست"
    # انجام‌دهنده‌ی مرحله‌ی جاری اعلان لغو می‌گیرد
    assert Notification.objects.filter(user=org["fin_mgr"], kind="workflow.cancelled").exists()


def test_cancel_others_after_final_decision_and_when_expired(two_step, org, client_for):  # noqa: F811
    request = service.start(two_step, org["ceo"], {"subject": "خرید میز"})
    service.complete(open_task(request, "t1"), org["clerk"], "approve")
    # شرکت‌کننده‌ای که درخواست‌دهنده نیست نمی‌تواند لغو کند
    assert client_for(org["clerk"]).post(f"{REQUESTS}{request.pk}/cancel/", {}).status_code == 403
    # پس از تصمیم نهایی لغو بسته است
    service.complete(open_task(request, "t2"), org["fin_mgr"], "approve")
    assert client_for(org["ceo"]).post(f"{REQUESTS}{request.pk}/cancel/", {}).status_code == 403
    # در حالت فقط‌خواندنی انقضا لغو بسته است
    fresh = service.start(two_step, org["ceo"], {"subject": "دوم"})
    LicenseState.objects.get_or_create()
    LicenseState.objects.update(trial_started_at=timezone.now() - timedelta(days=40))
    r = client_for(org["ceo"]).post(f"{REQUESTS}{fresh.pk}/cancel/", {})
    assert r.status_code == 403 and r.json()["code"] == "license_expired"
    fresh.refresh_from_db()
    assert fresh.status == Request.Status.RUNNING


# ─── ۸-ج) بنر انقضا فقط از ۷ روز مانده ─────────────────────────────────


@pytest.mark.parametrize("days_left,warn", [(29, False), (7, False), (6, True), (0, True), (-1, True)])
def test_license_banner_warns_only_from_seven_days_left(api, days_left, warn):
    """«روز مانده»ی نمایشی days_left+1 است: ۳۰ و ۸ روز مانده بنر ندارد، ۷ روز مانده و گذشته دارد."""
    start = timezone.localdate() - timedelta(days=29 - days_left)
    LicenseState.objects.get_or_create()
    LicenseState.objects.update(trial_started_at=timezone.make_aware(datetime.combine(start, time(12, 0))))
    s = api.get("/api/license/").json()
    assert s["days_left"] == days_left and s["warn"] is warn and s["expired"] is (days_left < 0)
