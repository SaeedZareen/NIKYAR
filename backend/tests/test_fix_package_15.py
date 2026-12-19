"""بسته‌ی اصلاحی ۱۵ — کارایی مقیاس (مدرک: بخش پایگاه داده‌ی بررسی عمیق هسته، DB-01/02/03/05/07).

چک مقدار یکتا و آزادسازی فایل دیگر JSONها را نمی‌پویند (جدول سایه/ارجاع با ایندکس)،
شمارش کارتابل از سمت گیرنده می‌شمارد، داده‌های رشدکننده سقف نگه‌داری قابل تنظیم دارند
و ایندکس‌های گمشده‌ی مشخص آمده‌اند. خروجی و رفتار سالم (کنترل منفی) عوض نمی‌شود.
"""

from datetime import timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from core.accounts.models import LoginChallenge
from core.audit.models import AuditLog
from core.delegation.models import Delegation
from core.files import service as files
from core.files.models import StoredFile
from core.forms import service as form_service
from core.forms.models import Form, FormVersion, Submission
from core.kernel.api import BusinessError
from core.messaging.models import Delivery
from core.notifications.models import Notification
from core.settings.service import read as read_settings
from core.workflow import inbox
from core.workflow.models import Process, ProcessVersion, QuickAction, Request, Task, TaskVote

UNIQUE_FORM = {
    "sections": [
        {
            "id": "main",
            "title": "ثبت",
            "columns": 1,
            "fields": [
                {"id": "code", "type": "text", "label": "کد", "unique": True},
                {"id": "note", "type": "text", "label": "یادداشت"},
                {"id": "docs", "type": "attachment", "label": "پیوست", "props": {"multiple": True, "extensions": ["pdf", "png"]}},
            ],
        }
    ]
}


def make_form(code="scale-form", definition=UNIQUE_FORM):
    form = Form.objects.create(code=code, title=code, fill_by_everyone=True)
    version = FormVersion.objects.create(form=form, number=1, definition=definition, status=FormVersion.Status.PUBLISHED)
    return form, version


def make_file(user, *, claimed=True, days_old=0):
    stored = StoredFile.objects.create(
        name="a.pdf",
        extension="pdf",
        size=10,
        sha256="x" * 64,
        uploaded_by=user,
        uploaded_at=timezone.now() - timedelta(days=days_old),
        claimed=claimed,
    )
    stored.file.name = f"files/test/{stored.id.hex}"
    stored.save(update_fields=["file"])
    return stored


def sql_of(captured):
    return " ".join(q["sql"].lower() for q in captured)


# ─── DB-01: چک مقدار یکتا پویش JSON نیست ───


@pytest.mark.django_db
def test_unique_check_uses_index_not_json_scan(make_user):
    user = make_user("unique15")
    form, version = make_form()
    Submission.objects.bulk_create(
        Submission(form=form, version=version, created_by=user, status=Submission.Status.SUBMITTED, data={"code": f"C{i}", "docs": []}) for i in range(200)
    )
    form_service.rebuild_unique_values()
    with CaptureQueriesContext(connection) as captured:
        with pytest.raises(BusinessError):
            form_service._check_unique(form, None, UNIQUE_FORM, {"code": "C100"})
        form_service._check_unique(form, None, UNIQUE_FORM, {"code": "NEW"})
    sql = sql_of(captured)
    assert "json" not in sql, sql
    assert len(captured) <= 2


@pytest.mark.django_db
def test_unique_semantics_unchanged(make_user):
    """کنترل منفی: تکراری رد، تازه قبول، پیش‌نویس تکراری سد نمی‌کند، ویرایش خود ثبت با همان مقدار قبول."""
    user = make_user("unique15b")
    form, version = make_form("scale-form-b")
    first = form_service.save_submission(user=user, data={"code": "A1", "docs": []}, submit=True, form=form)
    with pytest.raises(BusinessError):
        form_service.save_submission(user=user, data={"code": "A1", "docs": []}, submit=True, form=form)
    # پیش‌نویس با همان مقدار ساخته می‌شود ولی ثبت نهاییش رد می‌شود
    draft = form_service.save_submission(user=user, data={"code": "A1", "docs": []}, submit=False, form=form)
    with pytest.raises(BusinessError):
        form_service.save_submission(user=user, data={"code": "A1", "docs": []}, submit=True, submission=draft)
    # مقدار تازه و اقدام سیستمی با مقدار تکراری
    form_service.save_submission(user=user, data={"code": "A2", "docs": []}, submit=True, form=form)
    with pytest.raises(BusinessError):
        form_service.system_submission(form, user, {"code": "A2", "docs": []})
    # ویرایش ثبت نهایی در مهلت، با همان مقدار خودش
    form.edit_hours = 24
    form.save(update_fields=["edit_hours"])
    edited = form_service.save_submission(user=user, data={"code": "A1", "note": "ویرایش", "docs": []}, submit=True, submission=first)
    assert edited.data["note"] == "ویرایش"


# ─── DB-02: آزادسازی فایل پویش JSON نیست؛ یتیم تصاحب‌شده پاک می‌شود ───


@pytest.mark.django_db
def test_file_release_uses_reference_table_not_json_scan(make_user):
    user = make_user("file15")
    form, version = make_form("scale-form-c")
    attached = make_file(user)
    orphan = make_file(user)
    Submission.objects.bulk_create(
        Submission(form=form, version=version, created_by=user, status=Submission.Status.SUBMITTED, data={"code": f"C{i}", "docs": []}) for i in range(200)
    )
    Submission.objects.create(form=form, version=version, created_by=user, status=Submission.Status.SUBMITTED, data={"code": "F1", "docs": [str(attached.pk)]})
    with CaptureQueriesContext(connection) as captured:
        assert files.referenced(attached.pk)
        assert not files.referenced(orphan.pk)
    sql = sql_of(captured)
    assert "like" not in sql, sql
    files.release(attached.pk)
    assert StoredFile.objects.filter(pk=attached.pk).exists()  # کنترل منفی: ارجاع واقعی نگه می‌دارد
    files.release(orphan.pk)
    assert not StoredFile.objects.filter(pk=orphan.pk).exists()


@pytest.mark.django_db
def test_claimed_orphan_file_cleaned_after_retention(make_user):
    user = make_user("file15b")
    form, version = make_form("scale-form-d")
    attached_old = make_file(user, days_old=40)
    orphan_old = make_file(user, days_old=40)
    orphan_fresh = make_file(user, days_old=2)
    Submission.objects.create(
        form=form, version=version, created_by=user, status=Submission.Status.SUBMITTED, data={"code": "F2", "docs": [str(attached_old.pk)]}
    )
    removed = files.cleanup()
    assert removed >= 1
    assert not StoredFile.objects.filter(pk=orphan_old.pk).exists()
    assert StoredFile.objects.filter(pk=attached_old.pk).exists()  # کنترل منفی
    assert StoredFile.objects.filter(pk=orphan_fresh.pk).exists()  # کنترل منفی: تازه است


# ─── DB-03: شمارش کارتابل از سمت گیرنده، با همان خروجی ───


def make_process(form, version, code="scale-process"):
    process = Process.objects.create(code=code, title=code, form=form)
    pversion = ProcessVersion.objects.create(process=process, number=1, bpmn="<x/>", form_version=version, status=ProcessVersion.Status.PUBLISHED)
    return process, pversion


def make_task(process, pversion, requester, candidates, *, claimed_by=None, completion=Task.Completion.ANY, status=Task.Status.OPEN):
    request = Request.objects.create(process=process, version=pversion, requester=requester, created_by=requester, status=Request.Status.RUNNING, data={})
    task = Task.objects.create(request=request, element="step", title="کار", status=status, completion=completion, claimed_by=claimed_by)
    task.candidates.set(candidates)
    return task


@pytest.mark.django_db
def test_inbox_counts_same_output_without_candidate_count_scan(make_user):
    me, other, boss = make_user("me15"), make_user("other15"), make_user("boss15")
    form, version = make_form("scale-form-e")
    process, pversion = make_process(form, version)
    make_task(process, pversion, me, [me])  # mine: تک‌گیرنده
    make_task(process, pversion, me, [me, other], claimed_by=me)  # mine: برداشته
    all_task = make_task(process, pversion, me, [me, other], completion=Task.Completion.ALL)  # mine: همه، نظر نداده
    voted = make_task(process, pversion, me, [me, other], completion=Task.Completion.ALL)
    TaskVote.objects.create(task=voted, candidate=me, actor=me, decision="approve")  # نظر داده: mine نیست
    make_task(process, pversion, me, [me, other])  # group
    make_task(process, pversion, me, [other])  # دیگری
    make_task(process, pversion, me, [me], status=Task.Status.DONE)  # انجام‌شده شمرده نمی‌شود
    today = timezone.localdate()
    Delegation.objects.create(principal=boss, delegate=me, start_date=today, end_date=today + timedelta(days=1))
    make_task(process, pversion, boss, [boss])  # delegated
    make_task(process, pversion, boss, [boss, me])  # خودم گیرنده‌ام: delegated نیست (group است)
    expected = {name: inbox.box(me, name).count() for name in ("mine", "group", "delegated")}
    with CaptureQueriesContext(connection) as captured:
        counts = inbox.counts(me)
    assert counts == expected == {"mine": 3, "group": 2, "delegated": 1}
    sql = sql_of(captured)
    assert "count(distinct" not in sql.replace(" ", ""), sql
    assert all_task.pk  # سکوت لینتر


# ─── DB-05: سقف نگه‌داری داده‌های رشدکننده ───


@pytest.mark.django_db
def test_retention_defaults_in_settings():
    system = read_settings("system")
    assert system["notifications_keep_days"] == 180
    assert system["deliveries_keep_days"] == 180
    assert system["audit_keep_days"] == 730
    assert system["request_draft_days"] == 90


@pytest.mark.django_db(transaction=True)
def test_retention_cleanup_deletes_only_expired_growing_data(make_user):
    from core.jobs.retention import run as retention_run

    user = make_user("retention15")
    now = timezone.now()
    old = now - timedelta(days=400)
    # اعلان: خوانده‌ی قدیمی پاک، خوانده‌نشده‌ی قدیمی و خوانده‌ی تازه می‌مانند
    read_old = Notification.objects.create(user=user, kind="x", text="قدیمی خوانده", read_at=old)
    unread_old = Notification.objects.create(user=user, kind="x", text="قدیمی نخوانده")
    read_fresh = Notification.objects.create(user=user, kind="x", text="تازه خوانده", read_at=now)
    Notification.objects.filter(pk__in=[read_old.pk, unread_old.pk]).update(created_at=old)
    # ارسال: پایان‌یافته‌ی قدیمی پاک، در صف قدیمی می‌ماند
    sent_old = Delivery.objects.create(channel="sms", to="0912", text="x", status=Delivery.Status.SENT, sent_at=old)
    queued_old = Delivery.objects.create(channel="sms", to="0912", text="x", status=Delivery.Status.QUEUED)
    Delivery.objects.filter(pk__in=[sent_old.pk, queued_old.pk]).update(created_at=old)
    # سوابق: قدیمی‌تر از سقف (۷۳۰ روز) پاک، ۴۰۰ روزه می‌ماند
    audit_ancient = AuditLog.objects.create(action=AuditLog.Action.UPDATE, model="x")
    audit_old = AuditLog.objects.create(action=AuditLog.Action.UPDATE, model="x")
    AuditLog.objects.filter(pk=audit_ancient.pk).update(at=now - timedelta(days=800))
    AuditLog.objects.filter(pk=audit_old.pk).update(at=old)
    # چالش ورود و پیوند یک‌کلیکی منقضی/مصرف‌شده پاک، معتبر می‌ماند
    challenge_dead = LoginChallenge.objects.create(user=user, purpose="login", code_hash="x" * 64, expires_at=old, last_sent_at=old, used=True)
    challenge_live = LoginChallenge.objects.create(user=user, purpose="login", code_hash="y" * 64, expires_at=now + timedelta(minutes=5), last_sent_at=now)
    form, version = make_form("scale-form-f")
    process, pversion = make_process(form, version, "scale-process-f")
    task = make_task(process, pversion, user, [user])
    quick_dead = QuickAction.objects.create(task=task, user=user, decision="approve", expires_at=old, token="dead-token-15")
    quick_live = QuickAction.objects.create(task=task, user=user, decision="reject", expires_at=now + timedelta(days=1), token="live-token-15")
    # پیش‌نویس درخواست قدیمی پاک (با فایلش)، پیش‌نویس تازه و درخواست در جریان قدیمی می‌مانند
    draft_file = make_file(user)
    draft_old = Request.objects.create(
        process=process, version=pversion, requester=user, created_by=user, status=Request.Status.DRAFT, data={"docs": [str(draft_file.pk)]}
    )
    draft_fresh = Request.objects.create(process=process, version=pversion, requester=user, created_by=user, status=Request.Status.DRAFT, data={})
    running_old = task.request
    Request.objects.filter(pk=draft_old.pk).update(updated_at=now - timedelta(days=100))
    Request.objects.filter(pk=running_old.pk).update(updated_at=now - timedelta(days=100))

    result = retention_run(now=now)

    assert not Notification.objects.filter(pk=read_old.pk).exists()
    assert Notification.objects.filter(pk__in=[unread_old.pk, read_fresh.pk]).count() == 2
    assert not Delivery.objects.filter(pk=sent_old.pk).exists()
    assert Delivery.objects.filter(pk=queued_old.pk).exists()
    assert not AuditLog.objects.filter(pk=audit_ancient.pk).exists()
    assert AuditLog.objects.filter(pk=audit_old.pk).exists()
    assert not LoginChallenge.objects.filter(pk=challenge_dead.pk).exists()
    assert LoginChallenge.objects.filter(pk=challenge_live.pk).exists()
    assert not QuickAction.objects.filter(pk=quick_dead.pk).exists()
    assert QuickAction.objects.filter(pk=quick_live.pk).exists()
    assert not Request.objects.filter(pk=draft_old.pk).exists()
    assert Request.objects.filter(pk__in=[draft_fresh.pk, running_old.pk]).count() == 2
    assert not StoredFile.objects.filter(pk=draft_file.pk).exists()  # فایل پیش‌نویس حذف‌شده آزاد شد
    assert result["notifications"] == 1 and result["request_drafts"] == 1


# ─── DB-07: ایندکس‌های گمشده‌ی مشخص ───


@pytest.mark.django_db
def test_missing_indexes_exist():
    with connection.cursor() as cursor:
        existing = set()
        for table in ("workflow_request", "workflow_task", "messaging_delivery", "jobs_job", "notifications_notification"):
            existing |= {name for name, index in connection.introspection.get_constraints(cursor, table).items() if index["index"]}
    expected = {
        "request_status_created_idx",
        "request_stuck_scan_idx",
        "task_open_remind_idx",
        "delivery_status_created_idx",
        "job_claim_idx",
        "notification_read_idx",
    }
    assert expected <= existing, expected - existing
