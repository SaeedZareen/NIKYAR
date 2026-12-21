"""
پایه‌ی مشترک API: خطاهای کسب‌وکار، قالب یکسان خطا، مجوزها، صفحه‌بندی و فیلترها.

قالب هر پاسخ خطا:  {"detail": "پیام کلی فارسی", "fields": {"نام_فیلد": "پیام مشخص"}, "code": "کد ماشینی"}
کدهای مهم برای رابط کاربری: not_authenticated (نشست تمام شده)، csrf_failed، permission_denied، invalid، business_error.
"""

import logging

from django.apps import apps as django_apps
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.core.exceptions import RequestDataTooBig, SuspiciousOperation
from django.http import Http404
from rest_framework import exceptions, filters, pagination, permissions
from rest_framework.response import Response
from rest_framework.views import exception_handler

from .registry import all_permissions

logger = logging.getLogger(__name__)

# پیام فارسی خطاهای استاندارد DRF که متن پیش‌فرضشان انگلیسی است
_STANDARD_MESSAGES = {
    exceptions.NotFound: "مورد درخواست‌شده پیدا نشد.",
    exceptions.MethodNotAllowed: "این روش برای این نشانی مجاز نیست.",
    exceptions.NotAcceptable: "قالب پاسخ خواسته‌شده پذیرفته نیست.",
    exceptions.UnsupportedMediaType: "قالب داده‌ی ارسالی پذیرفته نیست.",
    exceptions.AuthenticationFailed: "ورود نامعتبر است؛ دوباره وارد سامانه شوید.",
    exceptions.ParseError: "داده‌ی ارسالی خوانا نیست (JSON درست نیست)؛ صفحه را دوباره بارگذاری و دوباره تلاش کنید.",
}


class BusinessError(exceptions.APIException):
    """خطای قاعده‌ی کسب‌وکار با پیام فارسی برای کاربر؛ fields پیام هر فیلد را مشخص می‌کند."""

    status_code = 400
    default_code = "business_error"

    def __init__(self, message: str, fields: dict[str, str] | None = None):
        super().__init__(message)
        self.fields = fields or {}


def _first_message(value) -> str:
    while isinstance(value, (list, tuple)) and value:
        value = value[0]
    if isinstance(value, dict):
        return _first_message(next(iter(value.values()), ""))
    return str(value)


def error_body(detail: str, code: str) -> dict:
    """بدنه‌ی هم‌شکل هر خطای API: پیام فارسی، پیام فیلدها و کد ماشینی."""
    return {"detail": detail, "fields": {}, "code": code}


def exception_handler_fa(exc, context):
    """
    مرز خطای API (بسته‌ی اصلاحی ۶-ج): هر خطایی زیر /api/ پاسخ JSON فارسی هم‌شکل می‌گیرد؛
    مسیر ناموجود ۴۰۴، بدنه‌ی بزرگ ۴۱۳، ورودی بیش از حد تو در تو ۴۰۰ و استثنای پیش‌بینی‌نشده
    ۵۰۰ بی جزئیات فنی (جزئیات فقط در لاگ سرور می‌ماند).
    """
    if isinstance(exc, RequestDataTooBig):
        return Response(error_body("داده‌ی ارسالی بیش از حد بزرگ است؛ آن را کوچک‌تر کنید و دوباره بفرستید.", "request_too_large"), status=413)
    if isinstance(exc, RecursionError):
        return Response(error_body("داده‌ی ارسالی بیش از حد تو در تو است؛ آن را ساده‌تر کنید.", "too_deep"), status=400)
    if isinstance(exc, SuspiciousOperation):
        return Response(error_body("درخواست پذیرفته نشد.", "bad_request"), status=400)
    if isinstance(exc, Http404):
        exc = exceptions.NotFound("مورد درخواست‌شده پیدا نشد.")
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()
    response = exception_handler(exc, context)
    if response is None:
        logger.exception("خطای پیش‌بینی‌نشده در API", exc_info=exc)
        return Response(error_body("خطایی در سامانه رخ داد؛ کمی بعد دوباره تلاش کنید و اگر ماند به مدیر سامانه بگویید.", "server_error"), status=500)

    if isinstance(exc, BusinessError):
        response.data = {"detail": str(exc.detail), "fields": exc.fields}
    elif hasattr(exc, "fields"):
        # خطای با پیام فیلد و کد ماشینی ثابت (مثل سطح بیرونی v1): هر دو می‌مانند
        response.data = {"detail": str(exc.detail), "fields": exc.fields}
    elif isinstance(exc, exceptions.ValidationError):
        data = exc.detail if isinstance(exc.detail, dict) else {"non_field_errors": exc.detail}
        fields = {name: _first_message(msgs) for name, msgs in data.items() if name != "non_field_errors"}
        general = data.get("non_field_errors")
        response.data = {"detail": _first_message(general) if general else "اطلاعات واردشده را بررسی کنید.", "fields": fields}
    elif isinstance(exc, exceptions.NotAuthenticated):
        response.data = {"detail": "ابتدا وارد سامانه شوید.", "fields": {}}
    elif isinstance(exc, exceptions.PermissionDenied):
        if str(exc.detail).startswith("CSRF Failed"):
            response.data = {"detail": "نشست کاری منقضی شده است؛ صفحه را دوباره بارگذاری کنید.", "fields": {}, "code": "csrf_failed"}
            return response
        response.data = {"detail": "برای این کار مجوز ندارید.", "fields": {}}
    elif isinstance(exc, exceptions.Throttled):
        response.data = {"detail": "تعداد تلاش‌ها زیاد بود؛ کمی بعد دوباره امتحان کنید.", "fields": {}}
    else:
        message = next((text for kind, text in _STANDARD_MESSAGES.items() if isinstance(exc, kind)), None)
        original = _first_message(response.data.get("detail", response.data))
        # پیام فارسی خود کد (مثل LicenseBlocked یا NotFound با متن خاص) می‌ماند؛ فقط متن انگلیسی پیش‌فرض DRF فارسی می‌شود
        detail = message if message and not any("\u0600" <= ch <= "\u06ff" for ch in original) else original
        response.data = {"detail": detail, "fields": {}}
    response.data["code"] = "invalid" if isinstance(exc, exceptions.ValidationError) else exc.default_code
    return response


def has_perm(user, code: str) -> bool:
    if not user or not user.is_authenticated or not user.is_active:
        return False
    if user.is_superuser:
        return True
    return code in user.permission_codes()


class LicenseBlocked(exceptions.APIException):
    """کار مجاز نیست چون لایسنس منقضی شده یا ماژول در لایسنس نیست؛ پیام فارسی همراه کد ماشینی."""

    status_code = 403
    default_code = "license_expired"

    def __init__(self, message: str, code: str = "license_expired"):
        super().__init__(message)
        self.default_code = code


class HasPerm(permissions.BasePermission):
    """
    مجوز هر عمل از نقشه‌ی perms روی نما خوانده می‌شود:
        perms = {"list": "accounts.users.view", "create": "accounts.users.manage", ...}
    کلید "*" پیش‌فرض بقیه‌ی عمل‌هاست؛ مقدار None صریح یعنی هر کاربر واردشده. عمل نگاشت‌نشده
    (بی کلید خودش و بی "*") پیش‌فرض بسته است و رد می‌شود (بسته‌ی ۱۶): جا انداختن یک عمل در
    ماژول بعدی آن را برای همه‌ی کارکنان باز نمی‌کند و system check راه‌اندازی هم خطا می‌دهد.

    لایسنس هم همین‌جا اعمال می‌شود: نمای ماژولی که در لایسنس نیست در دسترس نیست، و پس از انقضای لایسنس
    فقط خواندن مجاز است (مگر نماهایی با license_exempt = True، مثل بارگذاری لایسنس و پشتیبان‌گیری).
    """

    def has_permission(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return False
        self._check_license(request, view)
        perms = getattr(view, "perms", {})
        action = getattr(view, "action", None) or request.method.lower()
        if action in perms:
            code = perms[action]
        elif "*" in perms:
            code = perms["*"]
        else:
            return False  # پیش‌فرض بسته: عمل نگاشت‌نشده برای هیچ‌کس باز نیست
        if code is None:
            return True
        if code not in all_permissions():
            # کد ناشناخته خطای راه‌اندازی است (system check)؛ در اجرا هم بسته می‌ماند، نه ۵۰۰.
            logger.error("کد مجوز ناشناخته در نمای %s: %s", type(view).__name__, code)
            return False
        return has_perm(request.user, code)

    @staticmethod
    def _check_license(request, view):
        # وارد کردن درون تابع: licensing خودش به kernel وابسته است.
        from core.licensing.service import module_enabled, status

        config = django_apps.get_containing_app_config(type(view).__module__)
        module = getattr(config, "nikyar_module", None) if config else None
        if module and not module_enabled(module.code):
            raise LicenseBlocked(f"ماژول «{module.title}» در لایسنس این سازمان فعال نیست.", code="module_disabled")
        if request.method not in permissions.SAFE_METHODS and not getattr(view, "license_exempt", False) and status().expired:
            raise LicenseBlocked("اعتبار لایسنس سامانه تمام شده و فقط مشاهده‌ی اطلاعات ممکن است؛ برای تمدید با مدیر سامانه تماس بگیرید.")


class Pagination(pagination.PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100

    def get_paginated_response(self, data):
        return Response({"count": self.page.paginator.count, "results": data})

    def get_paginated_response_schema(self, schema):
        return {"type": "object", "properties": {"count": {"type": "integer"}, "results": schema}}


class MultiValueFilter(filters.BaseFilterBackend):
    """
    فیلتر چندمقداری هماهنگ با جدول داده: ?status=active,leave ← status__in.
    فیلدهای مجاز در filter_fields نما: {"پارامتر": "مسیر_فیلد"}.
    """

    TRUE = {"true", "1", "yes"}

    def get_schema_operation_parameters(self, view):
        return [
            {"name": param, "in": "query", "required": False, "description": "چند مقدار با ویرگول جدا می‌شود.", "schema": {"type": "string"}}
            for param in getattr(view, "filter_fields", {})
        ]

    def filter_queryset(self, request, queryset, view):
        crosses_relation = False
        for param, lookup in getattr(view, "filter_fields", {}).items():
            raw = request.query_params.get(param)
            if not raw:
                continue
            values = [v for v in raw.split(",") if v]
            field = queryset.model._meta.get_field(lookup.split("__")[0])
            if field.get_internal_type() == "BooleanField":
                values = [v.lower() in self.TRUE for v in values]
            queryset = queryset.filter(**{f"{lookup}__in": values})
            crosses_relation = crosses_relation or "__" in lookup
        # فیلتر روی رابطه‌ی چندبه‌چند می‌تواند ردیف تکراری بسازد.
        return queryset.distinct() if crosses_relation else queryset
