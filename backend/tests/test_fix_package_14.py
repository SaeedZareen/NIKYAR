"""بسته‌ی اصلاحی ۱۴ — صف کار و اعلان: مرگ اجراکننده، lease، پنجره‌های گم‌شدن/تکرار (P2-۳ و P2-۴ بررسی هسته)."""

import threading
import time
from datetime import timedelta

import pytest
from django.db import transaction
from django.utils import timezone

from core.jobs import service as jobs
from core.jobs import worker
from core.jobs.models import Job, ScheduleState
from core.jobs.registry import task
from core.messaging import providers
from core.messaging import service as messaging
from core.messaging.models import Delivery
from core.notifications import service as notifications
from core.notifications.models import Notification
from core.notifications.service import notify

MESSAGING = {
    "sms_provider": "kavenegar",
    "sms_api_key": "SECRET-API-KEY",
    "sms_sender": "10008663",
    "email_enabled": True,
    "smtp_host": "smtp.example.ir",
    "smtp_port": 587,
    "smtp_security": "starttls",
    "smtp_username": "noreply@example.ir",
    "smtp_password": "mail-pass",
    "from_email": "noreply@example.ir",
    "site_url": "http://192.168.1.20:8000",
}

STOP = threading.Event()
SEEN = {}


@task("tests.poison", "کار کشنده‌ی اجراکننده", max_attempts=2)
def poison(stop_loop: bool = False) -> str:
    if stop_loop:
        STOP.set()
    raise SystemExit("worker died")


@task("tests.lease_probe", "سنجش lease هنگام اجرا", max_attempts=2)
def lease_probe(sleep_seconds: float = 0) -> str:
    if sleep_seconds:
        time.sleep(sleep_seconds)
    job = Job.objects.get(name="tests.lease_probe", status="running")
    SEEN["attempts"] = job.attempts
    SEEN["lease_alive"] = job.lease_expires_at is not None and job.lease_expires_at > timezone.now()
    return "ok"


def local(hh, mm=0):
    return timezone.localtime().replace(hour=hh, minute=mm, second=0, microsecond=0)


@pytest.fixture
def no_tick(monkeypatch):
    monkeypatch.setattr(jobs, "tick", lambda now=None: [])


@pytest.fixture
def fake_delivery(tmp_path, monkeypatch):
    monkeypatch.setenv("NIKYAR_FAKE_DELIVERY", str(tmp_path / "outbox"))


@pytest.mark.django_db
class TestPoisonJob:
    def test_attempt_is_saved_before_execution_and_poison_job_eventually_fails(self):
        bad = jobs.enqueue("tests.poison")
        with pytest.raises(SystemExit):
            jobs.run_next()
        bad.refresh_from_db()
        # تلاش پیش از اجرا ذخیره شده؛ مرگ اجراکننده آن را صفر نمی‌کند و کار دوباره در صف است.
        assert bad.attempts == 1 and bad.status == "queued"
        bad.run_after = timezone.now()
        bad.save(update_fields=["run_after"])
        with pytest.raises(SystemExit):
            jobs.run_next()
        bad.refresh_from_db()
        assert bad.attempts == 2 and bad.status == "failed"
        # صف پشت کار سمی نمی‌خوابد: کار سالم بعدی اجرا می‌شود.
        ok = jobs.enqueue("tests.flaky")
        assert jobs.run_next().pk == ok.pk
        ok.refresh_from_db()
        assert ok.status == "done" and ok.attempts == 1

    def test_worker_loop_survives_system_exit_from_a_task(self, no_tick, monkeypatch):
        # در تولید اجراکننده اتصال خودش را دارد؛ بستن اتصال‌های قدیمی اتصال آزمون را می‌بندد.
        monkeypatch.setattr(worker, "close_old_connections", lambda: None)
        monkeypatch.setattr(worker, "INTERVAL_SECONDS", 0.1)
        STOP.clear()
        jobs.enqueue("tests.poison", stop_loop=True)
        worker.loop(STOP)  # نباید با SystemExit کار بمیرد؛ با رویداد توقف برمی‌گردد.
        job = Job.objects.get(name="tests.poison")
        assert job.attempts == 1 and job.status == "queued"

    def test_attempt_and_lease_are_visible_during_execution(self):
        SEEN.clear()
        job = jobs.enqueue("tests.lease_probe")
        assert jobs.run_next().status == "done"
        assert SEEN == {"attempts": 1, "lease_alive": True}
        job.refresh_from_db()
        assert job.attempts == 1


@pytest.mark.django_db(transaction=True)
def test_heartbeat_extends_lease_during_long_job(monkeypatch):
    monkeypatch.setattr(jobs, "LEASE_SECONDS", 2, raising=False)
    monkeypatch.setattr(jobs, "HEARTBEAT_SECONDS", 0.5, raising=False)
    SEEN.clear()
    jobs.enqueue("tests.lease_probe", sleep_seconds=2.6)
    assert jobs.run_next().status == "done"
    # با lease دوسانیه‌ای و اجرای ۲٫۶ ثانیه‌ای، ضربان باید lease را زنده نگه داشته باشد.
    assert SEEN == {"attempts": 1, "lease_alive": True}


@pytest.mark.django_db
class TestLeaseRecovery:
    def test_recovery_respects_live_lease_and_fails_exhausted_stale_job(self):
        now = timezone.now()
        job = Job.objects.create(name="tests.flaky", status="running", attempts=1, run_after=now, started_at=now, lease_expires_at=now + timedelta(minutes=5))
        # اجراکننده‌ی دوم کار زنده‌ی اولی را نمی‌دزدد.
        assert jobs.recover_interrupted() == 0
        job.refresh_from_db()
        assert job.status == "running"
        # lease کهنه یعنی اجراکننده مرده است: کار با همان شمار تلاش به صف برمی‌گردد.
        Job.objects.filter(pk=job.pk).update(lease_expires_at=now - timedelta(seconds=1))
        assert jobs.recover_interrupted() == 1
        job.refresh_from_db()
        assert job.status == "queued" and job.attempts == 1
        # کار سمی که تلاش‌هایش تمام شده دیگر برنمی‌گردد؛ failed می‌شود تا صف آزاد شود.
        Job.objects.filter(pk=job.pk).update(status="running", attempts=2, lease_expires_at=now - timedelta(seconds=1))
        assert jobs.recover_interrupted() == 1
        job.refresh_from_db()
        assert job.status == "failed"


@pytest.mark.django_db
class TestAtomicEnqueue:
    def test_tick_claim_and_enqueue_are_atomic(self, monkeypatch):
        def boom(*args, **kwargs):
            raise RuntimeError("crash between claim and enqueue")

        monkeypatch.setattr(jobs, "enqueue", boom)
        with pytest.raises(RuntimeError):
            jobs.tick(local(4, 30))
        # نوبت دوره‌ای گم نشده است: claim هم برگشته و tick بعدی همان نوبت را در صف می‌گذارد.
        assert not ScheduleState.objects.filter(last_run_at__isnull=False).exists()
        assert Job.objects.count() == 0
        monkeypatch.undo()
        assert jobs.tick(local(4, 30))

    def test_delivery_and_enqueue_are_atomic(self, api, make_user, monkeypatch):
        api.put("/api/settings/messaging/", MESSAGING, format="json")
        user = make_user("orphan", mobile="09121112233")

        def boom(*args, **kwargs):
            raise RuntimeError("crash between delivery and enqueue")

        monkeypatch.setattr(messaging, "enqueue", boom)
        with pytest.raises(RuntimeError):
            messaging.queue("sms", user, "سلام", kind="accounts.password_changed")
        assert Delivery.objects.count() == 0
        monkeypatch.undo()
        delivery = messaging.queue("sms", user, "سلام", kind="accounts.password_changed")
        assert Job.objects.filter(name="messaging.send", payload__delivery_id=delivery.pk).exists()


@pytest.mark.django_db
class TestOrphanSweep:
    def _delivery(self, user, *, kind="accounts.password_changed", age_minutes=10):
        delivery = Delivery.objects.create(channel="sms", user=user, to="09121112233", kind=kind, text="سلام")
        Delivery.objects.filter(pk=delivery.pk).update(created_at=timezone.now() - timedelta(minutes=age_minutes))
        return delivery

    def test_orphan_queued_delivery_is_swept_and_sent_once(self, api, make_user, monkeypatch, no_tick):
        api.put("/api/settings/messaging/", MESSAGING, format="json")
        sent = []
        monkeypatch.setattr(providers, "send_sms", lambda *a, **k: sent.append(a))
        delivery = self._delivery(make_user("swept", mobile="09121112233"))
        jobs.work_once()
        delivery.refresh_from_db()
        assert delivery.status == "sent" and len(sent) == 1
        jobs.work_once()
        assert len(sent) == 1

    def test_fresh_and_direct_deliveries_are_not_swept(self, api, make_user, monkeypatch, no_tick):
        api.put("/api/settings/messaging/", MESSAGING, format="json")
        sent = []
        monkeypatch.setattr(providers, "send_sms", lambda *a, **k: sent.append(a))
        user = make_user("fresh", mobile="09121112233")
        fresh = self._delivery(user, age_minutes=0)
        # ارسال direct متن پوشیده دارد و هرگز نباید از جاروب فرستاده شود.
        direct = self._delivery(user, kind="accounts.login_code")
        jobs.work_once()
        fresh.refresh_from_db()
        direct.refresh_from_db()
        assert fresh.status == direct.status == "queued" and sent == []


@pytest.mark.django_db
class TestSendIdempotency:
    def test_already_sent_delivery_is_not_sent_again(self, api, make_user, monkeypatch):
        api.put("/api/settings/messaging/", MESSAGING, format="json")
        sent = []
        monkeypatch.setattr(providers, "send_sms", lambda *a, **k: sent.append(a))
        delivery = Delivery.objects.create(
            channel="sms",
            user=make_user("twice", mobile="09121112233"),
            to="09121112233",
            kind="accounts.password_changed",
            text="سلام",
            status="sent",
            attempts=1,
            sent_at=timezone.now(),
        )
        jobs.enqueue("messaging.send", delivery_id=delivery.pk)
        assert jobs.run_next().status == "done"
        assert sent == []

    def test_delivery_claimed_by_another_sender_is_not_sent_twice(self, api, make_user, monkeypatch):
        api.put("/api/settings/messaging/", MESSAGING, format="json")
        sent = []
        monkeypatch.setattr(providers, "send_sms", lambda *a, **k: sent.append(a))
        delivery = Delivery.objects.create(
            channel="sms", user=make_user("claimed", mobile="09121112233"), to="09121112233", kind="accounts.password_changed", text="سلام"
        )
        Delivery.objects.filter(pk=delivery.pk).update(claimed_at=timezone.now())
        jobs.enqueue("messaging.send", delivery_id=delivery.pk)
        jobs.run_next()
        delivery.refresh_from_db()
        assert sent == [] and delivery.status == "queued"


@pytest.mark.django_db
class TestNotificationOutbox:
    def _user(self, make_user):
        return make_user("notify-me", email="notify@example.ir")

    def test_broken_email_extra_does_not_throw_after_commit(self, api, make_user, django_capture_on_commit_callbacks):
        api.put("/api/settings/messaging/", MESSAGING, format="json")
        user = self._user(make_user)

        def boom(_user):
            raise RuntimeError("broken extra")

        with django_capture_on_commit_callbacks(execute=True):
            notify([user], "accounts.password_changed", when="امروز", email_extra=boom)
        assert Notification.objects.filter(user=user).count() == 1
        assert Delivery.objects.filter(user=user, channel="email").count() == 1

    def test_death_between_commit_and_on_commit_is_recovered_by_sweep(self, api, make_user, django_capture_on_commit_callbacks, no_tick, fake_delivery):
        api.put("/api/settings/messaging/", MESSAGING, format="json")
        user = self._user(make_user)
        with django_capture_on_commit_callbacks(execute=False):
            notify([user], "accounts.password_changed", when="امروز")
        # مرگ فرایند پیش از on_commit: callback هرگز اجرا نمی‌شود، ولی اعلان نباید گم شود.
        assert Notification.objects.count() == 0
        jobs.work_once()
        assert Notification.objects.filter(user=user).count() == 1
        assert Delivery.objects.filter(user=user, channel="email").count() == 1
        jobs.work_once()
        assert Notification.objects.filter(user=user).count() == 1
        assert Delivery.objects.filter(user=user, channel="email").count() == 1

    def test_materialize_failure_leaves_outbox_for_retry_without_throwing(
        self, api, make_user, django_capture_on_commit_callbacks, monkeypatch, no_tick, fake_delivery
    ):
        api.put("/api/settings/messaging/", MESSAGING, format="json")
        user = self._user(make_user)

        def boom(*args, **kwargs):
            raise RuntimeError("queue unavailable")

        monkeypatch.setattr(notifications, "queue", boom)
        with django_capture_on_commit_callbacks(execute=True):
            notify([user], "accounts.password_changed", when="امروز")
        # خطا بعد از commit به فراخواننده نمی‌رسد و چیزی نیمه‌کاره نمانده است.
        assert Notification.objects.count() == 0 and Delivery.objects.count() == 0
        monkeypatch.undo()
        jobs.work_once()
        assert Notification.objects.filter(user=user).count() == 1
        assert Delivery.objects.filter(user=user, channel="email").count() == 1

    def test_rolled_back_business_leaves_no_notification(self, api, make_user, no_tick, fake_delivery):
        api.put("/api/settings/messaging/", MESSAGING, format="json")
        user = self._user(make_user)
        with pytest.raises(RuntimeError), transaction.atomic():
            notify([user], "accounts.password_changed", when="امروز")
            raise RuntimeError("business rollback")
        jobs.work_once()
        assert Notification.objects.count() == 0 and Delivery.objects.count() == 0

    def test_fast_path_and_sweep_materialize_exactly_once(self, api, make_user, django_capture_on_commit_callbacks, no_tick, fake_delivery):
        api.put("/api/settings/messaging/", MESSAGING, format="json")
        user = self._user(make_user)
        with django_capture_on_commit_callbacks(execute=True):
            notify([user], "accounts.password_changed", when="امروز")
        jobs.work_once()
        assert Notification.objects.filter(user=user).count() == 1
        assert Delivery.objects.filter(user=user, channel="email").count() == 1
