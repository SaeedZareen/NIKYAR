"""بسته‌ی اصلاحی ۶ — یکتایی زیر هم‌زمانی، سقف regex طراح و مرز خطای فارسی/JSON."""

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from django.db import connections
from rest_framework.test import APIClient

from core.forms import engine, service
from core.forms.models import Form, FormVersion, Submission
from core.kernel.api import BusinessError

UNIQUE_DEFINITION = {
    "sections": [
        {
            "id": "main",
            "title": "ثبت",
            "fields": [{"id": "code", "type": "text", "label": "کد یکتا", "required": True, "unique": True}],
        }
    ]
}


def _published_form(admin, code="unique-race", definition=None):
    form = Form.objects.create(code=code, title="فرم یکتا", fill_by_everyone=True)
    version = FormVersion.objects.create(form=form, number=1, definition=definition or UNIQUE_DEFINITION)
    service.publish(version, admin)
    return form


def _submit(user, form_id, barrier):
    client = APIClient()
    client.force_authenticate(user)
    try:
        barrier.wait(timeout=30)
        response = client.post(
            "/api/forms/submissions/",
            {"form": form_id, "data": {"code": "SAME-1"}, "submit": True},
            format="json",
        )
        return response.status_code, response.json()
    finally:
        connections.close_all()


# ─── ۶-الف) مقدار یکتا زیر ثبت هم‌زمان ───────────────────────────────────


@pytest.mark.django_db(transaction=True)
def test_unique_value_twelve_concurrent_submissions(admin, make_user):
    """۱۲ ثبت هم‌زمان با مقدار یکسان: دقیقاً یکی ۲۰۱ و بقیه ۴۰۰ با پیام یکتایی."""
    form = _published_form(admin)
    users = [make_user(f"race{i}") for i in range(12)]
    barrier = threading.Barrier(12)
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda user: _submit(user, form.pk, barrier), users))

    statuses = sorted(status for status, _ in results)
    assert statuses == [201] + [400] * 11, results
    for status, body in results:
        if status == 400:
            assert "پیش‌تر در ثبت دیگری" in body["fields"]["code"]
            assert set(body) >= {"detail", "fields", "code"}
    assert Submission.objects.filter(form=form, status=Submission.Status.SUBMITTED, data__code="SAME-1").count() == 1


@pytest.mark.django_db(transaction=True)
def test_unique_value_system_submission_races_user_submissions(admin, make_user):
    """مسیر اقدام سیستمی هم با ثبت کاربری هم‌زمان همان نتیجه را دارد: فقط یک رکورد."""
    form = _published_form(admin, code="unique-system-race")
    users = [make_user(f"sysrace{i}") for i in range(6)]
    barrier = threading.Barrier(12)

    def system(user):
        try:
            barrier.wait(timeout=30)
            service.system_submission(form, user, {"code": "SAME-1"})
            return 201, {}
        except BusinessError as exc:
            return 400, {"fields": exc.fields}
        finally:
            connections.close_all()

    jobs = [lambda user=user: _submit(user, form.pk, barrier) for user in users]
    jobs += [lambda user=user: system(user) for user in users]
    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda job: job(), jobs))

    statuses = sorted(status for status, _ in results)
    assert statuses == [201] + [400] * 11, results
    assert Submission.objects.filter(form=form, status=Submission.Status.SUBMITTED, data__code="SAME-1").count() == 1


# ─── ۶-ب) الگوی regex طراح ───────────────────────────────────────────────


def _pattern_definition(pattern, message="کد درست نیست."):
    return {
        "sections": [
            {
                "id": "main",
                "fields": [
                    {
                        "id": "code",
                        "type": "text",
                        "label": "کد",
                        "required": True,
                        "props": {"pattern": pattern, "pattern_message": message, "max_length": 100},
                    }
                ],
            }
        ]
    }


@pytest.mark.parametrize(
    "pattern",
    [r"^(a+)+$", r"^([a-zA-Z]+)*$", r"^(\w+\s?)*$", r"^(a|aa)+$", r"^((a)+)+$", r"^(.*)*$"],
)
def test_dangerous_pattern_rejected_at_definition_check(pattern):
    with pytest.raises(BusinessError) as caught:
        engine.check_definition(_pattern_definition(pattern))
    message = caught.value.fields["sections.0.fields.0.props.pattern"]
    assert "الگو" in message and ("خطرناک" in message or "کند" in message)


@pytest.mark.parametrize(
    "pattern,value",
    [
        (r"^\d{10}$", "0084575948"),  # کد ملی
        (r"^09\d{9}$", "09123456789"),  # موبایل
        (r"^P-\d{5}$", "P-12345"),  # کد سازمانی
        (r"^[A-Z]{2}-\d{4}$", "AB-1234"),
        (r"^(IR|TR)-\d+$", "IR-42"),
        (r"^(ab|cd)+$", "abcdab"),
        (r"^[\u0600-\u06FF\s]+$", "سلام دنیا"),
    ],
)
def test_healthy_patterns_publish_and_validate(pattern, value):
    definition = _pattern_definition(pattern)
    engine.check_definition(definition)  # منتشرشدنی است
    assert engine.validate_data(definition, {"code": value}, engine.Ctx()) == {"code": value}
    with pytest.raises(BusinessError):
        engine.validate_data(definition, {"code": "!!!"}, engine.Ctx())


def test_legacy_dangerous_pattern_fails_fast_at_runtime():
    """تعریف قدیمیِ منتشرشده با الگوی خطرناک: ثبت خصمانه در کمتر از یک ثانیه خطای اعتبارسنجی می‌گیرد."""
    definition = _pattern_definition(r"^(a+)+$")
    started = time.monotonic()
    with pytest.raises(BusinessError) as caught:
        engine.validate_data(definition, {"code": "a" * 28 + "!"}, engine.Ctx())
    assert time.monotonic() - started < 1
    assert caught.value.fields["code"] == "کد درست نیست."


# ─── ۶-ج) مرز خطای API ───────────────────────────────────────────────────


def _assert_error_shape(body, code=None):
    assert set(body) == {"detail", "fields", "code"}, body
    assert isinstance(body["detail"], str) and body["detail"]
    assert isinstance(body["fields"], dict)
    if code:
        assert body["code"] == code


@pytest.mark.django_db
def test_unknown_api_route_is_persian_json_404(api):
    # /api/v1/ از 6.10 سطح بیرونی واقعی است؛ مسیر ناموجود زیر آن هم JSON فارسی می‌گیرد
    for url in ("/api/does-not-exist/", "/api/settings/numbering/", "/api/v1/does-not-exist/"):
        response = api.get(url)
        assert response.status_code == 404, url
        assert response["Content-Type"].startswith("application/json")
        body = response.json()
        _assert_error_shape(body, "not_found")
        assert "پیدا نشد" in body["detail"]


@pytest.mark.django_db
def test_unexpected_exception_is_persian_json_500_without_technical_detail(api, monkeypatch):
    from core.forms import views

    def boom(*args, **kwargs):
        raise RuntimeError("secret technical detail: SELECT * FROM users")

    monkeypatch.setattr(views.FormViewSet, "list", boom)
    response = api.get("/api/forms/")
    assert response.status_code == 500
    assert response["Content-Type"].startswith("application/json")
    body = response.json()
    _assert_error_shape(body, "server_error")
    assert "secret" not in body["detail"] and "SELECT" not in body["detail"]
    assert "خطا" in body["detail"]


@pytest.mark.django_db
def test_oversized_body_is_persian_json_413(api):
    payload = json.dumps({"code": "big", "title": "x" * (3 * 1024 * 1024)})
    response = api.post("/api/forms/", data=payload, content_type="application/json")
    assert response.status_code == 413
    body = response.json()
    _assert_error_shape(body, "request_too_large")
    assert "بزرگ" in body["detail"]


@pytest.mark.django_db
def test_broken_json_is_persian_json_400(api):
    response = api.post("/api/forms/", data="{not json", content_type="application/json")
    assert response.status_code == 400
    body = response.json()
    _assert_error_shape(body)
    assert "JSON" in body["detail"] or "داده" in body["detail"]
    assert "parse error" not in body["detail"]


def _deep_formula(depth):
    logic = {"var": "amount"}
    for _ in range(depth):
        logic = {"+": [logic, 1]}
    return {
        "sections": [
            {
                "id": "main",
                "fields": [
                    {"id": "amount", "type": "amount", "label": "مبلغ"},
                    {"id": "total", "type": "calculated", "label": "جمع", "props": {"formula": logic}},
                ],
            }
        ]
    }


def test_deep_formula_definition_is_400_not_recursion_error():
    with pytest.raises(BusinessError) as caught:
        engine.check_definition(_deep_formula(500))
    assert "تو در تو" in str(caught.value.detail) or any("تو در تو" in m for m in caught.value.fields.values())


@pytest.mark.django_db(transaction=True)
def test_deep_formula_via_api_is_persian_json_400(designer_client):
    form = designer_client.post("/api/forms/", {"code": "deep", "title": "عمیق"}, format="json").json()
    payload = json.dumps({"definition": _deep_formula(500)})
    response = designer_client.patch(f"/api/forms/versions/{form['draft_version']}/", data=payload, content_type="application/json")
    assert response.status_code == 400
    body = response.json()
    _assert_error_shape(body)
    assert "تو در تو" in body["detail"] or any("تو در تو" in m for m in body["fields"].values())


@pytest.fixture
def designer_client(make_user, client_for):
    return client_for(make_user("designer6", permissions=["forms.design"]))


def test_custom_persian_not_found_message_is_preserved():
    from rest_framework.exceptions import MethodNotAllowed, NotFound

    from core.kernel.api import exception_handler_fa

    response = exception_handler_fa(NotFound("پرونده‌ای به حساب شما وصل نیست."), {})
    assert response.data["detail"] == "پرونده‌ای به حساب شما وصل نیست."
    response = exception_handler_fa(MethodNotAllowed("DELETE"), {})
    assert "مجاز نیست" in response.data["detail"] and "not allowed" not in response.data["detail"]
    _assert_error_shape(response.data, "method_not_allowed")
