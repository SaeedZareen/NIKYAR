"""
سطح بیرونی جدا زیر /api/v1/ (6.10 گام اول): قرارداد نرم‌افزارهای دیگر، نه API رابط کاربری.

فقط همین کارها بیرون‌اند: فهرست فرایندهای منتشرشده و تعریف فرمشان، شروع درخواست،
خواندن وضعیت و داده‌ی درخواست‌های مجاز، و ثبت فرم مستقل. مدیریت کاربر و نقش،
تنظیمات، لایسنس، پشتیبان، فایل خام و حسابرسی هرگز روی کلید باز نمی‌شوند.
تغییر ناسازگار یعنی v2؛ افزودن فیلد تازه به پاسخ شکستن قرارداد نیست.
"""

from django.db import transaction
from django.db.models import Q
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.utils import extend_schema
from rest_framework import exceptions, serializers, status
from rest_framework.authentication import BaseAuthentication
from rest_framework.permissions import BasePermission
from rest_framework.response import Response
from rest_framework.views import APIView

from core.forms import service as form_service
from core.forms.models import Form, Submission
from core.kernel.api import BusinessError, LicenseBlocked, Pagination
from core.workflow import service as workflow_service
from core.workflow.models import Process, Request, Task

from . import service
from .models import ExternalRecord


class RateLimited(exceptions.Throttled):
    default_code = "rate_limited"


class ApiKeyAuthentication(BaseAuthentication):
    """
    کلید فقط در سرآیند (X-API-Key یا Authorization: Bearer)؛ در نشانی هرگز، چون نشانی در لاگ می‌ماند.
    تصمیم نهایی (خاموش بودن اتصال، نامعتبر بودن کلید، سقف نرخ) با مجوز زیر است تا ترتیب خطاها درست باشد.
    """

    def authenticate(self, request):
        text = request.headers.get("X-API-Key", "").strip()
        if not text:
            auth = request.headers.get("Authorization", "")
            if auth.lower().startswith("bearer "):
                text = auth[7:].strip()
        request._api_key_text = text
        key = service.authenticate_key(text) if text else None
        if key is None:
            return None
        return key.user, key

    def authenticate_header(self, request):
        return "ApiKey"


class ApiKeyScheme(OpenApiAuthenticationExtension):
    target_class = ApiKeyAuthentication
    name = "ApiKeyAuth"

    def get_security_definition(self, auto_schema):
        return {"type": "apiKey", "in": "header", "name": "X-API-Key", "description": "کلید API اتصال بیرونی (nky_…)"}


class ApiKeyPermission(BasePermission):
    """کلید اصلی، اعتبار کلید، سقف نرخ، دامنه‌ی دسترسی نما و بسته بودن نوشتن در انقضای لایسنس."""

    def has_permission(self, request, view):
        if not service.enabled():
            raise service.IntegrationError("اتصال بیرونی در این سامانه فعال نیست.", "integrations_disabled", status_code=403)
        if "api_key" in request.query_params or "key" in request.query_params:
            raise service.IntegrationError("کلید API فقط در سرآیند فرستاده می‌شود، نه در نشانی.", "api_key_in_query", status_code=401)
        key = request.auth
        if key is None:
            service.audit_invalid_key(request)
            raise service.IntegrationError("کلید API نامعتبر است.", "invalid_api_key", status_code=401)
        if wait := service.check_rate(key):
            raise RateLimited(wait=wait)
        service.touch_key(key)
        scopes = getattr(view, "required_scopes", ())
        if scopes and not set(scopes) & set(key.scopes or []):
            raise service.IntegrationError("این کلید دامنه‌ی دسترسی این کار را ندارد.", "scope_denied", status_code=403)
        if getattr(view, "write_action", False) and service.license_expired():
            raise LicenseBlocked("اعتبار لایسنس سامانه تمام شده و فقط خواندن ممکن است.")
        return True


class ExternalView(APIView):
    authentication_classes = [ApiKeyAuthentication]
    permission_classes = [ApiKeyPermission]
    required_scopes: tuple = ()
    write_action = False

    @property
    def key(self):
        return self.request.auth


# ─── نمایش رکوردها ───────────────────────────────────────────────────────


def request_data(row: Request, *, with_data: bool = True) -> dict:
    steps = list(row.tasks.filter(status=Task.Status.OPEN).order_by("created_at", "pk").values_list("title", flat=True))
    body = {
        "id": row.pk,
        "number": row.number,
        "status": row.status,
        "status_label": row.get_status_display(),
        "current_steps": steps,
        "process": {"code": row.process.code, "title": row.process.title},
        "created_at": row.created_at,
        "submitted_at": row.submitted_at,
        "finished_at": row.finished_at,
        "updated_at": row.updated_at,
    }
    if with_data:
        body["data"] = row.data or {}
    return body


def submission_data(row: Submission) -> dict:
    return {
        "id": row.pk,
        "number": row.number,
        "status": row.status,
        "form": {"code": row.form.code, "title": row.form.title},
        "data": row.data or {},
        "submitted_at": row.submitted_at,
        "created_at": row.created_at,
    }


class ExternalProcessSerializer(serializers.Serializer):
    code = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField()
    form_code = serializers.CharField()
    form_title = serializers.CharField()


class ExternalFormRefSerializer(serializers.Serializer):
    code = serializers.CharField()
    title = serializers.CharField()


class ExternalProcessDetailSerializer(serializers.Serializer):
    code = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField()
    version = serializers.IntegerField()
    form = ExternalFormRefSerializer()
    definition = serializers.DictField()


class ExternalRequestSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    number = serializers.CharField()
    status = serializers.CharField()
    status_label = serializers.CharField()
    current_steps = serializers.ListField(child=serializers.CharField())
    process = ExternalFormRefSerializer()
    data = serializers.DictField()
    created_at = serializers.DateTimeField()
    submitted_at = serializers.DateTimeField(allow_null=True)
    finished_at = serializers.DateTimeField(allow_null=True)
    updated_at = serializers.DateTimeField()


class ExternalSubmitSerializer(serializers.Serializer):
    data = serializers.DictField(label="داده‌ی فرم")


class ExternalFormSerializer(serializers.Serializer):
    code = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField()


class ExternalFormDetailSerializer(serializers.Serializer):
    code = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField()
    version = serializers.IntegerField()
    definition = serializers.DictField()


class ExternalSubmissionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    number = serializers.CharField()
    status = serializers.CharField()
    form = ExternalFormRefSerializer()
    data = serializers.DictField()
    submitted_at = serializers.DateTimeField(allow_null=True)
    created_at = serializers.DateTimeField()


class ExternalPingSerializer(serializers.Serializer):
    status = serializers.CharField()
    key_name = serializers.CharField()
    scopes = serializers.ListField(child=serializers.CharField())


def _validation(exc: BusinessError) -> service.IntegrationError:
    return service.IntegrationError(str(exc.detail), "validation_error", status_code=400, fields=exc.fields)


def _payload_data(request) -> dict:
    data = request.data.get("data") if isinstance(request.data, dict) else None
    if not isinstance(data, dict):
        raise service.IntegrationError("داده‌ی فرم را در فیلد data بفرستید.", "validation_error", fields={"data": "داده‌ی فرم یک شیء JSON است."})
    return data


class PingView(ExternalView):
    @extend_schema(responses=ExternalPingSerializer)
    def get(self, request):
        return Response({"status": "ok", "key_name": self.key.name, "scopes": list(self.key.scopes or [])})


class ProcessListView(ExternalView):
    required_scopes = ("read", "start")

    @extend_schema(responses=ExternalProcessSerializer(many=True))
    def get(self, request):
        processes = workflow_service.startable_processes(request.user).select_related("form")
        if not self.key.all_processes:
            processes = processes.filter(pk__in=self.key.processes.values("pk"))
        rows = [
            {"code": p.code, "title": p.title, "description": p.description, "form_code": p.form.code, "form_title": p.form.title}
            for p in processes.order_by("title")
        ]
        return Response(ExternalProcessSerializer(rows, many=True).data)


class ProcessDetailView(ExternalView):
    required_scopes = ("read", "start")

    @extend_schema(responses=ExternalProcessDetailSerializer)
    def get(self, request, code):
        process = workflow_service.startable_processes(request.user).select_related("form").filter(code=code).first()
        if process is None or not service.key_allows_process(self.key, process):
            raise service.IntegrationError("فرایند پیدا نشد.", "not_found", status_code=404)
        version = process.current_version()
        body = {
            "code": process.code,
            "title": process.title,
            "description": process.description,
            "version": version.number,
            "form": {"code": process.form.code, "title": process.form.title},
            "definition": version.form_version.definition,
        }
        return Response(ExternalProcessDetailSerializer(body).data)


class ProcessRequestCreateView(ExternalView):
    required_scopes = ("start",)
    write_action = True

    @extend_schema(request=ExternalSubmitSerializer, responses={201: ExternalRequestSerializer})
    def post(self, request, code):
        process = Process.objects.select_related("form").filter(code=code, is_active=True).first()
        if process is None or process.current_version() is None:
            raise service.IntegrationError("فرایند پیدا نشد.", "not_found", status_code=404)
        if not service.key_allows_process(self.key, process):
            raise service.IntegrationError("این کلید اجازه‌ی این فرایند را ندارد.", "process_not_allowed", status_code=403)
        try:
            with transaction.atomic():
                row = workflow_service.start(process, request.user, _payload_data(request))
                ExternalRecord.objects.get_or_create(key=self.key, kind=ExternalRecord.Kind.REQUEST, subject_id=row.pk)
        except exceptions.PermissionDenied:
            raise service.IntegrationError("کاربر سامانه‌ای این کلید اجازه‌ی شروع این فرایند را ندارد.", "process_not_allowed", status_code=403) from None
        except BusinessError as exc:
            raise _validation(exc) from None
        return Response(ExternalRequestSerializer(request_data(row)).data, status=status.HTTP_201_CREATED)


def _readable_requests(key):
    own = ExternalRecord.objects.filter(key=key, kind=ExternalRecord.Kind.REQUEST).values("subject_id")
    allowed = Q(pk__in=own)
    if key.all_processes:
        return Request.objects.select_related("process").exclude(status=Request.Status.DRAFT)
    return Request.objects.select_related("process").filter(allowed | Q(process__in=key.processes.all())).exclude(status=Request.Status.DRAFT).distinct()


class RequestListView(ExternalView):
    required_scopes = ("read",)

    @extend_schema(responses=ExternalRequestSerializer(many=True))
    def get(self, request):
        rows = _readable_requests(self.key).order_by("-created_at", "-id")
        if status_filter := request.query_params.get("status"):
            rows = rows.filter(status=status_filter)
        if process_code := request.query_params.get("process"):
            rows = rows.filter(process__code=process_code)
        paginator = Pagination()
        page = paginator.paginate_queryset(rows, request, view=self)
        return paginator.get_paginated_response(ExternalRequestSerializer([request_data(row) for row in page], many=True).data)


class RequestDetailView(ExternalView):
    required_scopes = ("read",)

    @extend_schema(responses=ExternalRequestSerializer)
    def get(self, request, pk):
        row = _readable_requests(self.key).filter(pk=pk).first()
        if row is None:
            raise service.IntegrationError("درخواست پیدا نشد.", "not_found", status_code=404)
        return Response(ExternalRequestSerializer(request_data(row)).data)


class FormListView(ExternalView):
    required_scopes = ("read", "submit_form")

    @extend_schema(responses=ExternalFormSerializer(many=True))
    def get(self, request):
        rows = [{"code": f.code, "title": f.title, "description": f.description} for f in form_service.fillable_forms(request.user).order_by("title")]
        return Response(ExternalFormSerializer(rows, many=True).data)


class FormDetailView(ExternalView):
    required_scopes = ("read", "submit_form")

    @extend_schema(responses=ExternalFormDetailSerializer)
    def get(self, request, code):
        form = form_service.fillable_forms(request.user).filter(code=code).first()
        if form is None:
            raise service.IntegrationError("فرم پیدا نشد.", "not_found", status_code=404)
        version = form.current_version()
        body = {"code": form.code, "title": form.title, "description": form.description, "version": version.number, "definition": version.definition}
        return Response(ExternalFormDetailSerializer(body).data)


class FormSubmissionCreateView(ExternalView):
    required_scopes = ("submit_form",)
    write_action = True

    @extend_schema(request=ExternalSubmitSerializer, responses={201: ExternalSubmissionSerializer})
    def post(self, request, code):
        form = Form.objects.regular().filter(code=code, is_active=True).first()
        if form is None or form.current_version() is None:
            raise service.IntegrationError("فرم پیدا نشد.", "not_found", status_code=404)
        try:
            with transaction.atomic():
                row = form_service.save_submission(user=request.user, form=form, data=_payload_data(request), submit=True)
                ExternalRecord.objects.get_or_create(key=self.key, kind=ExternalRecord.Kind.SUBMISSION, subject_id=row.pk)
        except exceptions.PermissionDenied:
            raise service.IntegrationError("کاربر سامانه‌ای این کلید اجازه‌ی ثبت این فرم را ندارد.", "form_not_allowed", status_code=403) from None
        except BusinessError as exc:
            raise _validation(exc) from None
        return Response(ExternalSubmissionSerializer(submission_data(row)).data, status=status.HTTP_201_CREATED)


class SubmissionDetailView(ExternalView):
    required_scopes = ("read",)

    @extend_schema(responses=ExternalSubmissionSerializer)
    def get(self, request, pk):
        row = Submission.objects.select_related("form").filter(pk=pk, status=Submission.Status.SUBMITTED).first()
        own = row is not None and ExternalRecord.objects.filter(key=self.key, kind=ExternalRecord.Kind.SUBMISSION, subject_id=row.pk).exists()
        if row is None or not (own or form_service.can_view(request.user, row.form)):
            raise service.IntegrationError("ثبت فرم پیدا نشد.", "not_found", status_code=404)
        return Response(ExternalSubmissionSerializer(submission_data(row)).data)
