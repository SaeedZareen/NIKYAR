"""بسته‌ی اصلاحی ۴: بن‌بست‌های انتشار، آشکارساز درخواست گیرکرده و کنترل مرحله.

هر تست سناریوی اثبات‌شده‌ی بررسی R5/R6/R7 را بازسازی می‌کند: پیش از اصلاح قرمز، پس از آن سبز.
"""

import pytest
from django.utils import timezone

from core.accounts.models import Role
from core.forms import engine as form_engine
from core.forms.fieldtypes import Ctx
from core.forms.models import Form, FormVersion
from core.kernel.api import BusinessError
from core.notifications.models import Notification
from core.workflow import bpmn, deadlines, manage, service
from core.workflow.models import Event, Process, ProcessVersion, Request, Task
from tests.test_workflow_engine import document, ext, flow, prop
from tests.test_workflow_routing import linear, open_task, publish

BUDGET = {"id": "budget_code", "type": "text", "label": "کد بودجه", "readonly": True}
SUBJECT = {"id": "subject", "type": "text", "label": "موضوع", "required": True}


def make_form(code, *fields, rules=None):
    definition = {"sections": [{"id": "s", "fields": list(fields)}]}
    if rules:
        definition["rules"] = rules
    form = Form.objects.create(code=code, title="فرم آزمون", fill_by_everyone=True)
    FormVersion.objects.create(form=form, number=1, status=FormVersion.Status.PUBLISHED, definition=definition)
    return form


def definition_of(*fields, rules=None):
    definition = {"sections": [{"id": "s", "fields": list(fields)}]}
    if rules:
        definition["rules"] = rules
    return definition


def publish_direct(form, text, admin):
    """نسخه‌ی منتشرشده بی بررسی انتشار (شبیه نسخه‌ای که پیش از این بسته منتشر شده است)."""
    process = Process.objects.create(code=f"p{Process.objects.count() + 1}", title="درخواست آزمون", form=form, start_by_everyone=True)
    ProcessVersion.objects.create(
        process=process, number=1, bpmn=text, status=ProcessVersion.Status.PUBLISHED, form_version=form.current_version(), published_by=admin
    )
    return process


# ─── ۴-الف) فیلد مرحله‌ای فقط‌خواندنی در فرم، الزامی در مرحله ─────────────


@pytest.fixture
def budget_process(db, admin, make_user):
    form = make_form("budget-form", SUBJECT, BUDGET)
    finance = make_user("finance")
    text = linear(("fin", "مالی", {"type": "user", "user": finance.pk}, {"fields": {"budget_code": "required"}}))
    return publish(form, text, admin), finance


def test_step_required_readonly_field_can_be_filled(budget_process, make_user):
    process, finance = budget_process
    request = service.start(process, make_user("req"), {"subject": "خرید"})
    task = open_task(request, "fin")
    request = service.complete(task, finance, "approve", data={"subject": "خرید", "budget_code": "B-100"})
    assert request.status == Request.Status.COMPLETED
    assert request.data["budget_code"] == "B-100"


# ─── ۴-ز) تکمیل بدون داده، الزام مرحله را دور نمی‌زند ─────────────────────


def test_complete_without_data_enforces_step_required(budget_process, make_user):
    process, finance = budget_process
    request = service.start(process, make_user("req"), {"subject": "خرید"})
    task = open_task(request, "fin")
    with pytest.raises(BusinessError) as exc:
        service.complete(task, finance, "approve")
    assert "کد بودجه" in str(exc.value.fields)
    assert Task.objects.get(pk=task.pk).status == Task.Status.OPEN


# ─── ۴-ب) فرم «فقط‌خواندنی + الزامی» منتشر نمی‌شود ────────────────────────


@pytest.mark.parametrize(
    "field",
    [
        {"id": "code", "type": "text", "label": "کد", "readonly": True, "required": True},
        {"id": "code", "type": "text", "label": "کد", "readonly": True, "required_if": {"==": [{"var": "subject"}, "x"]}},
        {"id": "code", "type": "text", "label": "کد", "readonly_if": {"==": [{"var": "subject"}, "x"]}, "required": True},
    ],
)
def test_readonly_required_form_is_rejected(field):
    with pytest.raises(BusinessError) as exc:
        form_engine.check_definition(definition_of(SUBJECT, field))
    assert any("فقط‌خواندنی" in message and "الزامی" in message for message in exc.value.fields.values())


@pytest.mark.parametrize(
    "field",
    [
        {"id": "code", "type": "text", "label": "کد", "readonly": True, "required": True, "default": "A-1"},
        {"id": "code", "type": "text", "label": "نام", "readonly": True, "required": True, "prefill": "full_name"},
        {"id": "code", "type": "text", "label": "کد", "readonly": True},
        {"id": "code", "type": "text", "label": "کد", "required": True},
    ],
)
def test_readonly_required_with_value_source_publishes(field):
    form_engine.check_definition(definition_of(SUBJECT, field))


# ─── ۴-ج) حلقه‌ی خودکار بدون کار کاربری ───────────────────────────────────


def service_task(tid, name, action, flows_in, flows_out):
    body = f'<bpmn:extensionElements><spiffworkflow:serviceTaskOperator id="nikyar"/><spiffworkflow:properties>{prop("action", action)}</spiffworkflow:properties></bpmn:extensionElements>'
    ins = "".join(f"<bpmn:incoming>{f}</bpmn:incoming>" for f in flows_in)
    outs = "".join(f"<bpmn:outgoing>{f}</bpmn:outgoing>" for f in flows_out)
    return f'<bpmn:serviceTask id="{tid}" name="{name}">{body}{ins}{outs}</bpmn:serviceTask>'


def auto_loop(user_id):
    """اقدام اعلان ← دروازه ← برگشت به اقدام؛ بی کار کاربری و بی تایمر."""
    return document(
        '<bpmn:startEvent id="start"><bpmn:outgoing>f1</bpmn:outgoing></bpmn:startEvent>',
        service_task("notify_step", "اعلان", {"type": "notify", "to": {"type": "user", "user": user_id}, "text": "سلام"}, ["f1", "f4"], ["f2"]),
        '<bpmn:exclusiveGateway id="g" name="دروازه" default="f4"><bpmn:incoming>f2</bpmn:incoming><bpmn:outgoing>f3</bpmn:outgoing><bpmn:outgoing>f4</bpmn:outgoing></bpmn:exclusiveGateway>',
        '<bpmn:endEvent id="end" name="پایان"><bpmn:incoming>f3</bpmn:incoming></bpmn:endEvent>',
        flow("f1", "start", "notify_step"),
        flow("f2", "notify_step", "g"),
        flow("f3", "g", "end", 'subject == "پایان"'),
        flow("f4", "g", "notify_step"),
    )


def test_auto_loop_is_rejected_at_publish(db, make_user):
    form = make_form("loop-form", SUBJECT)
    with pytest.raises(BusinessError) as exc:
        bpmn.check(auto_loop(make_user("loop_user").pk), form.current_version().definition)
    assert any("حلقه" in message for message in exc.value.fields.values())


def test_return_loop_with_user_task_publishes(db, make_user):
    """حلقه‌ی بازگشت برای اصلاح که کار کاربری دارد نباید بشکند."""
    form = make_form("return-form", SUBJECT)
    worker = make_user("worker")
    text = document(
        '<bpmn:startEvent id="start"><bpmn:outgoing>f1</bpmn:outgoing></bpmn:startEvent>',
        f'<bpmn:userTask id="work" name="بررسی">{ext(prop("assignee", {"type": "user", "user": worker.pk}))}<bpmn:incoming>f1</bpmn:incoming><bpmn:incoming>f4</bpmn:incoming><bpmn:outgoing>f2</bpmn:outgoing></bpmn:userTask>',
        '<bpmn:exclusiveGateway id="g" name="نتیجه" default="f4"><bpmn:incoming>f2</bpmn:incoming><bpmn:outgoing>f3</bpmn:outgoing><bpmn:outgoing>f4</bpmn:outgoing></bpmn:exclusiveGateway>',
        '<bpmn:endEvent id="end" name="پایان"><bpmn:incoming>f3</bpmn:incoming></bpmn:endEvent>',
        flow("f1", "start", "work"),
        flow("f2", "work", "g"),
        flow("f3", "g", "end", 'decision == "approve"'),
        flow("f4", "g", "work"),
    )
    bpmn.check(text, form.current_version().definition)


def test_auto_loop_at_runtime_is_capped_and_stuck(db, admin, make_user, django_capture_on_commit_callbacks):
    """نسخه‌ی قدیمیِ منتشرشده اگر به اجرا رسید: سقف گام، وضعیت گیرکرده، رویداد و اعلان به مدیر فرایند."""
    form = make_form("loop-runtime-form", SUBJECT)
    process = publish_direct(form, auto_loop(make_user("loop_target").pk), admin)
    with django_capture_on_commit_callbacks(execute=True):
        request = service.start(process, make_user("req"), {"subject": "خرید"})
    request.refresh_from_db()
    assert request.status == Request.Status.RUNNING
    assert request.stuck_at is not None
    assert request.events.filter(kind=Event.Kind.STUCK).exists()
    assert Notification.objects.filter(kind="workflow.message").count() <= 100
    assert Notification.objects.filter(user=admin, kind="workflow.stuck").exists()


# ─── ۴-د) رد در شاخه‌ی موازی ──────────────────────────────────────────────


def parallel_reject(a_id, b_id):
    """موازی دو شاخه؛ شاخه‌ی دوم با «رد» به پایان می‌رود و پیوستن هرگز شلیک نمی‌شود."""
    return document(
        '<bpmn:startEvent id="start"><bpmn:outgoing>f1</bpmn:outgoing></bpmn:startEvent>',
        '<bpmn:parallelGateway id="split"><bpmn:incoming>f1</bpmn:incoming><bpmn:outgoing>f2</bpmn:outgoing><bpmn:outgoing>f3</bpmn:outgoing></bpmn:parallelGateway>',
        f'<bpmn:userTask id="a" name="شاخه‌ی الف">{ext(prop("assignee", {"type": "user", "user": a_id}))}<bpmn:incoming>f2</bpmn:incoming><bpmn:outgoing>f4</bpmn:outgoing></bpmn:userTask>',
        f'<bpmn:userTask id="b" name="شاخه‌ی ب">{ext(prop("assignee", {"type": "user", "user": b_id}))}<bpmn:incoming>f3</bpmn:incoming><bpmn:outgoing>f5</bpmn:outgoing></bpmn:userTask>',
        '<bpmn:exclusiveGateway id="g" name="نتیجه‌ی ب" default="f7"><bpmn:incoming>f5</bpmn:incoming><bpmn:outgoing>f6</bpmn:outgoing><bpmn:outgoing>f7</bpmn:outgoing></bpmn:exclusiveGateway>',
        '<bpmn:parallelGateway id="join"><bpmn:incoming>f4</bpmn:incoming><bpmn:incoming>f6</bpmn:incoming><bpmn:outgoing>f8</bpmn:outgoing></bpmn:parallelGateway>',
        '<bpmn:endEvent id="done" name="انجام"><bpmn:incoming>f8</bpmn:incoming></bpmn:endEvent>',
        f'<bpmn:endEvent id="rejected" name="رد شد">{ext(prop("outcome", "rejected"))}<bpmn:incoming>f7</bpmn:incoming></bpmn:endEvent>',
        flow("f1", "start", "split"),
        flow("f2", "split", "a"),
        flow("f3", "split", "b"),
        flow("f4", "a", "join"),
        flow("f5", "b", "g"),
        flow("f6", "g", "join", 'decision == "approve"'),
        flow("f7", "g", "rejected"),
        flow("f8", "join", "done"),
    )


def test_parallel_branch_to_end_warns_at_publish(db, make_user):
    form = make_form("parallel-form", SUBJECT)
    with pytest.raises(BusinessError) as exc:
        bpmn.check(parallel_reject(make_user("pa").pk, make_user("pb").pk), form.current_version().definition)
    assert any("موازی" in message for message in exc.value.fields.values())


# ─── ۴-ه) آشکارساز و فیلتر گیرکرده ────────────────────────────────────────


def test_stuck_detector_filter_and_single_notification(db, admin, make_user, django_capture_on_commit_callbacks):
    form = make_form("stuck-form", SUBJECT)
    worker = make_user("worker")
    process = publish(form, linear(("work", "بررسی", {"type": "user", "user": worker.pk}, {})), admin)
    requester = make_user("req")
    stuck = service.start(process, requester, {"subject": "گیرکرده"})
    waiting = service.start(process, requester, {"subject": "منتظر کار"})
    timed = service.start(process, requester, {"subject": "منتظر تایمر"})
    # گیرکرده: در جریان، بی کار باز، بی انتظار زمان‌دار
    stuck.tasks.update(status=Task.Status.CANCELLED)
    # منتظر تایمر: کار باز ندارد ولی پایان انتظار دارد
    timed.tasks.update(status=Task.Status.CANCELLED)
    Request.objects.filter(pk=timed.pk).update(wake_at=timezone.now() + timezone.timedelta(days=1))

    with django_capture_on_commit_callbacks(execute=True):
        deadlines.run()
        deadlines.run()  # اجرای دوم نباید اعلان تکراری بفرستد

    stuck.refresh_from_db()
    assert stuck.stuck_at is not None
    assert stuck.events.filter(kind=Event.Kind.STUCK).count() == 1
    assert Notification.objects.filter(user=admin, kind="workflow.stuck").count() == 1
    found = set(Request.objects.filter(manage.problem_filter("stuck")).values_list("pk", flat=True))
    assert stuck.pk in found
    assert waiting.pk not in found
    assert timed.pk not in found


def test_parallel_reject_at_runtime_becomes_stuck(db, admin, make_user, django_capture_on_commit_callbacks):
    form = make_form("parallel-runtime-form", SUBJECT)
    a, b = make_user("pa"), make_user("pb")
    process = publish_direct(form, parallel_reject(a.pk, b.pk), admin)
    request = service.start(process, make_user("req"), {"subject": "خرید"})
    service.complete(open_task(request, "a"), a, "approve")
    request = service.complete(open_task(request, "b"), b, "reject", comment="نمی‌شود")
    assert request.status == Request.Status.RUNNING
    assert not request.tasks.filter(status=Task.Status.OPEN).exists()
    with django_capture_on_commit_callbacks(execute=True):
        deadlines.run()
    request.refresh_from_db()
    assert request.stuck_at is not None
    assert Notification.objects.filter(user=admin, kind="workflow.stuck").exists()
    assert request.pk in set(Request.objects.filter(manage.problem_filter("stuck")).values_list("pk", flat=True))


# ─── ۴-و) یادداشت نظر گیرنده‌ها ───────────────────────────────────────────


def test_vote_comment_visible_in_task_api(db, admin, make_user, client_for):
    form = make_form("vote-form", SUBJECT)
    board = Role.objects.create(name="کمیسیون", permissions=[])
    first, second = make_user("first"), make_user("second")
    first.roles.add(board)
    second.roles.add(board)
    decisions = [{"value": "approve", "label": "تأیید"}, {"value": "reject", "label": "رد", "comment": "required"}]
    text = linear(("vote", "رأی کمیسیون", {"type": "role", "role": board.pk}, {"decisions": decisions, "completion": "all"}))
    process = publish(form, text, admin)
    request = service.start(process, make_user("req"), {"subject": "خرید"})
    task = open_task(request, "vote")
    service.complete(task, first, "approve", comment="با سقف بودجه موافقم")
    response = client_for(second).get(f"/api/workflow/tasks/{task.pk}/")
    assert response.status_code == 200
    votes = response.json()["detail"]["votes"]
    assert next(v for v in votes if v["candidate"] == str(first))["comment"] == "با سقف بودجه موافقم"


# ─── ۴-ز) قاعده‌ی بین‌فیلدی با فیلد خالی ───────────────────────────────────


def cross_field_definition():
    return definition_of(
        {"id": "amount", "type": "amount", "label": "مبلغ", "required": True},
        {"id": "budget_code", "type": "text", "label": "کد بودجه"},
        rules=[
            {
                "id": "big_needs_budget",
                "condition": {"or": [{"<=": [{"var": "amount"}, 100_000_000]}, {"!!": {"var": "budget_code"}}]},
                "message": "برای خرید بالای ۱۰۰ میلیون کد بودجه الزامی است.",
                "field": "budget_code",
            }
        ],
    )


def test_cross_field_rule_fires_when_referenced_field_empty():
    with pytest.raises(BusinessError) as exc:
        form_engine.validate_data(cross_field_definition(), {"amount": 220_000_000}, Ctx())
    assert "کد بودجه" in exc.value.fields["budget_code"]


def test_cross_field_rule_passes_with_code_or_small_amount():
    assert form_engine.validate_data(cross_field_definition(), {"amount": 220_000_000, "budget_code": "B-1"}, Ctx())["budget_code"] == "B-1"
    assert form_engine.validate_data(cross_field_definition(), {"amount": 50_000_000}, Ctx())["amount"] == 50_000_000
