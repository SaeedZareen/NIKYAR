"""
سایه‌ی ایندکس‌دار «مقدار یکتا» (بسته‌ی اصلاحی ۱۵، DB-01): برای هر ثبت نهایی و هر فیلد یکتای
فرم (در هر نسخه‌ای از تعریف)، چکیده‌ی مقدار در SubmissionUniqueValue نگه داشته می‌شود تا چک
یکتایی زیر قفل ردیف فرم، به‌جای پویش JSON همه‌ی ثبت‌ها، یک پرس‌وجوی ایندکس‌دار باشد.
هم‌سان‌سازی با signal ذخیره‌ی ثبت است؛ داده‌ی موجود با مهاجرت و rebuild_unique_values پر می‌شود.
"""

from __future__ import annotations

import hashlib
import json

from django.db import transaction

from . import engine
from .models import FormVersion, Submission, SubmissionUniqueValue


def value_hash(value) -> str:
    """چکیده‌ی پایدار مقدار JSON؛ عدد صحیح و اعشاریِ هم‌ارزش (۱ و ۱٫۰) یکی شمرده می‌شوند."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    canonical = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def unique_field_ids(definition: dict) -> set[str]:
    try:
        return {f["id"] for f in engine.value_fields(definition or {}) if f.get("unique")}
    except (KeyError, TypeError, AttributeError):
        return set()


def _form_unique_fields(form_id: int) -> set[str]:
    fields: set[str] = set()
    for definition in FormVersion.objects.filter(form_id=form_id).values_list("definition", flat=True):
        fields |= unique_field_ids(definition)
    return fields


def rows_for(submission_id: int, form_id: int, data: dict, fields: set[str]) -> list[SubmissionUniqueValue]:
    return [
        SubmissionUniqueValue(form_id=form_id, submission_id=submission_id, field_id=field_id, value_hash=value_hash(data[field_id]))
        for field_id in sorted(fields)
        if field_id in (data or {})
    ]


def sync(submission: Submission) -> None:
    """سایه‌ی یک ثبت را با داده‌ی فعلی‌اش یکی می‌کند؛ پیش‌نویس سایه ندارد."""
    if submission.status != Submission.Status.SUBMITTED:
        SubmissionUniqueValue.objects.filter(submission_id=submission.pk).delete()
        return
    fields = _form_unique_fields(submission.form_id)
    desired = {(row.field_id, row.value_hash) for row in rows_for(submission.pk, submission.form_id, submission.data, fields)}
    existing = set(SubmissionUniqueValue.objects.filter(submission_id=submission.pk).values_list("field_id", "value_hash"))
    if desired == existing:
        return
    with transaction.atomic():
        SubmissionUniqueValue.objects.filter(submission_id=submission.pk).delete()
        SubmissionUniqueValue.objects.bulk_create(rows_for(submission.pk, submission.form_id, submission.data, fields))


def rebuild() -> int:
    """بازسازی کامل سایه از داده‌ی ثبت‌های نهایی (مهاجرت داده‌ی موجود و داده‌ی bulk)."""
    fields_by_form: dict[int, set[str]] = {}
    for form_id, definition in FormVersion.objects.values_list("form_id", "definition"):
        fields_by_form.setdefault(form_id, set()).update(unique_field_ids(definition))
    rows = []
    submitted = Submission.objects.filter(status=Submission.Status.SUBMITTED).values_list("id", "form_id", "data")
    for submission_id, form_id, data in submitted.iterator(chunk_size=1000):
        rows.extend(rows_for(submission_id, form_id, data, fields_by_form.get(form_id, set())))
    with transaction.atomic():
        SubmissionUniqueValue.objects.all().delete()
        SubmissionUniqueValue.objects.bulk_create(rows, batch_size=1000)
    return len(rows)


def _on_submission_saved(sender, instance, raw=False, update_fields=None, **kwargs):
    if raw:
        return
    if update_fields is not None and not ({"data", "status"} & set(update_fields)):
        return
    sync(instance)


def register() -> None:
    from django.db.models.signals import post_save

    post_save.connect(_on_submission_saved, sender=Submission, dispatch_uid="forms-unique-values")


def backfill(apps, schema_editor) -> None:
    """پر کردن سایه‌ی یکتا از ثبت‌های نهایی موجود هنگام مهاجرت."""
    alias = schema_editor.connection.alias
    FormVersion = apps.get_model("forms", "FormVersion")
    Submission = apps.get_model("forms", "Submission")
    Shadow = apps.get_model("forms", "SubmissionUniqueValue")
    fields_by_form: dict[int, set[str]] = {}
    for form_id, definition in FormVersion.objects.using(alias).values_list("form_id", "definition"):
        fields_by_form.setdefault(form_id, set()).update(unique_field_ids(definition))
    rows = []
    submitted = Submission.objects.using(alias).filter(status="submitted").values_list("id", "form_id", "data")
    for submission_id, form_id, data in submitted.iterator(chunk_size=1000):
        for field_id in sorted(fields_by_form.get(form_id, set())):
            if field_id in (data or {}):
                rows.append(Shadow(form_id=form_id, submission_id=submission_id, field_id=field_id, value_hash=value_hash(data[field_id])))
    Shadow.objects.using(alias).bulk_create(rows, batch_size=1000, ignore_conflicts=True)
