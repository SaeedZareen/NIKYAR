"""بسته‌ی اصلاحی ۱۶ — قرارداد ماژول بعدی (مدرک: P2-۵ و P2-۶ بک‌اند بررسی عمیق هسته، ۲۰۲۶-۱۲-۱۸).

مجوز پیش‌فرض بسته، system check راه‌اندازی رجیستری/مجوز/ارجاع، مرز هسته/ماژول در دسترسی
فایل از راه نقطه‌ی اتصال رجیستری، و کشف خودکار ماژول از پوشه‌ی modules.
"""

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.conf import settings
from django.utils import timezone

from core.files.access import can_access
from core.files.models import FileReference, StoredFile
from core.kernel.api import HasPerm
from core.kernel.registry import ModuleSpec, ReadyRole, SettingsSection
from core.lookups.models import LookupItem, LookupList
from modules.hr.models import Document, Employee


class _View:
    def __init__(self, perms=None, action="destroy"):
        if perms is not None:
            self.perms = perms
        self.action = action


def _request(user, method="DELETE"):
    return SimpleNamespace(user=user, method=method)


@pytest.fixture
def no_license_gate(monkeypatch):
    monkeypatch.setattr(HasPerm, "_check_license", staticmethod(lambda request, view: None))


@pytest.mark.django_db
def test_unmapped_action_and_missing_perms_are_denied(make_user, no_license_gate):
    """عمل جاافتاده در perms ماژول بعدی برای هر کاربر واردشده باز نمی‌شود."""
    user = make_user("plain16")
    perm = HasPerm()
    assert perm.has_permission(_request(user), _View(perms={"list": "hr.view"})) is False
    assert perm.has_permission(_request(user), _View(perms=None)) is False
    assert perm.has_permission(_request(user), _View(perms={})) is False


@pytest.mark.django_db
def test_explicit_none_and_mapped_permission_still_work(make_user, no_license_gate):
    """کنترل منفی: None صریح یعنی هر واردشده و کد نگاشت‌شده همان معنای قبلی را دارد."""
    plain = make_user("plain16b")
    viewer = make_user("viewer16", permissions=("hr.view",))
    perm = HasPerm()
    assert perm.has_permission(_request(plain, "GET"), _View(perms={"*": None}, action="list")) is True
    assert perm.has_permission(_request(viewer, "GET"), _View(perms={"list": "hr.view"}, action="list")) is True
    assert perm.has_permission(_request(plain, "GET"), _View(perms={"list": "hr.view"}, action="list")) is False


@pytest.mark.django_db
def test_unknown_permission_code_fails_closed_not_500(make_user, no_license_gate):
    user = make_user("plain16c")
    assert HasPerm().has_permission(_request(user), _View(perms={"destroy": "warehouse.destroy"})) is False


def test_system_check_reports_duplicate_unknown_and_broken_registry():
    """ماژول اسکلتی با کد تکراری، مجوز ناشناخته و ارجاع رشته‌ای خراب در راه‌اندازی خطا می‌گیرد."""
    from core.kernel.checks import check_module_contract

    skeleton = SimpleNamespace(
        label="warehouse",
        name="modules.warehouse",
        nikyar_module=ModuleSpec(code="warehouse", title="انبار"),
        nikyar_permissions={"warehouse.view": "مشاهده‌ی انبار", "hr.view": "تکراری"},
        nikyar_settings=[SettingsSection(code="system", title="تکراری", serializer="modules.warehouse.missing.Serializer")],
        nikyar_ready_roles=[ReadyRole(name="انباردار", description="", permissions=("warehouse.missing",))],
        nikyar_user_linkers=["modules.warehouse.missing.link"],
    )
    existing = SimpleNamespace(
        label="hr",
        name="modules.hr",
        nikyar_module=ModuleSpec(code="hr", title="پرسنلی"),
        nikyar_permissions={"hr.view": "دیدن پرونده‌ها"},
        nikyar_settings=[SettingsSection(code="system", title="سامانه")],
    )
    errors = check_module_contract(configs=[existing, skeleton], views=[])
    text = "\n".join(str(e) for e in errors)
    assert "hr.view" in text  # کد مجوز تکراری
    assert "system" in text  # کد بخش تنظیمات تکراری
    assert "warehouse.missing" in text  # مجوز ناشناخته‌ی نقش آماده
    assert "modules.warehouse.missing" in text  # ارجاع رشته‌ای خراب


def test_system_check_reports_unmapped_and_unknown_view_permission():
    from rest_framework.views import APIView

    from core.kernel.checks import check_module_contract

    class WarehouseView(APIView):
        permission_classes = [HasPerm]
        perms = {"list": "warehouse.view", "create": "warehouse.missing"}

    errors = check_module_contract(configs=[], views=[(WarehouseView, {"list", "create", "destroy"})])
    text = "\n".join(str(e) for e in errors)
    assert "destroy" in text
    assert "warehouse.missing" in text


@pytest.mark.django_db
def test_real_registry_and_views_pass_system_check():
    """کنترل منفی: رجیستری و نماهای واقعی امروز، از جمله HR، بی‌خطا از چک می‌گذرند."""
    from core.kernel.checks import check_module_contract

    assert check_module_contract() == []


def test_core_and_config_never_import_modules():
    """مرز هسته/ماژول: هیچ import واقعی از modules در core و config نیست."""
    backend = Path(settings.BASE_DIR)
    offenders = []
    for root in (backend / "core", backend / "config"):
        for path in root.rglob("*.py"):
            if "migrations" in path.parts:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    names = [node.module]
                offenders.extend(f"{path.relative_to(backend)}:{node.lineno}:{name}" for name in names if name == "modules" or name.startswith("modules."))
    assert offenders == []


def test_module_discovery_finds_packages_without_manual_settings_edit(tmp_path):
    """پوشه‌ی ماژول تازه با apps.py خودکار کشف می‌شود؛ پوشه‌ی ناقص و زیرخط‌دار نه."""
    from config.modules import discover_modules

    for name in ("warehouse", "hr"):
        pkg = tmp_path / "modules" / name
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "apps.py").write_text("", encoding="utf-8")
    incomplete = tmp_path / "modules" / "draft"
    incomplete.mkdir(parents=True)
    (incomplete / "__init__.py").write_text("", encoding="utf-8")
    hidden = tmp_path / "modules" / "_scratch"
    hidden.mkdir(parents=True)
    (hidden / "__init__.py").write_text("", encoding="utf-8")
    (hidden / "apps.py").write_text("", encoding="utf-8")

    assert discover_modules(tmp_path) == ["modules.hr", "modules.warehouse"]
    # ماژول موجود هم از همین کشف آمده است، نه از ویرایش دستی فهرست برنامه‌ها.
    assert "modules.hr" in settings.INSTALLED_APPS
    settings_text = (Path(settings.BASE_DIR) / "config" / "settings.py").read_text(encoding="utf-8")
    assert '"modules.hr"' not in settings_text
    urls_text = (Path(settings.BASE_DIR) / "config" / "urls.py").read_text(encoding="utf-8")
    assert "modules.hr.urls" not in urls_text
    # enum ماژول از اعلام خودش آمده است، نه از تنظیمات هسته.
    assert settings.SPECTACULAR_SETTINGS["ENUM_NAME_OVERRIDES"]["EmployeeStatusEnum"] == "modules.hr.models.Employee.Status"


@pytest.mark.django_db
def test_hr_file_access_still_works_through_registry_extension(make_user):
    """کنترل منفی مرز تازه: عکس و سند پرونده برای بیننده‌ی HR باز و برای غریبه بسته می‌ماند."""
    uploader = make_user("uploader16")
    viewer = make_user("hrviewer16", permissions=("hr.view",))
    stranger = make_user("stranger16")
    photo = StoredFile.objects.create(
        name="photo.png",
        file="files/photo16.png",
        extension="png",
        size=1,
        sha256="p" * 64,
        uploaded_by=uploader,
        uploaded_at=timezone.now(),
        claimed=True,
    )
    doc_file = StoredFile.objects.create(
        name="doc.pdf",
        file="files/doc16.pdf",
        extension="pdf",
        size=1,
        sha256="d" * 64,
        uploaded_by=uploader,
        uploaded_at=timezone.now(),
        claimed=True,
    )
    lst = LookupList.objects.create(code="emp-type-16", name="نوع استخدام")
    item = LookupItem.objects.create(list=lst, code="official", title="رسمی")
    employee = Employee.objects.create(
        personnel_code="16-1",
        first_name="کارمند",
        last_name="آزمون",
        national_code="0012345678",
        gender="male",
        hire_date=timezone.localdate(),
        employment_type=item,
        photo=photo,
    )
    kind_list = LookupList.objects.create(code="doc-kind-16", name="نوع سند")
    kind = LookupItem.objects.create(list=kind_list, code="id-card", title="کارت ملی")
    Document.objects.create(employee=employee, kind=kind, file=doc_file)

    assert can_access(viewer, photo)
    assert can_access(viewer, doc_file)
    assert not can_access(stranger, photo)
    assert not can_access(stranger, doc_file)
    # ارجاع واقعی بسته‌ی ۱۵ برای هر دو فایل ثبت شده است.
    assert FileReference.objects.filter(file=photo).exists()
    assert FileReference.objects.filter(file=doc_file).exists()
