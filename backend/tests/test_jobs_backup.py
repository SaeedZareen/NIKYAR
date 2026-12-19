import json
import uuid
import zipfile
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

from core.accounts.models import Role, User
from core.backup import service as backup
from core.jobs import service as jobs
from core.jobs.models import Job
from core.jobs.registry import TASKS, Daily
from core.kernel.api import BusinessError
from core.lookups.models import LookupItem, LookupList
from modules.hr.models import Employee, EmployeeEvent


def local(hh, mm=0, day=0):
    return timezone.localtime().replace(hour=hh, minute=mm, second=0, microsecond=0) + timedelta(days=day)


class TestDaily:
    def test_due_once_per_day_after_the_time(self):
        d = Daily(lambda: "02:00")
        assert not d.due(local(1, 59), None)
        assert d.due(local(2, 0), None) and d.due(local(9), local(1))
        assert not d.due(local(9), local(2, 0))
        assert d.due(local(2, 0, day=1), local(2, 0))
        assert d.next_run(local(1)) == local(2) and d.next_run(local(3)) == local(2, day=1)
        assert Daily(lambda: None).describe() == "غیرفعال" and d.describe() == "هر روز ساعت ۰۲:۰۰"


@pytest.mark.django_db
class TestJobs:
    def test_retry_then_fail_and_success(self):
        ok = jobs.enqueue("tests.flaky")
        bad = jobs.enqueue("tests.flaky", fail=True)
        assert jobs.run_next().pk == ok.pk
        ok.refresh_from_db()
        assert ok.status == "done" and ok.result == "ok"
        first = jobs.run_next()
        assert first.pk == bad.pk and first.status == "queued" and first.attempts == 1 and "boom" in first.error
        assert jobs.run_next() is None  # تلاش دوباره یک دقیقه بعد
        later = timezone.now() + timedelta(minutes=2)
        assert jobs.run_next(later).status == "failed"

    def test_tick_queues_scheduled_tasks_once(self):
        at = local(4, 30)
        names = {j.name for j in jobs.tick(at)}
        assert {"files.cleanup", "jobs.cleanup", "backup.daily", "workflow.deadlines"} <= names
        # روزانه‌ها فردا؛ «هر ۵ دقیقه» پنج دقیقه بعد دوباره
        assert jobs.tick(at + timedelta(minutes=4)) == []
        assert [j.name for j in jobs.tick(at + timedelta(minutes=5))] == ["workflow.deadlines"]

    def test_recover_interrupted_and_api(self, api, make_user, client_for):
        Job.objects.create(name="tests.flaky", status="running", run_after=timezone.now())
        assert jobs.recover_interrupted() == 1
        tasks = {t["name"]: t for t in api.get("/api/jobs/tasks/").json()}
        assert tasks["backup.daily"]["schedule"] == "هر روز ساعت ۰۲:۰۰" and tasks["tests.flaky"]["schedule"] == ""
        r = api.post("/api/jobs/tasks/files.cleanup/run/")
        assert r.status_code == 202 and r.json()["created_by_name"] == "کاربر admin"
        while jobs.run_next():
            pass
        listed = api.get("/api/jobs/?name=files.cleanup").json()["results"][0]
        assert listed["status"] == "done" and "فایل بی‌استفاده" in listed["result"]
        assert client_for(make_user("clerk")).get("/api/jobs/").status_code == 403


@pytest.mark.django_db(transaction=True, databases=["default", backup.STAGING])
class TestBackup:
    def test_backup_restore_roundtrip(self, api, settings):
        api.put("/api/settings/org-profile/", {"name": "شرکت آزمون"}, format="json")
        media = settings.MEDIA_ROOT / "files"
        media.mkdir(parents=True)
        (media / "a.bin").write_bytes(b"x")
        r = api.post("/api/backups/")
        assert r.status_code == 201
        name = r.json()["name"]
        assert r.json()["kind_label"] == "دستی" and r.json()["org_name"] == "شرکت آزمون"
        with zipfile.ZipFile(settings.DATA_DIR / "backups" / name) as z:
            data = backup.DB_FILE if connection.vendor == "sqlite" else backup.DATA_FILE
            assert {"manifest.json", data, "media/files/a.bin"} <= set(z.namelist())

        User.objects.create(username="after_backup")
        (media / "a.bin").unlink()
        wrong = api.post(f"/api/backups/{name}/restore/", {"confirm": "اشتباه"}, format="json")
        assert wrong.json()["fields"]["confirm"] == "برای تأیید، دقیقاً «شرکت آزمون» را بنویسید."
        r = api.post(f"/api/backups/{name}/restore/", {"confirm": "شرکت آزمون"}, format="json")
        assert r.status_code == 200, r.json()
        assert r.json()["safety"]["kind"] == "pre-restore"
        assert not User.objects.filter(username="after_backup").exists()
        assert (media / "a.bin").exists()
        kinds = sorted(b["kind"] for b in api.get("/api/backups/").json())
        assert kinds == ["manual", "pre-restore"]
        assert api.get(f"/api/backups/{name}/download/").status_code == 200

    def test_rejects_newer_or_broken_upload_and_prunes_daily(self, api, settings):
        broken = SimpleUploadedFile("x.zip", b"not a zip")
        r = api.post("/api/backups/upload-restore/", {"file": broken, "confirm": "بازیابی"}, format="multipart")
        assert "خراب" in r.json()["detail"]

        good = backup.create("manual")
        path = settings.DATA_DIR / "backups" / good.name
        newer = settings.DATA_DIR / "newer.zip"
        with zipfile.ZipFile(path) as src, zipfile.ZipFile(newer, "w") as dst:
            for item in src.namelist():
                data = src.read(item)
                if item == "manifest.json":
                    data = data.replace(b'"accounts": [', b'"accounts": ["9999_future", ')
                dst.writestr(item, data)
        r = api.post("/api/backups/upload-restore/", {"file": SimpleUploadedFile("n.zip", newer.read_bytes()), "confirm": "بازیابی"}, format="multipart")
        assert "نسخه‌ی جدیدتر" in r.json()["detail"]
        assert [b.kind for b in backup.list_backups()] == ["manual"]

        for i in range(3):
            stamp = datetime(2026, 1, 1 + i, 2, 0)
            (settings.DATA_DIR / "backups" / f"nikyar-{stamp:%Y%m%d-%H%M%S}-daily.zip").write_bytes(path.read_bytes())
        assert backup.prune(1) == 2
        assert sorted(b.kind for b in backup.list_backups()) == ["daily", "manual"]
        assert TASKS["backup.daily"].func().endswith("پشتیبان روزانه‌ی قدیمی حذف شد.")

    def test_restore_either_format_on_this_engine(self, api, settings, tmp_path):
        """پشتیبان SQLite (nikyar.db) و پشتیبان مستقل از پایگاه (data.jsonl) روی پایگاه فعلی بازیابی می‌شوند؛ انتقال SQLite به PostgreSQL همین است."""
        User.objects.create(username="in_backup")
        manifest = backup.read_manifest(backup.backup_dir() / backup.create("manual").name)
        jsonl = tmp_path / backup.DATA_FILE
        backup._dump(backup.DEFAULT, jsonl)
        sqlite_file = tmp_path / "copy.db"
        with backup._staging(sqlite_file) as alias:
            call_command("migrate", database=alias, verbosity=0)
            call_command("flush", database=alias, verbosity=0, interactive=False, inhibit_post_migrate=True)
            call_command("loaddata", str(jsonl), database=alias, verbosity=0)

        for fmt, (source, arcname) in {1: (sqlite_file, backup.DB_FILE), 2: (jsonl, backup.DATA_FILE)}.items():
            archive = tmp_path / f"format{fmt}.zip"
            with zipfile.ZipFile(archive, "w") as z:
                z.writestr("manifest.json", json.dumps({**manifest, "format": fmt}))
                z.write(source, arcname)
            User.objects.filter(username="in_backup").delete()
            User.objects.create(username=f"after_{fmt}")
            r = api.post("/api/backups/upload-restore/", {"file": SimpleUploadedFile("b.zip", archive.read_bytes()), "confirm": "بازیابی"}, format="multipart")
            assert r.status_code == 200, r.json()
            assert User.objects.filter(username="in_backup").exists() and not User.objects.filter(username=f"after_{fmt}").exists()
            # کلیدهای اصلی و شمارنده‌ها سالم: ردیف تازه پس از بازیابی ساخته می‌شود
            assert User.objects.create(username=f"new_{fmt}").pk > User.objects.get(username="in_backup").pk

    def _old_jsonl_archive(self, tmp_path, extra_rows=()):
        """پشتیبان jsonl ساختگیِ پیش از accounts.0003/0004: کاربر بدون failed_logins و auth_source."""
        suffix = uuid.uuid4().hex[:8]
        role = Role.objects.create(name=f"نقش قدیمی {suffix}", permissions=["users.view"])
        moment = datetime(2026, 12, 13, 10, 0, tzinfo=UTC)
        user = User.objects.create(username=f"old_backup_user_{suffix}", first_name="قدیمی", last_name="پشتیبان", last_login=moment)
        user.roles.add(role)
        lookup_list = LookupList.objects.create(code=f"old-employment-{suffix}", name="نوع استخدام قدیمی")
        lookup_item = LookupItem.objects.create(list=lookup_list, code="official", title="رسمی")
        employee = Employee.objects.create(
            personnel_code=f"OLD-{suffix}",
            first_name="قدیمی",
            last_name="پشتیبان",
            national_code=f"{int(suffix, 16) % 10**10:010d}",
            gender="male",
            hire_date=date(2020, 3, 20),
            employment_type=lookup_item,
            user=user,
            extra={"note": "json"},
        )
        event = EmployeeEvent.objects.create(employee=employee, kind="leave", start_date=date(2026, 12, 1), days=Decimal("2.50"), hours=Decimal("0.00"))
        EmployeeEvent.objects.filter(pk=event.pk).update(created_at=moment)

        dump = tmp_path / "dump.jsonl"
        backup._dump(backup.DEFAULT, dump)
        keep = {"accounts.role", "accounts.user", "lookups.lookuplist", "lookups.lookupitem", "hr.employee", "hr.employeeevent"}
        rows = []
        for line in dump.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row["model"] not in keep:
                continue
            if row["model"] == "accounts.user":
                for field in ("failed_logins", "locked_until", "password_changed_at", "must_change_password", "auth_source"):
                    row["fields"].pop(field, None)
            rows.append(row)
        rows.extend(extra_rows)
        migrations = backup._applied_migrations()
        migrations["accounts"] = migrations["accounts"][:2]
        assert migrations["accounts"][-1] == "0002_user_signature"
        manifest = {
            "format": 2,
            "engine": "postgresql",
            "version": "0.5.0",
            "created_at": "2026-12-13T10:00:00+03:30",
            "kind": "manual",
            "org_name": "سازمان قدیمی",
            "created_by": "",
            "migrations": migrations,
        }
        archive = tmp_path / "old-backup.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False))
            z.writestr(backup.DATA_FILE, "\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
            z.writestr("media/files/old.bin", b"old-media")
        return archive, user, role, event, moment

    def test_restore_old_jsonl_backup_before_addfield(self, api, settings, tmp_path):
        """پشتیبان PostgreSQL قدیمی‌تر از AddField روی کد امروز بازیابی می‌شود (A2-01)."""
        archive, user, role, event, moment = self._old_jsonl_archive(tmp_path)
        user_pk, role_pk, event_pk = user.pk, role.pk, event.pk
        User.objects.create(username="after_old_backup")

        r = api.post(
            "/api/backups/upload-restore/",
            {"file": SimpleUploadedFile("old.zip", archive.read_bytes()), "confirm": "بازیابی"},
            format="multipart",
        )
        assert r.status_code == 200, r.json()
        assert not User.objects.filter(username="after_old_backup").exists()
        restored = User.objects.get(pk=user_pk)
        assert restored.failed_logins == 0 and restored.auth_source == "local"
        assert [r.pk for r in restored.roles.all()] == [role_pk]
        assert restored.roles.get().permissions == ["users.view"]
        # اصلاحیه‌ی ۱: فیلتر بازه‌ی زمانی روی DateTime بازیابی‌شده و مقدار دقیق Decimal
        assert User.objects.filter(pk=user_pk, last_login__lt=moment + timedelta(seconds=1)).exists()
        assert User.objects.filter(pk=user_pk, last_login__gt=moment - timedelta(seconds=1)).exists()
        restored_event = EmployeeEvent.objects.get(pk=event_pk)
        assert str(restored_event.days) == "2.50"
        assert EmployeeEvent.objects.filter(pk=event_pk, created_at__lt=moment + timedelta(seconds=1)).exists()
        assert Employee.objects.get(personnel_code__startswith="OLD-").extra == {"note": "json"}
        assert (settings.MEDIA_ROOT / "files" / "old.bin").read_bytes() == b"old-media"
        # migrationها به سر خط رسیده‌اند و ردیف تازه ساخته می‌شود
        assert backup._applied_migrations()["accounts"][-1] == "0006_login_challenge_index_and_file_refs"
        assert User.objects.create(username="new_after_old").pk > user_pk

    def test_restore_old_jsonl_unknown_model_or_field_is_clear_error(self, settings, tmp_path):
        User.objects.create(username="keep_me")
        for extra, needle in (
            ({"model": "accounts.ghost", "pk": 1, "fields": {}}, "accounts.ghost"),
            ({"model": "accounts.role", "pk": 999, "fields": {"name": "x", "ghost_field": 1}}, "ghost_field"),
        ):
            archive, *_ = self._old_jsonl_archive(tmp_path, extra_rows=[extra])
            with pytest.raises(BusinessError, match=needle):
                backup.restore(archive, safety=False)
            assert User.objects.filter(username="keep_me").exists()
