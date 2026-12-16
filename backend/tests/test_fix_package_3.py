"""بسته‌ی اصلاحی ۳ — امنیت حساب و فایل + هم‌خانواده‌های ارزان (مدرک: بررسی R2)."""

from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from rest_framework.test import APIClient

from core.accounts.models import Role
from core.audit.models import AuditLog
from core.files.models import StoredFile
from core.forms.models import Form
from core.licensing.models import LicenseState
from core.messaging.models import Delivery
from core.org.models import Assignment, OrgUnit, Position
from core.workflow import quick, service
from tests.test_workflow_routing import form, linear, open_task, org, publish  # noqa: F401

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
PDF = b"%PDF-1.7\n" + b"x" * 64


def upload(client, name, content):
    r = client.post("/api/files/", {"file": SimpleUploadedFile(name, content)}, format="multipart")
    assert r.status_code == 201, r.json()
    return r.json()["id"]


# ─── ۳-الف) تصاحب حساب با users.manage ───


@pytest.mark.django_db
def test_users_manage_cannot_take_over_more_privileged_user(make_user, client_for):
    manager = make_user("usermgr", permissions=["accounts.users.view", "accounts.users.manage"])
    designer = make_user("designer", permissions=["forms.design", "workflow.design"])
    client = client_for(manager)
    r = client.patch(f"/api/auth/users/{designer.pk}/", {"password": "Taken-2026x", "must_change_password": False}, format="json")
    assert r.status_code in (400, 403), r.json()
    designer.refresh_from_db()
    assert designer.check_password("Pass-1234!")
    r = client.patch(f"/api/auth/users/{designer.pk}/", {"is_active": False}, format="json")
    assert r.status_code in (400, 403), r.json()
    designer.refresh_from_db()
    assert designer.is_active


@pytest.mark.django_db
def test_password_reset_of_other_always_forces_change(make_user, client_for):
    manager = make_user("usermgr2", permissions=["accounts.users.view", "accounts.users.manage"])
    clerk = make_user("clerk1")
    r = client_for(manager).patch(f"/api/auth/users/{clerk.pk}/", {"password": "Reset-2026x", "must_change_password": False}, format="json")
    assert r.status_code == 200, r.json()
    clerk.refresh_from_db()
    assert clerk.check_password("Reset-2026x") and clerk.must_change_password


# ─── ۳-ب) دانلود و تصاحب فایل با UUID ───


@pytest.mark.django_db
def test_other_user_cannot_download_or_see_file_info(make_user, client_for):
    owner, other = make_user("owner1"), make_user("other1")
    file_id = upload(client_for(owner), "secret.pdf", PDF)
    client = client_for(other)
    assert client.get(f"/api/files/{file_id}/download/").status_code in (403, 404)
    assert client.get(f"/api/files/info/?ids={file_id}").json() == []
    # خود بارگذارنده مثل قبل
    assert client_for(owner).get(f"/api/files/{file_id}/download/").status_code == 200
    assert len(client_for(owner).get(f"/api/files/info/?ids={file_id}").json()) == 1


@pytest.mark.django_db(transaction=True)
def test_signature_cannot_be_claimed_or_deleted_by_other(make_user, client_for, django_capture_on_commit_callbacks):
    owner, other = make_user("owner2"), make_user("other2")
    signature = upload(client_for(owner), "sign.png", PNG)
    with django_capture_on_commit_callbacks(execute=True):
        r = client_for(owner).patch("/api/auth/session/profile/", {"signature": signature}, format="json")
    assert r.status_code == 200, r.json()
    # دیگری همان فایل را امضای خودش نمی‌کند
    r = client_for(other).patch("/api/auth/session/profile/", {"signature": signature}, format="json")
    assert r.status_code in (400, 403), r.json()
    other.refresh_from_db()
    assert other.signature_id is None
    # و تعویض امضای خودش هم فایل اصل را حذف نمی‌کند
    mine = upload(client_for(other), "mine.png", PNG)
    with django_capture_on_commit_callbacks(execute=True):
        assert client_for(other).patch("/api/auth/session/profile/", {"signature": mine}, format="json").status_code == 200
        second = upload(client_for(other), "mine2.png", PNG)
        assert client_for(other).patch("/api/auth/session/profile/", {"signature": second}, format="json").status_code == 200
    assert StoredFile.objects.filter(pk=signature).exists()
    assert client_for(owner).get(f"/api/files/{signature}/download/").status_code == 200


@pytest.mark.django_db(transaction=True)
def test_private_file_cannot_become_public_logo(make_user, client_for, django_capture_on_commit_callbacks):
    owner = make_user("owner3")
    settings_mgr = make_user("setmgr", permissions=["settings.manage"])
    private = upload(client_for(owner), "private.png", PNG)
    with django_capture_on_commit_callbacks(execute=True):
        r = client_for(settings_mgr).put("/api/settings/org-profile/", {"name": "شرکت", "logo": private}, format="json")
    assert r.status_code in (400, 403), r.json()
    assert APIClient().get(f"/api/files/{private}/download/").status_code in (401, 403, 404)
    assert StoredFile.objects.filter(pk=private).exists()
    # لوگوی واقعی سازمان (بارگذاری خود مدیر تنظیمات) برای ناشناس باز می‌ماند
    logo = upload(client_for(settings_mgr), "logo.png", PNG)
    with django_capture_on_commit_callbacks(execute=True):
        r = client_for(settings_mgr).put("/api/settings/org-profile/", {"name": "شرکت", "logo": logo}, format="json")
    assert r.status_code == 200, r.json()
    assert APIClient().get(f"/api/files/{logo}/download/").status_code == 200


@pytest.mark.django_db(transaction=True)
def test_submission_attachment_visible_to_viewer_not_stranger(make_user, client_for, django_capture_on_commit_callbacks):
    designer = client_for(make_user("designer3", permissions=["forms.design"]))
    definition = {
        "sections": [
            {
                "id": "main",
                "title": "درخواست",
                "columns": 1,
                "fields": [
                    {"id": "title", "type": "text", "label": "عنوان", "required": True},
                    {"id": "docs", "type": "attachment", "label": "پیوست", "props": {"multiple": True, "extensions": ["pdf"]}},
                ],
            }
        ]
    }
    form_row = designer.post("/api/forms/", {"code": "attach-form", "title": "فرم پیوست", "fill_by_everyone": True}, format="json").json()
    draft = form_row["draft_version"]
    assert designer.patch(f"/api/forms/versions/{draft}/", {"definition": definition}, format="json").status_code == 200
    assert designer.post(f"/api/forms/versions/{draft}/publish/").status_code == 200
    viewer_role = Role.objects.create(name="بیننده", permissions=[])
    viewer = make_user("viewer3")
    viewer.roles.add(viewer_role)
    Form.objects.filter(pk=form_row["id"]).update()
    Form.objects.get(pk=form_row["id"]).view_roles.add(viewer_role)

    submitter = make_user("submitter3")
    file_id = upload(client_for(submitter), "doc.pdf", PDF)
    with django_capture_on_commit_callbacks(execute=True):
        r = client_for(submitter).post(
            "/api/forms/submissions/", {"form": form_row["id"], "data": {"title": "خرید", "docs": [file_id]}, "submit": True}, format="json"
        )
    assert r.status_code in (200, 201), r.json()
    assert client_for(viewer).get(f"/api/files/{file_id}/download/").status_code == 200
    stranger = make_user("stranger3")
    assert client_for(stranger).get(f"/api/files/{file_id}/download/").status_code in (403, 404)


# ─── ۳-ج) انتصاب خود با org.manage ───


@pytest.mark.django_db
def test_org_manage_cannot_appoint_self(make_user, client_for):
    manager = make_user("orgmgr", permissions=["org.view", "org.manage"])
    root = OrgUnit.objects.create(name="مدیریت عامل")
    ceo = Position.objects.create(title="مدیرعامل", unit=root, is_manager=True)
    client = client_for(manager)
    today = "1405/01/01"
    r = client.post("/api/org/assignments/", {"user": manager.pk, "position": ceo.pk, "start_date": today}, format="json")
    assert r.status_code in (400, 403), r.json()
    assert not Assignment.objects.filter(user=manager).exists()
    # تلاش ناموفق در سوابق حسابرسی هست
    assert AuditLog.objects.filter(user=manager).exists()
    # انتصاب دیگری مثل قبل کار می‌کند
    other = make_user("clerk3")
    r = client.post("/api/org/assignments/", {"user": other.pk, "position": ceo.pk, "start_date": today}, format="json")
    assert r.status_code == 201, r.json()
    # و تغییر سمت خود هم بسته است
    mine = Assignment.objects.create(user=manager, position=ceo, start_date=timezone.localdate())
    r = client.patch(f"/api/org/assignments/{mine.pk}/", {"is_primary": True}, format="json")
    assert r.status_code in (400, 403), r.json()


# ─── ۳-د) کد پیامکی در سابقه‌ی ارسال‌ها ───


@pytest.mark.django_db
def test_direct_code_masked_in_delivery_history(api, make_user, monkeypatch):
    from core.messaging import providers
    from core.messaging import service as messaging

    monkeypatch.setattr(providers, "send_sms", lambda *a, **k: None)
    user = make_user("smsuser", mobile="09120001122")
    delivery = messaging.send_immediately(user, "کد ورود شما: ۱۲۳۴۵۶", kind="accounts.login_code", pattern="login", values=[("code", "۱۲۳۴۵۶")])
    delivery.refresh_from_db()
    assert "۱۲۳۴۵۶" not in delivery.text and "123456" not in delivery.text
    assert "۱۲۳۴۵۶" not in str(delivery.values)
    # ردیف قدیمی با متن ساده هم در خروجی API پوشیده دیده می‌شود
    Delivery.objects.create(channel="sms", user=user, to=user.mobile, kind="accounts.reset_code", text="کد بازیابی: 654321")
    rows = api.get("/api/messaging/deliveries/").json()["results"]
    assert all("654321" not in row["text"] and "۱۲۳۴۵۶" not in row["text"] for row in rows)


# ─── ۳-ه) اوراکل موبایل در جست‌وجوی کاربر ───


@pytest.mark.django_db
def test_user_lookup_does_not_search_mobile_or_email(make_user, client_for):
    target = make_user("target", first_name="رضا", last_name="احمدی", mobile="09121234567", email="reza@example.com")
    client = client_for(make_user("searcher"))
    assert client.get("/api/auth/user-lookup/?search=09121234567").json() == []
    assert client.get("/api/auth/user-lookup/?search=reza@example.com").json() == []
    # جست‌وجو با نام و نام کاربری مثل قبل
    assert [u["id"] for u in client.get("/api/auth/user-lookup/?search=احمدی").json()] == [target.pk]
    assert [u["id"] for u in client.get("/api/auth/user-lookup/?search=target").json()] == [target.pk]


# ─── ۳-و) سد لایسنس: پیوند سریع و فرایند ماژولی ───


@pytest.fixture
def quick_task(org, form, admin, monkeypatch):  # noqa: F811
    monkeypatch.setattr(quick, "messaging_config", lambda: {"site_url": "http://nikyar.local:8000/"})
    decisions = [{"value": "approve", "label": "تأیید"}]
    process = publish(form, linear(("t1", "بررسی", {"type": "user", "user": org["clerk"].pk}, {"decisions": decisions})), admin)
    return open_task(service.start(process, org["ceo"], {"subject": "میز"}), "t1")


@pytest.mark.django_db
def test_quick_link_blocked_after_license_expiry(quick_task, org):  # noqa: F811
    token = quick.email_links(quick_task, [{"value": "approve", "label": "تأیید"}])(org["clerk"]).split("/quick/")[1].split()[0]
    LicenseState.objects.create()
    LicenseState.objects.update(trial_started_at=timezone.now() - timedelta(days=40))
    # خواندن وضعیت پیوند باز می‌ماند، تصمیم تازه اجرا نمی‌شود
    assert APIClient().get(f"/api/workflow/quick/{token}/").status_code == 200
    r = APIClient().post(f"/api/workflow/quick/{token}/")
    assert r.status_code == 403 and r.json()["code"] == "license_expired", r.json()
    quick_task.refresh_from_db()
    assert quick_task.status == "open"


@pytest.mark.django_db
def test_installed_module_process_blocked_without_module(org, form, admin, monkeypatch):  # noqa: F811
    process = publish(form, linear(("t1", "بررسی", {"type": "user", "user": org["clerk"].pk}, {})), admin)
    process.ready = "hr-mission"
    process.save(update_fields=["ready"])
    monkeypatch.setattr("core.workflow.service.module_enabled", lambda code: code != "hr")
    # در فهرست شروع نیست و شروعش ۴۰۳ با کد ماشینی درست می‌گیرد
    assert process not in service.startable_processes(org["ceo"])
    from core.kernel.api import LicenseBlocked

    with pytest.raises(LicenseBlocked) as exc:
        service.start(process, org["ceo"], {"subject": "مأموریت"})
    assert exc.value.default_code == "module_disabled"


# ─── ۳-ز) AD/LDAP رمزگذاری ───


@pytest.mark.django_db
def test_directory_defaults_to_encryption_and_tls_options(api):
    data = api.get("/api/settings/directory/").json()
    assert data["start_tls"] is True
    assert data["tls_verify"] is True
    assert "ca_file" in data


def test_directory_server_uses_tls_validation():
    import ssl

    from core.accounts import directory

    server = directory.server({"server_url": "ldaps://dc1.example.local:636", "start_tls": False, "tls_verify": True, "ca_file": ""})
    assert server.tls is not None and server.tls.validate == ssl.CERT_REQUIRED
    plain = directory.server({"server_url": "ldap://dc1.example.local", "start_tls": False, "tls_verify": True, "ca_file": ""})
    assert plain.tls is None or plain.tls.validate == ssl.CERT_NONE
