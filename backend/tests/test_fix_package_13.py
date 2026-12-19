"""بسته‌ی اصلاحی ۱۳ — اعتماد و حریم‌خصوصی پیش از فروش (مدرک: بررسی عمیق هسته، ۲۰۲۶-۱۲-۱۸).

چهار یافته: هویت اشتباه کارتابل مدیر (تست فرانت‌اند)، بازیابی پشتیبان غیراتمی بی قفل تعمیرات،
دور زدن دسترسی فایل با تایپ شناسه در متن، و داده‌ی حساس کامل در سوابق تغییرات.
"""

import shutil

import pytest
from django.apps import apps as django_apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.utils import timezone

from core.accounts.models import Role, User
from core.audit.models import AuditLog
from core.audit.service import diff, record, snapshot
from core.backup import service as backup
from core.files import service as files
from core.files.access import can_access
from core.files.models import StoredFile
from core.forms.models import Form, FormVersion, Submission
from core.jobs import service as jobs
from core.jobs.models import Job
from core.kernel.api import BusinessError
from core.lookups.models import LookupItem, LookupList
from modules.hr.models import BankAccount, Employee, Insurance

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.7\n" + b"x" * 64
IBAN = "IR062960000000100324200001"
ACCOUNT = "1234567890123"
CARD = "6037991234567890"
NATIONAL = "0012345678"


def upload(client, name, content):
    r = client.post("/api/files/", {"file": SimpleUploadedFile(name, content)}, format="multipart")
    assert r.status_code == 201, r.json()
    return r.json()["id"]


def make_form(code, definition):
    form = Form.objects.create(code=code, title=code, fill_by_everyone=True)
    version = FormVersion.objects.create(form=form, number=1, definition=definition, status=FormVersion.Status.PUBLISHED)
    return form, version


NOTE_FORM = {
    "sections": [
        {
            "id": "main",
            "title": "ثبت",
            "columns": 1,
            "fields": [
                {"id": "note", "type": "text", "label": "یادداشت"},
                {"id": "docs", "type": "attachment", "label": "پیوست", "props": {"multiple": True, "extensions": ["pdf", "png"]}},
            ],
        }
    ]
}


# ─── ۱۳-ج) تایپ شناسه‌ی فایل دیگری در متن، دسترسی نمی‌دهد ───


@pytest.mark.django_db(transaction=True)
def test_typed_file_id_in_own_submission_text_grants_no_access(make_user, client_for, django_capture_on_commit_callbacks):
    victim, attacker = make_user("victim13"), make_user("attacker13")
    signature = upload(client_for(victim), "sign.png", PNG)
    with django_capture_on_commit_callbacks(execute=True):
        assert client_for(victim).patch("/api/auth/session/profile/", {"signature": signature}, format="json").status_code == 200
    stored = StoredFile.objects.get(pk=signature)
    assert not can_access(attacker, stored)

    form, version = make_form("note-form-13", NOTE_FORM)
    # شناسه هم در دل متن و هم به‌تنهایی مقدار کامل فیلد متنی می‌شود؛ هیچ‌کدام ارجاع واقعی نیست.
    for note in (f"شناسه: {signature}", signature):
        Submission.objects.create(form=form, version=version, created_by=attacker, status=Submission.Status.SUBMITTED, data={"note": note, "docs": []})
        assert not can_access(attacker, stored), note
        assert client_for(attacker).get(f"/api/files/{signature}/download/").status_code in (403, 404)
        assert client_for(attacker).get(f"/api/files/info/?ids={signature}").json() == []


@pytest.mark.django_db(transaction=True)
def test_real_attachment_reference_still_grants_viewer_access(make_user, client_for, django_capture_on_commit_callbacks):
    """کنترل منفی: پیوست واقعی در ثبت دیدنی، مثل قبل برای بیننده‌ی فرم باز است."""
    form, version = make_form("attach-form-13", NOTE_FORM)
    viewer_role = Role.objects.create(name="بیننده‌ی ۱۳", permissions=[])
    form.view_roles.add(viewer_role)
    viewer = make_user("viewer13")
    viewer.roles.add(viewer_role)
    submitter = make_user("submitter13")
    file_id = upload(client_for(submitter), "doc.pdf", PDF)
    Submission.objects.create(form=form, version=version, created_by=submitter, status=Submission.Status.SUBMITTED, data={"note": "خرید", "docs": [file_id]})
    stored = StoredFile.objects.get(pk=file_id)
    assert can_access(viewer, stored)
    assert client_for(viewer).get(f"/api/files/{file_id}/download/").status_code == 200
    stranger = make_user("stranger13")
    assert not can_access(stranger, stored)


@pytest.mark.django_db
def test_release_ignores_text_and_audit_mentions_but_keeps_real_reference(make_user):
    owner = make_user("owner13")
    form, version = make_form("release-form-13", NOTE_FORM)
    mentioned = StoredFile.objects.create(
        name="mentioned.pdf", file="files/mentioned.pdf", extension="pdf", size=1, sha256="x" * 64, uploaded_by=owner, uploaded_at=timezone.now(), claimed=True
    )
    Submission.objects.create(form=form, version=version, created_by=owner, status=Submission.Status.SUBMITTED, data={"note": str(mentioned.pk), "docs": []})
    AuditLog.objects.create(action="update", model="hr.employee", changes={"extra": {"label": "تکمیلی", "old": "", "new": str(mentioned.pk)}})
    assert not files.referenced(mentioned.pk)
    files.release(mentioned.pk)
    assert not StoredFile.objects.filter(pk=mentioned.pk).exists()

    attached = StoredFile.objects.create(
        name="attached.pdf", file="files/attached.pdf", extension="pdf", size=1, sha256="y" * 64, uploaded_by=owner, uploaded_at=timezone.now(), claimed=True
    )
    Submission.objects.create(form=form, version=version, created_by=owner, status=Submission.Status.SUBMITTED, data={"note": "", "docs": [str(attached.pk)]})
    assert files.referenced(attached.pk)
    files.release(attached.pk)
    assert StoredFile.objects.filter(pk=attached.pk).exists()


# ─── ۱۳-د) داده‌ی حساس در سوابق تغییرات پوشیده است ───


def make_employee(**extra):
    lst = LookupList.objects.create(code=f"emp-type-{Employee.objects.count()}", name="نوع استخدام")
    item = LookupItem.objects.create(list=lst, code="official", title="رسمی")
    return Employee.objects.create(
        personnel_code=f"P{Employee.objects.count() + 1}",
        first_name="زهرا",
        last_name="موسوی",
        national_code=NATIONAL,
        id_number="1234567890",
        mobile="09121234567",
        gender="female",
        hire_date="2020-01-01",
        employment_type=item,
        **extra,
    )


@pytest.mark.django_db
def test_audit_masks_bank_and_identity_values():
    employee = make_employee()
    bank = BankAccount.objects.create(employee=employee, iban=IBAN, account_number=ACCOUNT, card_number=CARD)
    record(None, AuditLog.Action.CREATE, bank, diff({}, snapshot(bank)))
    record(None, AuditLog.Action.CREATE, employee, diff({}, snapshot(employee)))
    insurance_list = LookupList.objects.create(code="ins-kind-13", name="نوع بیمه")
    insurance_kind = LookupItem.objects.create(list=insurance_list, code="base", title="پایه")
    insurance = Insurance.objects.create(employee=employee, kind=insurance_kind, number="987654321098")
    record(None, AuditLog.Action.CREATE, insurance, diff({}, snapshot(insurance)))

    logs = list(AuditLog.objects.all())
    blob = str([log.changes for log in logs]) + "".join(log.object_repr for log in logs)
    for secret in (IBAN, ACCOUNT, CARD, NATIONAL, "09121234567", "987654321098"):
        assert secret not in blob, secret
    # چهار رقم آخر برای پیگیری تغییر می‌ماند و تغییر بعدی هم ثبت می‌شود.
    bank_log = next(log for log in logs if log.model == "hr.bankaccount")
    assert bank_log.changes["iban"]["new"].endswith(IBAN[-4:])
    assert bank_log.changes["card_number"]["new"].endswith(CARD[-4:])
    bank.iban = "IR110540102680020817909002"
    record(None, AuditLog.Action.UPDATE, bank, diff(snapshot(BankAccount.objects.get(pk=bank.pk)), snapshot(bank)))
    assert AuditLog.objects.filter(model="hr.bankaccount", action="update").exists()


@pytest.mark.django_db
def test_audit_masks_sensitive_values_inside_extra_json():
    employee = make_employee(extra={"salary_iban": IBAN, "note": f"کارت {CARD}"})
    record(None, AuditLog.Action.CREATE, employee, diff({}, snapshot(employee)))
    log = AuditLog.objects.get(model="hr.employee")
    assert IBAN not in str(log.changes) and CARD not in str(log.changes)


@pytest.mark.django_db
def test_past_audit_rows_are_masked_by_migration():
    AuditLog.objects.create(
        action="create",
        model="hr.bankaccount",
        object_repr=IBAN,
        changes={
            "iban": {"label": "شماره‌ی شبا", "old": "", "new": IBAN},
            "account_number": {"label": "شماره‌ی حساب", "old": ACCOUNT, "new": ""},
            "card_number": {"label": "شماره‌ی کارت", "old": "", "new": CARD},
            "extra": {"label": "اطلاعات تکمیلی", "old": "", "new": str({"salary_iban": IBAN})},
        },
    )
    import importlib

    migration = importlib.import_module("core.audit.migrations.0002_mask_sensitive_values")
    migration.mask_past_rows(django_apps, type("SE", (), {"connection": connection})())
    log = AuditLog.objects.get(model="hr.bankaccount")
    blob = str(log.changes) + log.object_repr
    for secret in (IBAN, ACCOUNT, CARD):
        assert secret not in blob, secret
    assert log.changes["iban"]["new"].endswith(IBAN[-4:])


# ─── ۱۳-ب) بازیابی اتمی با قفل تعمیرات ───


@pytest.mark.django_db(transaction=True, databases=["default", backup.STAGING])
class TestRestoreAtomic:
    def _backup_with_media(self, settings):
        media = settings.MEDIA_ROOT / "files"
        media.mkdir(parents=True, exist_ok=True)
        (media / "a.bin").write_bytes(b"backup-media")
        info = backup.create("manual")
        return settings.DATA_DIR / "backups" / info.name, media

    def test_media_copy_failure_leaves_database_and_files_untouched(self, settings, monkeypatch):
        path, media = self._backup_with_media(settings)
        User.objects.create(username="before_restore_only")
        (media / "a.bin").write_bytes(b"current-media")
        (media / "b.bin").write_bytes(b"current-only")

        def boom(*args, **kwargs):
            raise OSError("disk full")

        monkeypatch.setattr(shutil, "copytree", boom)
        with pytest.raises(OSError):
            backup.restore(path)
        # یا کامل قدیم یا کامل تازه: این‌جا کامل قدیم.
        assert User.objects.filter(username="before_restore_only").exists()
        assert (media / "a.bin").read_bytes() == b"current-media"
        assert (media / "b.bin").read_bytes() == b"current-only"

    def test_database_replace_failure_rolls_media_back(self, settings, monkeypatch):
        path, media = self._backup_with_media(settings)
        User.objects.create(username="before_restore_only2")
        (media / "a.bin").write_bytes(b"current-media")
        (media / "b.bin").write_bytes(b"current-only")

        def boom(*args, **kwargs):
            raise RuntimeError("replace failed")

        monkeypatch.setattr(backup, "_replace_main", boom)
        with pytest.raises(RuntimeError):
            backup.restore(path)
        assert User.objects.filter(username="before_restore_only2").exists()
        assert (media / "a.bin").read_bytes() == b"current-media"
        assert (media / "b.bin").read_bytes() == b"current-only"

    def test_successful_restore_swaps_both_and_cleans_old_media(self, settings):
        path, media = self._backup_with_media(settings)
        User.objects.create(username="after_backup13")
        (media / "a.bin").write_bytes(b"current-media")
        (media / "b.bin").write_bytes(b"current-only")
        backup.restore(path)
        assert not User.objects.filter(username="after_backup13").exists()
        assert (media / "a.bin").read_bytes() == b"backup-media"
        assert not (media / "b.bin").exists()
        leftovers = [p.name for p in settings.MEDIA_ROOT.parent.iterdir() if "restore" in p.name or "before" in p.name]
        assert leftovers == []

    def test_maintenance_lock_blocks_writes_worker_and_second_restore(self, settings, api, monkeypatch):
        job = jobs.enqueue("tests.flaky")
        path, _media = self._backup_with_media(settings)
        seen = {}
        original_create = backup.create

        def hooked_create(kind, user=None):
            if kind == "pre-restore" and "write_status" not in seen:
                seen["write_status"] = api.post("/api/backups/").status_code
                seen["job_ran"] = jobs.run_next() is not None
                try:
                    backup.restore(path)
                    seen["second_restore"] = "allowed"
                except BusinessError:
                    seen["second_restore"] = "blocked"
            return original_create(kind, user)

        monkeypatch.setattr(backup, "create", hooked_create)
        backup.restore(path)
        assert seen["write_status"] == 503, seen
        assert seen["job_ran"] is False, seen
        assert seen["second_restore"] == "blocked", seen
        job.refresh_from_db()
        assert job.status == Job.Status.QUEUED
        # پس از پایان بازیابی قفل برداشته شده و نوشتن و کار دوباره راه می‌افتند.
        assert api.post("/api/backups/").status_code == 201
        assert jobs.run_next() is not None
