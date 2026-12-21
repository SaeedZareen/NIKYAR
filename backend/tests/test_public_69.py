"""6.9: پیگیری عمومی درخواست و اصالت سند با QR — معیارهای پذیرش هفت‌گانه‌ی گزارش طراحی.

کد پیگیری و نشانه‌ی اصالت جدا و هر دو پیش‌فرض خاموش‌اند؛ در پایگاه فقط هش می‌ماند و
پاسخ کد ناموجود/منقضی/باطل/خاموش یکسان است.
"""

import hashlib
import re
from datetime import timedelta

import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from core.forms.models import Form, FormVersion, Submission
from core.settings.models import SettingsValue
from core.workflow.models import Request
from tests.test_workflow_routing import form, linear, org, publish  # noqa: F401

TRACK = "/api/public/track/"
VERIFY = "/api/public/verify/"
DOCUMENT = "/api/public/document/"
CODE_RE = re.compile(r"^[0-9A-HJKMNP-TV-Z]{4}(-[0-9A-HJKMNP-TV-Z]{4}){4}$")


@pytest.fixture
def people(org):  # noqa: F811
    return org


@pytest.fixture
def process(form, admin, people):  # noqa: F811
    p = publish(form, linear(("review", "بررسی مدیر", {"type": "user", "user": people["fin_mgr"].pk}, {})), admin, public_tracking=True)
    p.number_pattern = "ت-{seq:3}"
    p.save(update_fields=["number_pattern"])
    from core.workflow.service import sync_numbering

    sync_numbering(p)
    return p


def submit(client, process, data=None):
    r = client.post(
        "/api/workflow/requests/",
        {"process": process.pk, "data": data or {"subject": "لپ‌تاپ محرمانه", "amount": 123456}, "submit": True},
        format="json",
    )
    assert r.status_code == 201, r.content
    return r.json()


def set_settings(section, **values):
    row, _ = SettingsValue.objects.get_or_create(section=section)
    row.values = {**row.values, **values}
    row.save()


@pytest.fixture
def submitted(process, people, client_for):
    body = submit(client_for(people["clerk"]), process)
    return body, Request.objects.get(pk=body["id"])


def anon_track(code, ip="203.0.113.1"):
    return APIClient().post(TRACK, {"code": code}, format="json", REMOTE_ADDR=ip)


# معیار ۱ و ۴: صدور هنگام ارسال (نه پیش‌نویس)، صفحه فقط وضعیت کلی، پاسخ یکسان
def test_tracking_code_issued_on_submit_and_public_page_is_minimal(submitted, people):
    body, request = submitted
    code = body["tracking_code"]
    assert CODE_RE.match(code), code
    r = anon_track(code.lower().replace("-", " "))  # تایپ با حروف کوچک و فاصله هم پذیرفته می‌شود
    assert r.status_code == 200, r.content
    data = r.json()
    assert data["process_title"] == "درخواست آزمون"
    assert data["number"] == request.number == "ت-001"
    assert data["status"] == "running" and data["status_label"] == "در حال بررسی"
    assert data["submitted_at"] and data["updated_at"]
    text = r.content.decode()
    for secret in ("clerk", "لپ‌تاپ محرمانه", "123456", "بررسی مدیر", "fin_mgr"):
        assert secret not in text
    assert set(data) == {"org_name", "logo_url", "process_title", "number", "submitted_at", "status", "status_label", "updated_at"}


def test_draft_and_disabled_process_issue_no_code(form, admin, people, client_for):  # noqa: F811
    p = publish(form, linear(("review", "بررسی", {"type": "user", "user": people["fin_mgr"].pk}, {})), admin, public_tracking=True)
    c = client_for(people["clerk"])
    draft = c.post("/api/workflow/requests/", {"process": p.pk, "data": {}, "submit": False}, format="json").json()
    assert draft["tracking_code"] == ""
    from core.public.models import PublicToken

    assert not PublicToken.objects.exists()
    p.public_tracking = False
    p.save(update_fields=["public_tracking"])
    sent = c.patch(f"/api/workflow/requests/{draft['id']}/", {"data": {"subject": "x"}, "submit": True}, format="json").json()
    assert sent["tracking_code"] == "" and not PublicToken.objects.exists()


def test_identical_response_for_missing_expired_revoked_and_disabled(submitted, process, people, client_for):
    body, request = submitted
    code = body["tracking_code"]
    missing = anon_track("AAAA-AAAA-AAAA-AAAA-AAAA")
    # فرایند خاموش
    process.public_tracking = False
    process.save(update_fields=["public_tracking"])
    disabled = anon_track(code)
    process.public_tracking = True
    process.save(update_fields=["public_tracking"])
    # منقضی: پایان + ۹۱ روز
    Request.objects.filter(pk=request.pk).update(status=Request.Status.COMPLETED, finished_at=timezone.now() - timedelta(days=91))
    expired = anon_track(code)
    # باطل: صدور دوباره کد قبلی را باطل می‌کند
    Request.objects.filter(pk=request.pk).update(status=Request.Status.RUNNING, finished_at=None)
    new = client_for(people["clerk"]).post(f"/api/workflow/requests/{request.pk}/tracking-code/", {}, format="json")
    assert new.status_code == 200, new.content
    revoked = anon_track(code)
    for r in (disabled, expired, revoked):
        assert r.status_code == missing.status_code == 404
        assert r.content == missing.content
    assert anon_track(new.json()["code"]).status_code == 200


def test_tracking_expiry_only_after_finish(submitted):
    body, request = submitted
    Request.objects.filter(pk=request.pk).update(status=Request.Status.COMPLETED, finished_at=timezone.now() - timedelta(days=89))
    assert anon_track(body["tracking_code"]).json()["status_label"] == "پایان‌یافته"


# معیار ۲: سقف فقط ناموفق، کد معتبر از IP دیگر سالم، ۴۲۹ فارسی
def test_failed_attempt_cap_per_ip_and_valid_code_elsewhere(submitted):
    cache.clear()
    for _ in range(20):
        assert anon_track("BBBB-BBBB-BBBB-BBBB-BBBB", ip="198.51.100.9").status_code == 404
    capped = anon_track("BBBB-BBBB-BBBB-BBBB-BBBB", ip="198.51.100.9")
    assert capped.status_code == 429
    assert "تلاش" in capped.json()["detail"]
    # کد معتبر به‌علت تلاش دیگران قفل نمی‌شود: از همان IP و IP دیگر هر دو سالم‌اند
    assert anon_track(submitted[0]["tracking_code"], ip="198.51.100.9").status_code == 200
    assert anon_track(submitted[0]["tracking_code"], ip="203.0.113.7").status_code == 200


# معیار ۳: فقط هش در پایگاه، متن کد و نشانه در لاگ نیست
def test_only_hash_stored_and_no_plaintext_in_db_or_logs(submitted, caplog):
    from django.apps import apps

    code = submitted[0]["tracking_code"]
    raw = code.replace("-", "")
    from core.public.models import PublicToken

    token = PublicToken.objects.get(purpose="tracking")
    assert token.token_hash == hashlib.sha256(raw.encode()).hexdigest()
    assert raw not in token.token_hash and code not in token.token_hash
    for model in apps.get_models():
        for row in model.objects.all().values():
            assert raw not in str(row.values()) and code not in str(row.values()), model
    with caplog.at_level("DEBUG"):
        anon_track(code)
        anon_track("CCCC-CCCC-CCCC-CCCC-CCCC")
    assert raw not in caplog.text and code not in caplog.text


# معیار ۵: QR اصالت، بی site_url/HTTPS چاپ نمی‌شود، سند باطل‌شده «باطل‌شده»
def enable_docs(site="https://nikyar.example.ir"):
    set_settings("system", public_doc_request=True, public_doc_submission=True, public_doc_letter=True)
    set_settings("messaging", site_url=site)


def test_document_qr_requires_https_site_url_and_revoked_shows(submitted, people, client_for):
    _, request = submitted
    c = client_for(people["clerk"])
    # پیش‌فرض خاموش
    r = c.get(f"{DOCUMENT}request/{request.pk}/")
    assert r.json()["url"] == "" and r.json()["reason"]
    enable_docs(site="http://nikyar.example.ir")
    assert c.get(f"{DOCUMENT}request/{request.pk}/").json()["url"] == ""
    enable_docs(site="")
    assert c.get(f"{DOCUMENT}request/{request.pk}/").json()["url"] == ""
    enable_docs()
    url = c.get(f"{DOCUMENT}request/{request.pk}/").json()["url"]
    assert url.startswith("https://nikyar.example.ir/verify/")
    token = url.rstrip("/").split("/")[-1]
    assert len(token) >= 40
    # نشانه‌ی اصالت کد پیگیری نیست و برعکس
    assert anon_track(token).status_code == 404
    v = APIClient().get(f"{VERIFY}{token}/")
    assert v.status_code == 200, v.content
    data = v.json()
    assert data["validity"] == "valid" and data["validity_label"] == "معتبر"
    assert data["number"] == request.number and data["issued_on"]
    assert "اصل" in data["limitation"]  # محدودیت صادقانه روی خود صفحه
    for secret in ("clerk", "لپ‌تاپ محرمانه", "123456"):
        assert secret not in v.content.decode()
    # ابطال سند: لغو درخواست صفحه را «باطل‌شده» می‌کند
    Request.objects.filter(pk=request.pk).update(status=Request.Status.CANCELLED, finished_at=timezone.now())
    v2 = APIClient().get(f"{VERIFY}{token}/").json()
    assert v2["validity"] == "revoked" and v2["validity_label"] == "باطل‌شده"
    # نشانه‌ی ناموجود پاسخ عمومی یکسان
    assert APIClient().get(f"{VERIFY}{'x' * 43}/").status_code == 404


def test_document_reissue_revokes_old_token(submitted, people, client_for):
    _, request = submitted
    enable_docs()
    c = client_for(people["clerk"])
    first = c.get(f"{DOCUMENT}request/{request.pk}/").json()["url"]
    again = c.get(f"{DOCUMENT}request/{request.pk}/").json()["url"]
    assert again == first  # چاپ دوباره همان QR را می‌دهد تا نسخه‌ی تازه صادر شود
    fresh = c.post(f"{DOCUMENT}request/{request.pk}/", {}, format="json").json()["url"]
    assert fresh != first
    old = APIClient().get(f"{VERIFY}{first.rstrip('/').split('/')[-1]}/").json()
    assert old["validity"] == "revoked"
    # کاربر بی‌دسترسی به سند QR نمی‌گیرد
    assert client_for(people["janitor"]).get(f"{DOCUMENT}request/{request.pk}/").status_code == 404


def test_submission_and_letter_documents(people, client_for, db):
    from core.lookups.models import LookupItem
    from modules.hr.models import Employee, Letter

    doc_form = Form.objects.create(code="doc-form", title="فرم سند", fill_by_everyone=True)
    version = FormVersion.objects.create(form=doc_form, number=1, status=FormVersion.Status.PUBLISHED, definition={"sections": []})
    sub = Submission.objects.create(
        form=doc_form,
        version=version,
        status=Submission.Status.SUBMITTED,
        data={"x": "محرمانه"},
        created_by=people["clerk"],
        submitted_at=timezone.now(),
        number="ث-۱",
    )
    kind = LookupItem.objects.get(list__code="employment-type", code="permanent")
    employee = Employee.objects.create(
        first_name="رضا",
        last_name="احمدی",
        national_code="0012345678",
        personnel_code="1001",
        gender="male",
        hire_date=timezone.localdate(),
        employment_type=kind,
        user=people["clerk"],
    )
    letter = Letter.objects.create(employee=employee, kind="employment", number="ن-۱", issued_on=timezone.localdate(), body="متن محرمانه‌ی نامه")
    enable_docs()
    c = client_for(people["clerk"])
    for kind, pk, number in (("submission", sub.pk, "ث-۱"), ("letter", letter.pk, "ن-۱")):
        url = c.get(f"{DOCUMENT}{kind}/{pk}/").json()["url"]
        assert url.startswith("https://nikyar.example.ir/verify/"), (kind, url)
        data = APIClient().get(f"{VERIFY}{url.rstrip('/').split('/')[-1]}/").json()
        assert data["number"] == number and data["validity"] == "valid"
        assert "محرمانه" not in str(data) and "احمدی" not in str(data)


# معیار ۶: noindex، بدون کوکی نشست، Referrer-Policy
def test_public_responses_headers_and_no_session_cookie(submitted):
    for r in (anon_track(submitted[0]["tracking_code"]), anon_track("DDDD-DDDD-DDDD-DDDD-DDDD")):
        assert r.headers.get("X-Robots-Tag") == "noindex, nofollow"
        assert r.headers.get("Referrer-Policy") == "no-referrer"
        assert "sessionid" not in r.headers.get("Set-Cookie", "")


# لایسنس منقضی: اصالت و پیگیری باز، صدور کد تازه نه؛ ماژول خاموش از مسیر عمومی دیده نمی‌شود
def test_license_expired_keeps_public_read_but_no_new_code(submitted, people, client_for, monkeypatch):
    from core.licensing import service as licensing

    enable_docs()
    c = client_for(people["clerk"])
    url = c.get(f"{DOCUMENT}request/{submitted[1].pk}/").json()["url"]
    real = licensing.status
    monkeypatch.setattr(licensing, "status", lambda: type("S", (), {"expired": True, "modules": []})())
    assert anon_track(submitted[0]["tracking_code"]).status_code == 200
    assert APIClient().get(f"{VERIFY}{url.rstrip('/').split('/')[-1]}/").status_code == 200
    r = c.post(f"/api/workflow/requests/{submitted[1].pk}/tracking-code/", {}, format="json")
    assert r.status_code in (400, 403)
    monkeypatch.setattr(licensing, "status", real)


def test_disabled_module_letter_not_visible(people, client_for, monkeypatch):
    from core.lookups.models import LookupItem
    from modules.hr.models import Employee, Letter

    kind = LookupItem.objects.get(list__code="employment-type", code="permanent")
    employee = Employee.objects.create(
        first_name="رضا",
        last_name="احمدی",
        national_code="0012345679",
        personnel_code="1002",
        gender="male",
        hire_date=timezone.localdate(),
        employment_type=kind,
        user=people["clerk"],
    )
    letter = Letter.objects.create(employee=employee, kind="employment", number="ن-۲", issued_on=timezone.localdate(), body="متن")
    enable_docs()
    url = client_for(people["clerk"]).get(f"{DOCUMENT}letter/{letter.pk}/").json()["url"]
    token = url.rstrip("/").split("/")[-1]
    from core.licensing import service as licensing

    monkeypatch.setattr(licensing, "status", lambda: type("S", (), {"expired": False, "modules": []})())
    assert APIClient().get(f"{VERIFY}{token}/").status_code == 404


def test_notification_without_code_and_request_page_state(process, people, client_for, django_capture_on_commit_callbacks):
    from core.notifications.models import Notification

    with django_capture_on_commit_callbacks(execute=True):
        body = submit(client_for(people["clerk"]), process)
    notes = Notification.objects.filter(user=people["clerk"], kind="workflow.tracking_code")
    assert notes.exists()
    text = " ".join(n.text for n in notes)
    assert "پیگیری" in text
    assert body["tracking_code"].replace("-", "") not in text  # متن کد در پایگاه نمی‌نشیند
    track = client_for(people["clerk"]).get(f"/api/workflow/requests/{body['id']}/track/").json()
    assert track["public_tracking"]["enabled"] is True
    assert track["public_tracking"]["active"] is True
    assert track["public_tracking"]["code"] == body["tracking_code"]  # متقاضی کد را در صفحه‌ی خودش می‌بیند
    boss_track = client_for(people["fin_mgr"]).get(f"/api/workflow/requests/{body['id']}/track/").json()
    assert boss_track["public_tracking"]["code"] == ""  # تأییدکننده کد متقاضی را نمی‌بیند
