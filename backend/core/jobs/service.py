"""صف کار روی پایگاه داده: گذاشتن در صف، زمان‌بندی دوره‌ای و اجرای یک کار با تلاش دوباره.

مقاومت در برابر مرگ اجراکننده (بسته‌ی ۱۴): شمار تلاش هنگام claim و پیش از اجرا در پایگاه ثبت می‌شود،
هر کار lease اجراکننده دارد که با ضربان تمدید می‌شود و بازیابی فقط کارهای بی‌ضربانِ کهنه را برمی‌گرداند؛
پس کار سمی پس از سقف تلاش failed می‌شود و صف پشت آن نمی‌خوابد و اجراکننده‌ی دوم کار زنده را نمی‌دزدد.
"""

import logging
import threading
import traceback
import uuid
from datetime import timedelta

from django.db import close_old_connections, transaction
from django.db.models import F, Q
from django.utils import timezone

from core.kernel.validators import fa_digits

from .models import Job, ScheduleState
from .registry import TASKS

log = logging.getLogger("nikyar.jobs")

# lease هر اجرا و فاصله‌ی ضربان تمدید آن؛ کار بلند (پشتیبان بزرگ) با ضربان زنده می‌ماند.
LEASE_SECONDS = 120
HEARTBEAT_SECONDS = 30


def enqueue(name: str, *, user=None, run_after=None, **payload) -> Job:
    if name not in TASKS:
        raise KeyError(f"Unknown task: {name}")
    return Job.objects.create(name=name, payload=payload, run_after=run_after or timezone.now(), created_by=user)


def tick(now=None) -> list[Job]:
    """کارهای دوره‌ای سررسیده را در صف می‌گذارد (هر سررسید فقط یک‌بار، حتی با چند اجراکننده).

    claim نوبت و enqueue در یک تراکنش‌اند؛ خرابی میان آن‌ها نوبت را گم نمی‌کند و tick بعدی دوباره تلاش می‌کند.
    """
    now = now or timezone.now()
    queued = []
    for spec in TASKS.values():
        if spec.schedule is None:
            continue
        with transaction.atomic():
            state, _ = ScheduleState.objects.get_or_create(name=spec.name)
            if not spec.schedule.due(now, state.last_run_at):
                continue
            claimed = ScheduleState.objects.filter(name=spec.name, last_run_at=state.last_run_at).update(last_run_at=now)
            if claimed:
                queued.append(enqueue(spec.name, run_after=now))
    return queued


def _claim(now, owner: str) -> Job | None:
    for job_id in Job.objects.filter(status=Job.Status.QUEUED, run_after__lte=now).order_by("run_after", "id").values_list("id", flat=True)[:5]:
        claimed = Job.objects.filter(id=job_id, status=Job.Status.QUEUED).update(
            status=Job.Status.RUNNING,
            started_at=now,
            finished_at=None,
            # تلاش پیش از اجرا و با همان update اتمی ثبت می‌شود؛ مرگ اجراکننده آن را از دست نمی‌دهد.
            attempts=F("attempts") + 1,
            lease_owner=owner,
            lease_expires_at=now + timedelta(seconds=LEASE_SECONDS),
        )
        if claimed:
            return Job.objects.get(id=job_id)
    return None


def _heartbeat(job_id: int, owner: str, stop: threading.Event) -> None:
    while not stop.wait(HEARTBEAT_SECONDS):
        try:
            Job.objects.filter(id=job_id, status=Job.Status.RUNNING, lease_owner=owner).update(
                lease_expires_at=timezone.now() + timedelta(seconds=LEASE_SECONDS)
            )
        except Exception:  # ضربان ناموفق نباید کار را بکشد؛ lease کهنه در بازیابی دیده می‌شود.
            log.exception("Job %s heartbeat failed", job_id)
    close_old_connections()


def run_next(now=None) -> Job | None:
    """یک کار سررسیده را اجرا می‌کند؛ None یعنی صف خالی است یا تعمیرات (بازیابی پشتیبان) در جریان است.

    خطای BaseException کار (مثل SystemExit) هم ثبت و کار طبق سقف تلاش دوباره در صف یا failed می‌شود،
    سپس همان خطا دوباره پرتاب می‌شود تا حلقه‌ی اجراکننده آن را ببیند و لاگ کند، بی آن‌که بمیرد.
    """
    from core.kernel import maintenance

    if maintenance.active():
        return None
    now = now or timezone.now()
    owner = uuid.uuid4().hex
    job = _claim(now, owner)
    if job is None:
        return None
    spec = TASKS.get(job.name)
    stop = threading.Event()
    heartbeat = threading.Thread(target=_heartbeat, args=(job.pk, owner, stop), name=f"nikyar-job-{job.pk}-heartbeat", daemon=True)
    heartbeat.start()
    error: BaseException | None = None
    try:
        if spec is None:
            raise LookupError(f"Task {job.name} is no longer registered.")
        # هر کار تراکنش خودش را مدیریت می‌کند (پشتیبان‌گیری نباید درون تراکنش باز اجرا شود).
        result = spec.func(**job.payload)
        job.status, job.result, job.error = Job.Status.DONE, str(result or "")[:500], ""
    except BaseException as exc:  # noqa: BLE001 — مرگ اجراکننده هم باید مثل خطای کار ثبت شود.
        error = exc
        job.error = traceback.format_exc()[-4000:]
        log.exception("Job %s failed", job)
        if spec and job.attempts < spec.max_attempts:
            # تلاش دوباره با فاصله‌ی بیشتر: ۱، ۲، ۳ دقیقه…
            job.status, job.run_after = Job.Status.QUEUED, timezone.now() + timedelta(minutes=job.attempts)
        else:
            job.status = Job.Status.FAILED
    finally:
        stop.set()
    job.finished_at = timezone.now()
    # فقط صاحب lease نتیجه را می‌نویسد؛ اگر lease کهنه و کار به اجراکننده‌ی دیگری رسیده باشد، نتیجه‌ی او بازنویسی نمی‌شود.
    saved = Job.objects.filter(id=job.pk, status=Job.Status.RUNNING, lease_owner=owner).update(
        status=job.status,
        result=job.result,
        error=job.error,
        run_after=job.run_after,
        finished_at=job.finished_at,
        lease_owner="",
        lease_expires_at=None,
    )
    if saved and job.status == Job.Status.FAILED:
        _alert_failure(job, spec)
    if error is not None and not isinstance(error, Exception):
        raise error
    return job


def _alert_failure(job: Job, spec) -> None:
    """مدیران سامانه از کار ناموفق (مثلاً پشتیبان روزانه‌ی گرفته‌نشده) با اعلان باخبر می‌شوند."""
    from core.accounts.models import users_with_perm
    from core.notifications.service import notify

    notify(
        users_with_perm("jobs.manage"), "jobs.failed", url="/admin/jobs?status=failed", task=spec.title if spec else job.name, attempts=fa_digits(job.attempts)
    )


def recover_interrupted(now=None) -> int:
    """کارهای نیمه‌کاره‌ی اجراکننده‌ی مرده را برمی‌گرداند؛ کار دارای lease زنده دست نمی‌خورد.

    کاری که تلاش‌هایش به سقف رسیده failed می‌شود (کار سمی) تا صف پشت آن نخوابد. ردیف‌های قدیمی بی lease
    فقط وقتی برگردانده می‌شوند که شروعشان کهنه باشد یا اصلاً شروعی ثبت نشده باشد.
    """
    now = now or timezone.now()
    stale = (
        Q(lease_expires_at__isnull=False, lease_expires_at__lte=now)
        | Q(lease_expires_at__isnull=True, started_at__isnull=True)
        | Q(lease_expires_at__isnull=True, started_at__lte=now - timedelta(seconds=LEASE_SECONDS))
    )
    recovered = 0
    for job in Job.objects.filter(status=Job.Status.RUNNING).filter(stale):
        spec = TASKS.get(job.name)
        exhausted = spec is None or job.attempts >= spec.max_attempts
        updated = Job.objects.filter(id=job.pk, status=Job.Status.RUNNING, lease_owner=job.lease_owner).update(
            status=Job.Status.FAILED if exhausted else Job.Status.QUEUED,
            run_after=now,
            finished_at=now if exhausted else job.finished_at,
            error=(job.error or "اجراکننده‌ی کار پیش از پایان آن از کار افتاد و تلاش‌ها تمام شد.") if exhausted else job.error,
            lease_owner="",
            lease_expires_at=None,
        )
        if updated:
            recovered += 1
            if exhausted:
                _alert_failure(job, spec)
    return recovered


def work_once() -> int:
    """یک دور اجراکننده: بازیابی کهنه‌ها، جاروب اعلان و ارسال یتیم، زمان‌بندی و اجرای همه‌ی کارهای سررسیده."""
    from core.kernel import maintenance

    if maintenance.active():
        return 0
    recover_interrupted()
    # جاروب‌ها پیش از اجرا تا اعلان/ارسال گم‌شده در همین دور به صف برسد؛ خطای جاروب صف را نمی‌خواباند.
    try:
        from core.notifications.service import sweep_outbox

        sweep_outbox()
    except Exception:
        log.exception("Notification outbox sweep failed")
    try:
        from core.messaging.service import sweep_orphans

        sweep_orphans()
    except Exception:
        log.exception("Orphan delivery sweep failed")
    tick()
    count = 0
    while run_next():
        count += 1
    return count


def keep_days() -> int:
    """مدت نگه‌داری سابقه‌ی کارهای پایان‌یافته (تنظیمات › سامانه و امنیت)."""
    from core.settings.service import read

    return read("system")["jobs_keep_days"]


def cleanup(now=None) -> int:
    old = Job.objects.filter(finished_at__lt=(now or timezone.now()) - timedelta(days=keep_days())).exclude(status__in=[Job.Status.QUEUED, Job.Status.RUNNING])
    return old.delete()[0]
