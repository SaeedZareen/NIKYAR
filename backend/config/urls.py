import base64
import hashlib
import importlib.util
import re
from functools import lru_cache

from django.apps import apps as django_apps
from django.conf import settings
from django.http import FileResponse, Http404, JsonResponse
from django.urls import include, path, re_path
from django.utils import timezone
from django.views.decorators.cache import never_cache
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter

from core.audit.views import AuditLogViewSet
from core.kernel import tls
from core.kernel.api import error_body
from core.settings import service as settings_service

audit_router = DefaultRouter(trailing_slash=True)
audit_router.register("logs", AuditLogViewSet, basename="audit-log")


def health(request):
    """وضعیت سرویس؛ برای بررسی نصب و پایش."""
    return JsonResponse({"status": "ok", "version": settings.VERSION, "time": timezone.now().isoformat()})


def https_ca(request):
    """گواهی ریشه‌ی نیک‌یار (HTTPS با گواهی خود نیک‌یار) برای نصب روی رایانه‌ها و گوشی‌ها؛ عمومی است و رازی ندارد."""
    status = tls.status()
    if not status["ca"]:
        raise Http404("HTTPS با گواهی نیک‌یار روشن نیست.")
    response = FileResponse((tls.folder() / "ca.pem").open("rb"), content_type="application/x-x509-ca-cert")
    response["Content-Disposition"] = 'attachment; filename="nikyar-ca.crt"'
    return response


INLINE_SCRIPT = re.compile(rb"<script>(.*?)</script>", re.S)
# دوربین، میکروفون و موقعیت فقط برای خود سامانه (فیلدهای بارکد، صدا و موقعیت فرم‌ساز)
PERMISSIONS_POLICY = "camera=(self), microphone=(self), geolocation=(self), payment=(), usb=(), serial=(), bluetooth=()"


@lru_cache(maxsize=1)
def _content_security_policy(mtime: float) -> str:
    """
    فقط اسکریپت‌های خود سامانه و اسکریپت درون‌خطی index.html (اعمال پوسته پیش از نمایش، با چکیده‌اش)؛ سبک درون‌خطی
    برای bpmn-js و نمودارها لازم است. با هر ساخت تازه‌ی رابط (mtime) دوباره خوانده می‌شود.
    """
    html = (settings.FRONTEND_DIST / "index.html").read_bytes()
    hashes = " ".join(f"'sha256-{base64.b64encode(hashlib.sha256(m).digest()).decode()}'" for m in INLINE_SCRIPT.findall(html))
    return "; ".join(
        [
            "default-src 'self'",
            f"script-src 'self' {hashes}".strip(),
            "style-src 'self' 'unsafe-inline'",
            "img-src 'self' data: blob:",
            "media-src 'self' blob:",
            "font-src 'self' data:",
            "connect-src 'self'",
            "worker-src 'self' blob:",
            "frame-src 'self' blob:",
            "frame-ancestors 'self'",
            "object-src 'none'",
            "base-uri 'self'",
            "form-action 'self'",
        ]
    )


def _icon(name: str, size: int, purpose: str = "any") -> dict:
    return {"src": f"/icons/{name}", "sizes": f"{size}x{size}", "type": "image/png", "purpose": purpose}


def manifest(request):
    """
    مانیفست نصب (6.8): نام برنامه با نام کوتاه سازمان («تنظیمات › مشخصات سازمان»)، راست‌به‌چپ، باز شدن بی نوار مرورگر.
    نصب روی گوشی و رایانه فقط با HTTPS است (https-tool.bat).
    """
    profile = settings_service.read("org-profile")
    org = profile["short_name"] or profile["name"]
    data = {
        "name": f"نیک‌یار · {org}" if org else "نیک‌یار",
        "short_name": "نیک‌یار",
        "description": "سامانه‌ی یکپارچه‌ی مدیریت فرایند و منابع سازمانی",
        "lang": "fa",
        "dir": "rtl",
        "start_url": "/",
        "scope": "/",
        "id": "/",
        "display": "standalone",
        "background_color": "#f1f4f9",
        "theme_color": "#1d3f6e",
        "icons": [_icon("icon-192.png", 192), _icon("icon-512.png", 512), _icon("maskable-512.png", 512, "maskable")],
    }
    response = JsonResponse(data, json_dumps_params={"ensure_ascii": False}, content_type="application/manifest+json")
    response["Cache-Control"] = "no-cache"
    return response


@never_cache
def spa(request, path=""):
    """رابط کاربری تک‌صفحه‌ای: هر نشانی غیر از API به index.html برمی‌گردد و مسیریابی در مرورگر انجام می‌شود."""
    index = settings.FRONTEND_DIST / "index.html"
    if not index.exists():
        raise Http404("رابط کاربری ساخته نشده است؛ ابتدا install.bat را اجرا کنید.")
    response = FileResponse(index.open("rb"), content_type="text/html; charset=utf-8")
    response["Content-Security-Policy"] = _content_security_policy(index.stat().st_mtime)
    response["Permissions-Policy"] = PERMISSIONS_POLICY
    if path.startswith(("track", "verify/", "quick/")):
        # صفحه‌ی عمومی نمایه نشود و ارجاع‌دهنده نشانه را به سایت دیگری لو ندهد (6.9)
        response["X-Robots-Tag"] = "noindex, nofollow"
        response["Referrer-Policy"] = "no-referrer"
    return response


def robots(request):
    from django.http import HttpResponse

    return HttpResponse("User-agent: *\nDisallow: /track\nDisallow: /verify/\nDisallow: /quick/\n", content_type="text/plain")


def module_api_patterns():
    """
    نشانی API هر ماژول کشف‌شده (بسته‌ی ۱۶): ماژول urls.py خودش را می‌آورد و پیشوندش
    nikyar_api_prefix روی AppConfig یا برچسب برنامه است؛ افزودن ماژول ویرایش این فایل نمی‌خواهد.
    """
    patterns = []
    for config in django_apps.get_app_configs():
        if not getattr(config, "nikyar_module", None):
            continue
        if importlib.util.find_spec(f"{config.name}.urls") is None:
            continue
        prefix = str(getattr(config, "nikyar_api_prefix", "") or config.label).strip("/")
        patterns.append(path(f"{prefix}/", include(f"{config.name}.urls")))
    return patterns


api = [
    path("health/", health, name="health"),
    path("https/ca/", https_ca, name="https-ca"),
    path("auth/", include("core.accounts.urls")),
    path("org/", include("core.org.urls")),
    path("lookups/", include("core.lookups.urls")),
    path("audit/", include(audit_router.urls)),
    path("settings/", include("core.settings.urls")),
    path("files/", include("core.files.urls")),
    path("calendar/", include("core.workcalendar.urls")),
    path("numbering/", include("core.numbering.urls")),
    path("jobs/", include("core.jobs.urls")),
    path("backups/", include("core.backup.urls")),
    path("setup/", include("core.setup.urls")),
    path("monitoring/", include("core.monitoring.urls")),
    path("notifications/", include("core.notifications.urls")),
    path("messaging/", include("core.messaging.urls")),
    path("delegations/", include("core.delegation.urls")),
    path("license/", include("core.licensing.urls")),
    path("forms/", include("core.forms.urls")),
    path("workflow/", include("core.workflow.urls")),
    path("public/", include("core.public.urls")),
    path("integrations/", include("core.integrations.urls")),
    # سطح بیرونی جدا برای نرم‌افزارهای دیگر (6.10): قرارداد v1، نه API رابط کاربری
    path("v1/", include("core.integrations.urls_v1")),
    *module_api_patterns(),
    path("schema/", SpectacularAPIView.as_view(), name="schema"),
    path("docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="docs"),
]


def handler404(request, exception=None):
    """مسیر ناموجود زیر /api/ پاسخ JSON فارسی هم‌شکل خطاهای API می‌گیرد، نه صفحه‌ی HTML جنگو (بسته‌ی ۶-ج)."""
    if request.path.startswith("/api/"):
        return JsonResponse(error_body("مورد درخواست‌شده پیدا نشد.", "not_found"), status=404, json_dumps_params={"ensure_ascii": False})
    return JsonResponse(error_body("صفحه‌ی درخواست‌شده پیدا نشد.", "not_found"), status=404, json_dumps_params={"ensure_ascii": False})


def handler500(request):
    """استثنای پیش‌بینی‌نشده بیرون از نماهای DRF هم زیر /api/ JSON فارسی می‌گیرد؛ جزئیات فنی فقط در لاگ است."""
    return JsonResponse(
        error_body("خطایی در سامانه رخ داد؛ کمی بعد دوباره تلاش کنید و اگر ماند به مدیر سامانه بگویید.", "server_error"),
        status=500,
        json_dumps_params={"ensure_ascii": False},
    )


urlpatterns = [
    path("api/", include(api)),
    path("manifest.webmanifest", manifest, name="manifest"),
    path("robots.txt", robots, name="robots"),
    re_path(r"^(?!api/|static/).*$", spa, name="spa"),
]
