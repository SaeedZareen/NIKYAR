"""بسته‌ی اصلاحی ۵ — مقیاس سرور: صف اتصال، حافظه‌ی گزارش عملکرد، N+1ها، gzip/کش و سقف ورود پشت NAT."""

import gzip
import importlib.util
import pathlib
import tracemalloc
from datetime import date, timedelta

import pytest
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from core.accounts.models import Role
from core.org.models import OrgUnit
from core.settings.models import SettingsValue
from core.workflow import performance
from core.workflow.models import Request, Task
from modules.hr.models import Employee
from tests.test_workflow_routing import assign, form, linear, org, publish  # noqa: F401

BACKEND = pathlib.Path(__file__).resolve().parent.parent


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, BACKEND / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ─── ۵-الف) صف اتصال cheroot ─────────────────────────────────────────────


def test_serve_connection_queue_and_timeout():
    serve = _load("nikyar_serve", "serve.py")
    assert serve.REQUEST_QUEUE_SIZE >= 128
    server = serve.make_server(("127.0.0.1", 0), lambda environ, respond: [b"ok"], threads=16)
    try:
        assert server.request_queue_size == serve.REQUEST_QUEUE_SIZE
        assert server.timeout >= 60
    finally:
        server.stop()


# ─── ۵-ب) حافظه‌ی گزارش عملکرد ───────────────────────────────────────────


def test_performance_report_does_not_load_state_and_data(org, form, admin):  # noqa: F811
    text = linear(("t1", "بررسی", {"type": "user", "user": org["clerk"].pk}, {}))
    process = publish(form, text, admin)
    version = process.current_version()
    now = timezone.now()
    blob = {"blob": "x" * 100_000}
    requests = Request.objects.bulk_create(
        Request(
            process=process,
            version=version,
            requester=org["ceo"],
            status=Request.Status.COMPLETED,
            data=blob,
            state=blob,
            submitted_at=now - timedelta(days=1),
            finished_at=now,
        )
        for _ in range(200)
    )
    Task.objects.bulk_create(
        Task(
            request=r,
            element="t1",
            title="بررسی",
            status=Task.Status.DONE,
            acted_by=org["clerk"],
            decision="approve",
            created_at=now - timedelta(days=1),
            completed_at=now,
        )
        for r in requests
    )
    tracemalloc.start()
    try:
        result = performance.report(admin)
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert result["summary"]["requests"] == 200
    assert result["summary"]["tasks"] == 200
    # state/data هر درخواست ۱۰۰KB است؛ خواندنشان یعنی ده‌ها مگابایت حافظه‌ی اضافه
    assert peak < 15 * 1024 * 1024, f"peak={peak / 1024 / 1024:.1f}MB"


# ─── ۵-ج) N+1 کارتابل انجام‌شده و پرونده‌های پرسنلی ──────────────────────


def test_done_inbox_query_count_is_constant(org, form, admin, client_for):  # noqa: F811
    text = linear(("t1", "بررسی", {"type": "user", "user": org["clerk"].pk}, {}))
    process = publish(form, text, admin)
    version = process.current_version()
    now = timezone.now()
    requests = Request.objects.bulk_create(
        Request(process=process, version=version, requester=org["ceo"], status=Request.Status.COMPLETED, submitted_at=now, finished_at=now) for _ in range(30)
    )
    Task.objects.bulk_create(
        Task(request=r, element="t1", title="بررسی", status=Task.Status.DONE, acted_by=org["clerk"], decision="approve", completed_at=now) for r in requests
    )
    client = client_for(org["clerk"])
    with CaptureQueriesContext(connection) as ctx:
        response = client.get("/api/workflow/tasks/", {"box": "done"})
    assert response.status_code == 200
    rows = response.json()
    assert len(rows) == 30 and all(row["decision_label"] for row in rows)
    print(f"done-inbox queries={len(ctx.captured_queries)}")
    assert len(ctx.captured_queries) <= 8


def test_employee_list_query_count_is_constant(make_user, client_for):
    hr = make_user("hr_officer5")
    hr.roles.add(Role.objects.create(name="کارگزینی۵", permissions=["hr.manage", "hr.view"]))
    from core.lookups.models import LookupItem

    kind = LookupItem.objects.get(list__code="employment-type", code="contract")
    unit = OrgUnit.objects.create(name="واحد آزمون مقیاس")
    for i in range(30):
        user = make_user(f"emp{i}")
        assign(user, unit, f"سمت {i}")
        Employee.objects.create(
            personnel_code=f"{i:05d}",
            first_name="کارمند",
            last_name=f"شماره {i}",
            national_code=f"{i:010d}",
            gender="male",
            hire_date=date(2020, 1, 1),
            employment_type=kind,
            user=user,
        )
    client = client_for(hr)
    with CaptureQueriesContext(connection) as ctx:
        response = client.get("/api/hr/employees/")
    assert response.status_code == 200
    body = response.json()
    rows = body["results"] if isinstance(body, dict) else body
    assert len(rows) == 30 and all(row["position"] for row in rows)
    print(f"employee-list queries={len(ctx.captured_queries)}")
    assert len(ctx.captured_queries) <= 10


# ─── ۵-د) gzip و کش assetها ───────────────────────────────────────────────


def test_static_cache_headers():
    from config.settings import _static_headers

    headers = {}
    _static_headers(headers, "assets/app-abc123.js", "/assets/app-abc123.js")
    assert "immutable" in headers["Cache-Control"] and "max-age=31536000" in headers["Cache-Control"]
    for url in ("/", "/index.html", "/manifest.webmanifest", "/sw.js"):
        headers = {}
        _static_headers(headers, url.lstrip("/"), url)
        assert "immutable" not in headers.get("Cache-Control", ""), url
        assert "max-age=31536000" not in headers.get("Cache-Control", ""), url


def test_compress_frontend_dist(tmp_path):
    compress = _load("nikyar_compress_frontend", "compress_frontend.py")
    assets = tmp_path / "assets"
    assets.mkdir()
    script = ("console.log('nikyar');" * 2000).encode()
    (assets / "app-abc123.js").write_bytes(script)
    (tmp_path / "index.html").write_text("<html>" + "x" * 5000 + "</html>", encoding="utf-8")
    (assets / "logo.png").write_bytes(b"\x89PNG" + b"\x00" * 5000)
    count = compress.compress_dist(tmp_path)
    assert count == 2
    packed = (assets / "app-abc123.js.gz").read_bytes()
    assert len(packed) < len(script) // 4
    assert gzip.decompress(packed) == script
    assert (tmp_path / "index.html.gz").exists()
    assert not (assets / "logo.png.gz").exists()


# ─── ۵-ه) سقف ورود و NAT سازمانی ──────────────────────────────────────────


def _login(username: str, password: str = "Pass-1234!"):
    client = APIClient()
    client.get("/api/auth/session/")
    return client.post("/api/auth/session/", {"username": username, "password": password}, format="json", HTTP_X_CSRFTOKEN=client.cookies["csrftoken"].value)


@pytest.mark.django_db
def test_many_successful_logins_from_one_ip_are_not_throttled(make_user):
    users = [make_user(f"nat{i}") for i in range(25)]
    codes = [_login(user.username).status_code for user in users]
    assert codes == [200] * 25


@pytest.mark.django_db
def test_failed_logins_still_limited_per_ip(make_user):
    from core.settings.service import read

    assert read("system")["login_fail_rate"] == 60
    SettingsValue.objects.update_or_create(section="system", defaults={"values": {"login_fail_rate": 3}})
    make_user("victim5")
    codes = [_login("nobody5", "wrong").status_code for _ in range(3)]
    assert codes == [400, 400, 400]
    # پس از سقف تلاش ناموفق، حتی ورود درست از همان نشانی هم موقتاً پذیرفته نمی‌شود
    assert _login("victim5").status_code == 429
