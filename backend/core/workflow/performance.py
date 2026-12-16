"""
گزارش عملکرد گردش کار (4.8) برای مدیران (همان دامنه‌ی «مدیریت درخواست‌ها»).

بازه درخواست‌ها را برمی‌گزیند: درخواست‌هایی که زمان ارسالشان در بازه است، با همه‌ی کارهایشان.
زمان‌ها به **ساعت کاری** (WorkCalendar: برنامه‌ی هفته و تعطیلات) است، همان مبنای مهلت مرحله‌ها:
زمان درخواست از ارسال تا پایان، زمان مرحله از رسیدن کار تا انجام آن.
دیرکرد: کار مهلت‌دار که پس از مهلت انجام شده یا هنوز منتظر است و مهلتش گذشته.

حافظه: فقط ستون‌های لازم خوانده می‌شود و پیمایش جریانی است؛ `state`/`data` درخواست‌ها
(وضعیت کامل موتور و داده‌ی فرم) هرگز خوانده نمی‌شود تا گزارش بازه‌ی بلند سرور تک‌پروسه را نخواباند.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time

from django.contrib.auth import get_user_model
from django.utils import timezone

from core.org.models import Assignment
from core.workcalendar.service import WorkCalendar

from . import manage
from .models import Request, Task

FINISHED = {Request.Status.COMPLETED, Request.Status.REJECTED}
CHUNK = 2000


@dataclass
class _Stats:
    """جمع زمان‌ها و دیرکرد یک گروه (فرایند، مرحله، فرد یا واحد)؛ فقط شمار/جمع/بیشینه نگه داشته می‌شود."""

    done: int = 0
    total_hours: float = 0.0
    max_hours: float | None = None
    open: int = 0
    with_deadline: int = 0
    late: int = 0

    def add_hours(self, hours: float) -> None:
        self.done += 1
        self.total_hours += hours
        self.max_hours = hours if self.max_hours is None else max(self.max_hours, hours)

    def row(self) -> dict:
        return {
            "done": self.done,
            "open": self.open,
            "avg_hours": round(self.total_hours / self.done, 1) if self.done else None,
            "max_hours": round(self.max_hours, 1) if self.max_hours is not None else None,
            "late": self.late,
            "late_percent": round(100 * self.late / self.with_deadline) if self.with_deadline else None,
        }


def _bounds(start: date | None, end: date | None) -> tuple[datetime | None, datetime | None]:
    tz = timezone.get_current_timezone()
    low = datetime.combine(start, time.min, tz) if start else None
    high = datetime.combine(end, time.max, tz) if end else None
    return low, high


def report(user, *, process: int | None = None, start: date | None = None, end: date | None = None) -> dict:
    requests = Request.objects.exclude(status=Request.Status.DRAFT).exclude(submitted_at=None)
    if not manage.manages_all(user):
        requests = requests.filter(process__in=manage.managed_processes(user))
    if process:
        requests = requests.filter(process_id=process)
    low, high = _bounds(start, end)
    if low:
        requests = requests.filter(submitted_at__gte=low)
    if high:
        requests = requests.filter(submitted_at__lte=high)

    calendar = WorkCalendar()
    now = timezone.now()
    status_counts: dict[str, int] = defaultdict(int)
    request_stats = _Stats()
    processes: dict[int, dict] = {}
    rows = requests.values("process_id", "process__title", "status", "submitted_at", "finished_at").iterator(chunk_size=CHUNK)
    for r in rows:
        status_counts[r["status"]] += 1
        row = processes.setdefault(r["process_id"], {"id": r["process_id"], "title": r["process__title"], "requests": 0, "running": 0, "stats": _Stats()})
        row["requests"] += 1
        row["running"] += r["status"] == Request.Status.RUNNING
        if r["status"] in FINISHED and r["finished_at"]:
            hours = calendar.working_hours_between(r["submitted_at"], r["finished_at"])
            request_stats.add_hours(hours)
            row["stats"].add_hours(hours)

    # گیرنده‌های کارهای باز در یک کوئری جریانی (فقط شناسه‌ها)، نه prefetch همه‌ی کارها
    candidates: dict[int, list[int]] = defaultdict(list)
    candidate_rows = (
        Task.candidates.through.objects.filter(task__request__in=requests)
        .exclude(task__status__in=(Task.Status.DONE, Task.Status.CANCELLED))
        .values_list("task_id", "user_id")
        .iterator(chunk_size=CHUNK)
    )
    for task_id, user_id in candidate_rows:
        candidates[task_id].append(user_id)

    total = _Stats()
    by_process: dict[int, _Stats] = defaultdict(_Stats)
    by_step: dict[tuple[int, str], _Stats] = defaultdict(_Stats)
    step_titles: dict[tuple[int, str], tuple[str, str]] = {}
    by_person: dict[int, _Stats] = defaultdict(_Stats)
    owner_ids: set[int] = set()
    # سهم واحدها پس از پیمایش ساخته می‌شود: هر کار برای هر واحدِ صاحبانش یک بار
    task_units: dict[int, tuple[bool, bool, bool, float | None, set[int]]] = {}

    tasks = (
        Task.objects.filter(request__in=requests)
        .exclude(status=Task.Status.CANCELLED)
        .values(
            "id",
            "request__process_id",
            "request__process__title",
            "element",
            "title",
            "status",
            "acted_by_id",
            "created_at",
            "completed_at",
            "due_at",
        )
        .iterator(chunk_size=CHUNK)
    )
    for task in tasks:
        process_id = task["request__process_id"]
        key = (process_id, task["element"])
        step_titles[key] = (task["request__process__title"], task["title"])
        done = task["status"] == Task.Status.DONE
        late = bool(task["due_at"] and (task["completed_at"] if done else now) > task["due_at"])
        hours = calendar.working_hours_between(task["created_at"], task["completed_at"]) if done and task["completed_at"] else None
        if done and task["acted_by_id"]:
            owners = [task["acted_by_id"]]
        elif not done:
            owners = candidates.get(task["id"], [])
        else:
            owners = []
        for stats in (total, by_process[process_id], by_step[key], *(by_person[owner] for owner in owners)):
            if hours is not None:
                stats.add_hours(hours)
            stats.open += not done
            stats.with_deadline += bool(task["due_at"])
            stats.late += late
        if owners:
            owner_ids.update(owners)
            task_units[task["id"]] = (done, bool(task["due_at"]), late, hours, set(owners))

    # نام و واحد افراد یکجا (انتصاب اصلی جاری، همان قاعده‌ی primary_assignment)
    people = {u.pk: str(u) for u in get_user_model().objects.filter(pk__in=owner_ids)}
    unit_of: dict[int, tuple[int, str] | None] = {owner: None for owner in owner_ids}
    assignments = (
        Assignment.objects.current(timezone.localdate())
        .filter(user_id__in=owner_ids)
        .select_related("position__unit")
        .order_by("-is_primary", "-start_date")
        .iterator(chunk_size=CHUNK)
    )
    for assignment in assignments:
        if unit_of[assignment.user_id] is None:
            unit = assignment.position.unit
            unit_of[assignment.user_id] = (unit.pk, unit.name)

    by_unit: dict[int | None, _Stats] = defaultdict(_Stats)
    unit_names: dict[int, str] = {}
    for done, with_deadline, late, hours, owners in task_units.values():
        unit_ids = set()
        for owner in owners:
            unit = unit_of[owner]
            unit_ids.add(unit[0] if unit else None)
            if unit:
                unit_names[unit[0]] = unit[1]
        for unit_id in unit_ids:
            stats = by_unit[unit_id]
            if hours is not None:
                stats.add_hours(hours)
            stats.open += not done
            stats.with_deadline += with_deadline
            stats.late += late

    person_rows = [{"id": pk, "name": people.get(pk, ""), "unit": unit_of[pk][1] if unit_of[pk] else "", **stats.row()} for pk, stats in by_person.items()]

    summary = total.row()
    return {
        "summary": {
            "requests": sum(status_counts.values()),
            "running": status_counts[Request.Status.RUNNING],
            "completed": status_counts[Request.Status.COMPLETED],
            "rejected": status_counts[Request.Status.REJECTED],
            "cancelled": status_counts[Request.Status.CANCELLED],
            "avg_hours": round(request_stats.total_hours / request_stats.done, 1) if request_stats.done else None,
            "max_hours": round(request_stats.max_hours, 1) if request_stats.max_hours is not None else None,
            "tasks": summary["done"] + summary["open"],
            "late": summary["late"],
            "late_percent": summary["late_percent"],
        },
        "processes": sorted(
            (
                {
                    "id": p["id"],
                    "title": p["title"],
                    "requests": p["requests"],
                    "running": p["running"],
                    "avg_hours": round(p["stats"].total_hours / p["stats"].done, 1) if p["stats"].done else None,
                    "max_hours": round(p["stats"].max_hours, 1) if p["stats"].max_hours is not None else None,
                    "late_percent": by_process[p["id"]].row()["late_percent"],
                }
                for p in processes.values()
            ),
            key=lambda r: -r["requests"],
        ),
        # گلوگاه‌ها: مرحله‌های کندتر بالاتر
        "steps": sorted(
            ({"key": f"{k[0]}:{k[1]}", "process": step_titles[k][0], "title": step_titles[k][1], **s.row()} for k, s in by_step.items()),
            key=lambda r: -(r["avg_hours"] or 0),
        ),
        "people": sorted(person_rows, key=lambda r: -(r["done"] + r["open"])),
        "units": sorted(
            ({"id": pk, "name": unit_names.get(pk, "بدون واحد"), **s.row()} for pk, s in by_unit.items()),
            key=lambda r: -(r["done"] + r["open"]),
        ),
        "process_options": [{"id": p.pk, "title": p.title} for p in manage.managed_processes(user).order_by("title")],
    }
