"""بسته‌ی اصلاحی ۷: راه‌اندازی سازمان در روز اول — واردات حساب، اتصال پرونده، نقش آماده، سقف لایسنس."""

import io
import json
import time
from datetime import date, timedelta

import jdatetime
import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from openpyxl import Workbook
from rest_framework.test import APIClient

from core.accounts.models import Role, User
from core.licensing import service as licensing
from core.lookups.models import LookupItem
from core.org.models import Assignment, OrgUnit, Position
from core.settings import service as settings_service
from core.setup import service as setup_service
from modules.hr.models import Employee

pytestmark = pytest.mark.django_db
URL = "/api/auth/users/"
HEADERS = ["نام", "نام خانوادگی", "نام کاربری", "موبایل", "سمت سازمانی", "واحد", "نقش", "گذرواژه‌ی موقت", "کد پرسنلی"]
PASSWORD = "Temp-Pass-1405"


def xlsx(rows: list[list], name="users.xlsx") -> SimpleUploadedFile:
    book = Workbook()
    for row in rows:
        book.active.append(row)
    out = io.BytesIO()
    book.save(out)
    return SimpleUploadedFile(name, out.getvalue())


@pytest.fixture
def org(db):
    unit = OrgUnit.objects.create(name="فروش", code="sales")
    position = Position.objects.create(title="کارشناس فروش", unit=unit)
    role = Role.objects.create(name="کارمند", permissions=[])
    return {"unit": unit, "position": position, "role": role}


def employee(code="00001", mobile="09120000001", national="0010350829", **extra):
    kind = LookupItem.objects.get(list__code="employment-type", code="contract")
    return Employee.objects.create(
        personnel_code=code,
        first_name="سارا",
        last_name="محمدی",
        national_code=national,
        gender="female",
        mobile=mobile,
        hire_date=jdatetime.date(jdatetime.date.today().year - 1, 1, 1).togregorian(),
        employment_type=kind,
        **extra,
    )


def run_import(api, rows, commit):
    mapping = api.post(f"{URL}import/inspect/", {"file": xlsx(rows)}, format="multipart").json()["suggested"]
    return api.post(f"{URL}import/", {"file": xlsx(rows), "mapping": json.dumps(mapping), "commit": str(commit).lower()}, format="multipart")


def test_import_inspect_template_and_commit_links_everything(api, org):
    emp = employee()
    rows = [HEADERS, ["سارا", "محمدی", "smohammadi", "09120000001", "کارشناس فروش", "فروش", "کارمند", PASSWORD, "00001"]]
    inspect = api.post(f"{URL}import/inspect/", {"file": xlsx(rows)}, format="multipart")
    assert inspect.status_code == 200, inspect.json()
    assert inspect.json()["row_count"] == 1
    assert inspect.json()["suggested"]["نام کاربری"] == "username"
    template = api.get(f"{URL}import/template/")
    assert template.status_code == 200 and template.content[:2] == b"PK"

    preview = run_import(api, rows, commit=False).json()
    assert preview["counts"] == {"create": 1, "error": 0, "over_capacity": 0} and not preview["committed"]
    assert "پرونده" in preview["rows"][0]["link_note"]
    assert not User.objects.filter(username="smohammadi").exists()

    result = run_import(api, rows, commit=True).json()
    assert result["committed"] and result["counts"]["create"] == 1
    user = User.objects.get(username="smohammadi")
    assert user.must_change_password and user.check_password(PASSWORD)
    assert list(user.roles.values_list("name", flat=True)) == ["کارمند"]
    assignment = Assignment.objects.get(user=user)
    assert assignment.position == org["position"] and assignment.is_primary and assignment.end_date is None
    emp.refresh_from_db()
    assert emp.user == user
    # ورود اول با گذرواژه‌ی موقت و پرچم تغییر اجباری
    client = APIClient()
    client.get("/api/auth/session/")
    login = client.post("/api/auth/session/", {"username": "smohammadi", "password": PASSWORD}, format="json")
    assert login.status_code == 200 and login.json()["must_change_password"] is True
    assert login.json()["profile"]["personnel_code"] == "00001"
    assert login.json()["profile"]["leave_balance"] != ""


def test_import_300_accounts_with_sufficient_license(api, org, monkeypatch):
    monkeypatch.setattr(
        licensing,
        "status",
        lambda: licensing.Status(kind="licensed", expires_on=date.today() + timedelta(days=365), max_users=500, modules=["hr"]),
    )
    kind = LookupItem.objects.get(list__code="employment-type", code="contract")
    hire = jdatetime.date(jdatetime.date.today().year - 1, 1, 1).togregorian()
    Employee.objects.bulk_create(
        Employee(
            personnel_code=f"{i:05d}",
            first_name="کارمند",
            last_name=f"شماره{i}",
            national_code=f"{1000000000 + i}",
            gender="male",
            mobile=f"0912{i:07d}",
            hire_date=hire,
            employment_type=kind,
        )
        for i in range(1, 301)
    )
    rows = [HEADERS] + [[f"کارمند{i}", f"شماره{i}", f"user{i}", f"0912{i:07d}", "کارشناس فروش", "فروش", "کارمند", PASSWORD, f"{i:05d}"] for i in range(1, 301)]
    started = time.monotonic()
    preview = run_import(api, rows, commit=False).json()
    assert preview["counts"] == {"create": 300, "error": 0, "over_capacity": 0}, preview["rows"][:3]
    result = run_import(api, rows, commit=True).json()
    elapsed = time.monotonic() - started
    assert result["counts"]["create"] == 300
    imported = User.objects.filter(username__startswith="user")
    assert imported.count() == 300
    assert Assignment.objects.filter(user__in=imported, position=org["position"]).count() == 300
    assert Employee.objects.filter(user__in=imported).count() == 300
    assert imported.filter(must_change_password=True).count() == 300
    print(f"\n300-account import preview+commit: {elapsed:.2f}s")


def test_import_trial_cap_preview_and_no_silent_partial(api, org):
    # مدیر کل fixture یک کاربر فعال است؛ سقف آزمایشی ۵۰ یعنی ۴۹ جای خالی
    rows = [HEADERS] + [[f"کارمند{i}", "آزمایشی", f"trial{i}", f"0913{i:07d}", "کارشناس فروش", "فروش", "کارمند", PASSWORD, ""] for i in range(1, 61)]
    preview = run_import(api, rows, commit=False).json()
    assert preview["counts"] == {"create": 49, "error": 11, "over_capacity": 11}
    assert preview["license"] == {"max_users": 50, "active_users": 1, "capacity_left": 49}
    over = [r for r in preview["rows"] if r["action"] == "error"]
    assert len(over) == 11 and all("سقف" in " ".join(r["errors"].values()) for r in over)
    assert [r["row"] for r in over] == list(range(51, 62))
    result = run_import(api, rows, commit=True).json()
    assert result["counts"] == preview["counts"]
    assert User.objects.filter(is_active=True).count() == 50


def test_import_duplicates_and_bad_rows_reported_by_row(api, org, make_user):
    make_user("existing", mobile="09120000009")
    rows = [
        HEADERS,
        ["تازه", "درست", "fresh", "09120000010", "کارشناس فروش", "فروش", "کارمند", PASSWORD, ""],
        ["تکراری", "موجود", "existing", "09120000011", "کارشناس فروش", "فروش", "کارمند", PASSWORD, ""],
        ["تکراری", "موبایل", "another", "09120000009", "کارشناس فروش", "فروش", "کارمند", PASSWORD, ""],
        ["تکراری", "فایل", "fresh", "09120000012", "کارشناس فروش", "فروش", "کارمند", PASSWORD, ""],
        ["بد", "نقش", "badrole", "09120000013", "کارشناس فروش", "فروش", "نقش ناموجود", PASSWORD, ""],
        ["بد", "سمت", "badpos", "09120000014", "سمت ناموجود", "فروش", "کارمند", PASSWORD, ""],
        ["بد", "گذرواژه", "badpass", "09120000015", "کارشناس فروش", "فروش", "کارمند", "123", ""],
        ["بد", "پرونده", "badlink", "09120000016", "کارشناس فروش", "فروش", "کارمند", PASSWORD, "99999"],
    ]
    preview = run_import(api, rows, commit=False).json()
    assert preview["counts"]["create"] == 1 and preview["counts"]["error"] == 7
    errors = {r["row"]: " ".join(r.get("errors", {}).values()) for r in preview["rows"]}
    assert "قبلاً" in errors[3] and "موبایل" in errors[4] and "همین فایل" in errors[5]
    assert "نقش" in errors[6] and "سمت" in errors[7] and "گذرواژه" in errors[8] and "پرونده" in errors[9]
    result = run_import(api, rows, commit=True).json()
    assert result["counts"]["create"] == 1
    assert User.objects.filter(username__in=["fresh", "another", "badrole", "badpos", "badpass", "badlink"]).count() == 1


def test_import_permissions_and_granter(client_for, make_user, org):
    rows = [HEADERS, ["سارا", "محمدی", "sara", "09120000001", "کارشناس فروش", "فروش", "کارمند", PASSWORD, ""]]
    assert client_for(make_user("plain")).post(f"{URL}import/inspect/", {"file": xlsx(rows)}, format="multipart").status_code == 403
    hr_role = Role.objects.create(name="کارشناس منابع انسانی", permissions=["hr.view", "hr.manage"])
    importer = make_user("importer", permissions=["accounts.users.manage"])
    rows[1][6] = "کارشناس منابع انسانی"
    preview = run_import(client_for(importer), rows, commit=False).json()
    assert preview["counts"]["error"] == 1
    assert "مجوز" in " ".join(preview["rows"][0]["errors"].values())
    assert hr_role.users.count() == 0


def test_employee_import_auto_links_by_mobile(api, make_user):
    user = make_user("linked-by-mobile", mobile="09120000021")
    headers = ["کد ملی", "نام", "نام خانوادگی", "جنسیت", "تاریخ استخدام", "نوع استخدام", "موبایل"]
    rows = [headers, ["0010350829", "سارا", "محمدی", "زن", "1403/01/15", "قراردادی", "09120000021"]]
    mapping = api.post("/api/hr/employees/import/inspect/", {"file": xlsx(rows)}, format="multipart").json()["suggested"]
    preview = api.post("/api/hr/employees/import/", {"file": xlsx(rows), "mapping": json.dumps(mapping), "commit": "false"}, format="multipart").json()
    assert "حساب" in preview["rows"][0]["link_note"]
    api.post("/api/hr/employees/import/", {"file": xlsx(rows), "mapping": json.dumps(mapping), "commit": "true"}, format="multipart")
    assert Employee.objects.get(national_code="0010350829").user == user


def test_fresh_org_has_ready_roles_and_hr_slot_defaults(settings):
    client = APIClient()
    client.get("/api/setup/")
    payload = {
        "code": setup_service.code(),
        "mode": "org",
        "org_name": "شرکت تازه",
        "fiscal_start_month": "4",
        "work_days": json.dumps([{"day": d, "start": "08:00", "end": "16:00"} for d in range(5)]),
        "first_name": "نسرین",
        "last_name": "راهبر",
        "username": "chief",
        "password": "Strong-Pass-1405",
    }
    r = client.post("/api/setup/", payload, format="multipart")
    assert r.status_code == 200, r.json()
    roles = {role.name: set(role.permissions) for role in Role.objects.all()}
    assert {"کارمند", "مدیر واحد", "کارشناس منابع انسانی", "مدیر منابع انسانی", "مدیر سامانه"} <= set(roles)
    assert roles["کارمند"] == set()
    assert "hr.manage" in roles["کارشناس منابع انسانی"] and "license.manage" not in roles["مدیر سامانه"]
    hr_settings = settings_service.read("hr-roles")
    assert hr_settings["hr_role"] == Role.objects.get(name="کارشناس منابع انسانی").pk
    assert hr_settings["finance_role"] == Role.objects.get(name="امور مالی").pk
    assert hr_settings["ceo_role"] == Role.objects.get(name="مدیرعامل").pk
    # فعال‌سازی مرخصی بدون تنظیم دستی نقش HR کار می‌کند
    from core.workflow import ready

    admin = User.objects.get(username="chief")
    process = ready.install("hr-leave", admin)
    assert process.is_active


def test_ready_roles_idempotent_and_preserve_edits(db):
    from core.accounts.ready_roles import ensure_ready_roles

    ensure_ready_roles()
    role = Role.objects.get(name="مدیر واحد")
    role.permissions = ["org.view"]
    role.save(update_fields=["permissions"])
    ensure_ready_roles()
    role.refresh_from_db()
    assert role.permissions == ["org.view"]
    assert Role.objects.filter(name="مدیر واحد").count() == 1
