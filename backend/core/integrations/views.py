"""صفحه‌ی مدیریت اتصال بیرونی: تنظیمات، کلیدها، مقصدها و سابقه‌ی ارسال؛ فقط با integrations.manage."""

from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from core.accounts.models import User
from core.audit.models import AuditLog
from core.audit.service import record
from core.kernel.api import HasPerm
from core.workflow.models import Process

from . import service
from .models import EVENTS, SCOPES, ApiKey, ExternalCall, WebhookDelivery, WebhookDestination

SCOPE_LABELS = {"read": "خواندن وضعیت و داده", "start": "شروع درخواست فرایند", "submit_form": "ثبت فرم مستقل"}
EVENT_LABELS = {
    "request.created": "درخواست ساخته شد",
    "request.stage_changed": "مرحله‌ی درخواست عوض شد",
    "request.finished": "درخواست تمام شد (تأیید/رد/لغو)",
    "form.submitted": "ثبت فرم انجام شد",
}


class IntegrationConfigSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(label="اتصال بیرونی روشن است", default=False)
    rate_per_minute = serializers.IntegerField(label="سقف نرخ هر کلید در دقیقه", default=60, min_value=1, max_value=10000)
    webhook_max_attempts = serializers.IntegerField(label="سقف تلاش ارسال وب‌هوک", default=5, min_value=1, max_value=10)


class ApiKeySerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.username", read_only=True)
    scopes = serializers.ListField(child=serializers.CharField(), read_only=True)
    processes = serializers.PrimaryKeyRelatedField(many=True, read_only=True)
    process_titles = serializers.SerializerMethodField()

    class Meta:
        model = ApiKey
        fields = [
            "id",
            "name",
            "user",
            "user_name",
            "prefix",
            "scopes",
            "all_processes",
            "processes",
            "process_titles",
            "expires_at",
            "revoked_at",
            "last_used_at",
            "use_count",
            "created_at",
        ]
        read_only_fields = fields

    def get_process_titles(self, obj) -> list[str]:
        return [p.title for p in obj.processes.all()]


class ApiKeyCreateSerializer(serializers.Serializer):
    name = serializers.CharField(label="نام", max_length=150)
    user = serializers.PrimaryKeyRelatedField(label="کاربر سامانه‌ای", queryset=User.objects.filter(is_active=True))
    scopes = serializers.ListField(label="دامنه‌ی دسترسی", child=serializers.ChoiceField(choices=list(SCOPES)), min_length=1)
    all_processes = serializers.BooleanField(label="همه‌ی فرایندهای منتشرشده", default=False)
    processes = serializers.PrimaryKeyRelatedField(label="فرایندهای مجاز", queryset=Process.objects.all(), many=True, required=False, default=list)
    expires_at = serializers.DateTimeField(label="انقضا", required=False, allow_null=True, default=None)


class ApiKeyCreatedSerializer(ApiKeySerializer):
    # متن کامل کلید فقط در همین پاسخ ساخت/چرخش می‌آید و دیگر هیچ‌جا دیده نمی‌شود
    key = serializers.CharField(read_only=True)

    class Meta(ApiKeySerializer.Meta):
        fields = [*ApiKeySerializer.Meta.fields, "key"]
        read_only_fields = fields


class WebhookDestinationSerializer(serializers.ModelSerializer):
    events = serializers.ListField(child=serializers.CharField(), read_only=True)

    class Meta:
        model = WebhookDestination
        fields = ["id", "name", "url", "events", "include_data", "is_active", "is_internal", "created_at", "updated_at"]
        read_only_fields = ["id", "is_internal", "created_at", "updated_at"]


class WebhookDestinationCreateSerializer(serializers.Serializer):
    name = serializers.CharField(label="نام", max_length=150)
    url = serializers.URLField(label="نشانی", max_length=500)
    events = serializers.ListField(label="رویدادها", child=serializers.ChoiceField(choices=list(EVENTS)), min_length=1)
    include_data = serializers.BooleanField(label="همراه داده‌ی فرم", default=False)
    is_active = serializers.BooleanField(label="فعال", default=True)
    confirm_internal = serializers.BooleanField(label="تأیید مقصد داخلی", default=False, required=False)


class WebhookDestinationCreatedSerializer(WebhookDestinationSerializer):
    # راز امضا فقط در همین پاسخ ساخت/چرخش می‌آید
    secret = serializers.CharField(read_only=True)

    class Meta(WebhookDestinationSerializer.Meta):
        fields = [*WebhookDestinationSerializer.Meta.fields, "secret"]
        read_only_fields = fields


class WebhookDeliverySerializer(serializers.ModelSerializer):
    event_type = serializers.CharField(source="event.type", read_only=True)
    event_id = serializers.UUIDField(source="event.event_id", read_only=True)
    destination_name = serializers.CharField(source="destination.name", read_only=True)
    subject_kind = serializers.CharField(source="event.subject_kind", read_only=True)
    subject_id = serializers.IntegerField(source="event.subject_id", read_only=True)

    class Meta:
        model = WebhookDelivery
        fields = [
            "id",
            "event_type",
            "event_id",
            "destination",
            "destination_name",
            "subject_kind",
            "subject_id",
            "status",
            "attempts",
            "last_status_code",
            "last_error",
            "next_attempt_at",
            "delivered_at",
            "created_at",
        ]
        read_only_fields = fields


class IntegrationOptionSerializer(serializers.Serializer):
    code = serializers.CharField()
    label = serializers.CharField()


class IntegrationUserOptionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    username = serializers.CharField()
    name = serializers.CharField()


class IntegrationProcessOptionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    code = serializers.CharField()
    title = serializers.CharField()


class IntegrationOptionsSerializer(serializers.Serializer):
    users = IntegrationUserOptionSerializer(many=True)
    processes = IntegrationProcessOptionSerializer(many=True)
    scopes = IntegrationOptionSerializer(many=True)
    events = IntegrationOptionSerializer(many=True)


def _require_enabled() -> None:
    if not service.enabled():
        raise service.IntegrationError("اتصال بیرونی خاموش است؛ اول آن را روشن کنید.", "integrations_disabled", status_code=403)


class IntegrationConfigView(APIView):
    permission_classes = [HasPerm]
    perms = {"*": "integrations.manage"}
    # خاموش‌کردن اتصال در انقضای لایسنس هم باید ممکن باشد (اقدام ایمنی)؛ نوشتن v1 و وب‌هوک در انقضا بسته‌اند
    license_exempt = True

    @extend_schema(responses=IntegrationConfigSerializer)
    def get(self, request):
        return Response(IntegrationConfigSerializer(service.read_config()).data)

    @extend_schema(request=IntegrationConfigSerializer, responses=IntegrationConfigSerializer)
    def put(self, request):
        serializer = IntegrationConfigSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return Response(IntegrationConfigSerializer(service.write_config(request, serializer.validated_data)).data)


class IntegrationOptionsView(APIView):
    permission_classes = [HasPerm]
    perms = {"*": "integrations.manage"}

    @extend_schema(responses=IntegrationOptionsSerializer)
    def get(self, request):
        users = [
            {"id": u.pk, "username": u.username, "name": u.get_full_name() or u.username} for u in User.objects.filter(is_active=True).order_by("username")
        ]
        processes = [
            {"id": p.pk, "code": p.code, "title": p.title}
            for p in Process.objects.filter(is_active=True, versions__status="published").distinct().order_by("title")
        ]
        data = {
            "users": users,
            "processes": processes,
            "scopes": [{"code": code, "label": SCOPE_LABELS[code]} for code in SCOPES],
            "events": [{"code": code, "label": EVENT_LABELS[code]} for code in EVENTS],
        }
        return Response(IntegrationOptionsSerializer(data).data)


class ApiKeyListCreateView(APIView):
    permission_classes = [HasPerm]
    perms = {"*": "integrations.manage"}

    @extend_schema(responses=ApiKeySerializer(many=True))
    def get(self, request):
        keys = ApiKey.objects.select_related("user").prefetch_related("processes")
        return Response(ApiKeySerializer(keys, many=True).data)

    @extend_schema(request=ApiKeyCreateSerializer, responses={201: ApiKeyCreatedSerializer})
    def post(self, request):
        _require_enabled()
        serializer = ApiKeyCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        key, text = service.create_key(request, **serializer.validated_data)
        return Response(ApiKeyCreatedSerializer(key, context={"key": text}).data | {"key": text}, status=status.HTTP_201_CREATED)


class ApiKeyRevokeView(APIView):
    permission_classes = [HasPerm]
    perms = {"*": "integrations.manage"}

    @extend_schema(request=None, responses=ApiKeySerializer)
    def post(self, request, pk):
        key = ApiKey.objects.filter(pk=pk).first()
        if key is None:
            raise service.IntegrationError("کلید پیدا نشد.", "not_found", status_code=404)
        return Response(ApiKeySerializer(service.revoke_key(request, key)).data)


class ApiKeyRotateView(APIView):
    permission_classes = [HasPerm]
    perms = {"*": "integrations.manage"}

    @extend_schema(request=None, responses={201: ApiKeyCreatedSerializer})
    def post(self, request, pk):
        _require_enabled()
        key = ApiKey.objects.filter(pk=pk).first()
        if key is None:
            raise service.IntegrationError("کلید پیدا نشد.", "not_found", status_code=404)
        new_key, text = service.rotate_key(request, key)
        return Response(ApiKeyCreatedSerializer(new_key).data | {"key": text}, status=status.HTTP_201_CREATED)


class WebhookDestinationListCreateView(APIView):
    permission_classes = [HasPerm]
    perms = {"*": "integrations.manage"}

    @extend_schema(responses=WebhookDestinationSerializer(many=True))
    def get(self, request):
        return Response(WebhookDestinationSerializer(WebhookDestination.objects.all(), many=True).data)

    @extend_schema(request=WebhookDestinationCreateSerializer, responses={201: WebhookDestinationCreatedSerializer})
    def post(self, request):
        _require_enabled()
        serializer = WebhookDestinationCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        destination, secret = service.create_destination(request, **serializer.validated_data)
        return Response(WebhookDestinationCreatedSerializer(destination).data | {"secret": secret}, status=status.HTTP_201_CREATED)


class WebhookDestinationDetailView(APIView):
    permission_classes = [HasPerm]
    perms = {"*": "integrations.manage"}

    @extend_schema(request=WebhookDestinationCreateSerializer, responses=WebhookDestinationSerializer)
    def patch(self, request, pk):
        destination = WebhookDestination.objects.filter(pk=pk).first()
        if destination is None:
            raise service.IntegrationError("مقصد پیدا نشد.", "not_found", status_code=404)
        serializer = WebhookDestinationCreateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        confirm_internal = values.pop("confirm_internal", destination.is_internal)
        if "url" in values and values["url"] != destination.url:
            destination.is_internal = service.validate_destination(values["url"], confirm_internal)
        for name, value in values.items():
            setattr(destination, name, value)
        destination.save()
        record(request, AuditLog.Action.UPDATE, destination, {"url": {"label": "نشانی", "old": "", "new": destination.url}})
        return Response(WebhookDestinationSerializer(destination).data)

    @extend_schema(request=None, responses={204: None})
    def delete(self, request, pk):
        destination = WebhookDestination.objects.filter(pk=pk).first()
        if destination is None:
            raise service.IntegrationError("مقصد پیدا نشد.", "not_found", status_code=404)
        record(request, AuditLog.Action.DELETE, destination, {"url": {"label": "نشانی", "old": destination.url, "new": ""}})
        destination.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class WebhookDestinationRotateSecretView(APIView):
    permission_classes = [HasPerm]
    perms = {"*": "integrations.manage"}

    @extend_schema(request=None, responses=WebhookDestinationCreatedSerializer)
    def post(self, request, pk):
        destination = WebhookDestination.objects.filter(pk=pk).first()
        if destination is None:
            raise service.IntegrationError("مقصد پیدا نشد.", "not_found", status_code=404)
        secret = service.rotate_secret(request, destination)
        return Response(WebhookDestinationCreatedSerializer(destination).data | {"secret": secret})


class WebhookDeliveryListView(APIView):
    permission_classes = [HasPerm]
    perms = {"*": "integrations.manage"}

    @extend_schema(responses=WebhookDeliverySerializer(many=True))
    def get(self, request):
        deliveries = WebhookDelivery.objects.select_related("event", "destination")
        if status_filter := request.query_params.get("status"):
            deliveries = deliveries.filter(status=status_filter)
        if destination := request.query_params.get("destination"):
            deliveries = deliveries.filter(destination_id=destination)
        return Response(WebhookDeliverySerializer(deliveries[:200], many=True).data)


class WebhookDeliveryResendView(APIView):
    permission_classes = [HasPerm]
    perms = {"*": "integrations.manage"}

    @extend_schema(request=None, responses=WebhookDeliverySerializer)
    def post(self, request, pk):
        _require_enabled()
        delivery = WebhookDelivery.objects.select_related("event", "destination").filter(pk=pk).first()
        if delivery is None:
            raise service.IntegrationError("ارسال پیدا نشد.", "not_found", status_code=404)
        return Response(WebhookDeliverySerializer(service.resend(request, delivery)).data)


class ExternalCallSerializer(serializers.ModelSerializer):
    """سابقه‌ی فراخوانی بیرونی اقدام فرایند برای صفحه‌ی «اتصال بیرونی»."""

    status_label = serializers.CharField(source="get_status_display", read_only=True)
    process_title = serializers.CharField(source="request.process.title", read_only=True)
    request_number = serializers.CharField(source="request.number", read_only=True)

    class Meta:
        model = ExternalCall
        fields = [
            "id",
            "call_id",
            "request",
            "request_number",
            "process_title",
            "destination",
            "destination_name",
            "title",
            "status",
            "status_label",
            "attempts",
            "last_status_code",
            "last_error",
            "next_attempt_at",
            "delivered_at",
            "created_at",
        ]
        read_only_fields = fields


class ExternalCallListView(APIView):
    permission_classes = [HasPerm]
    perms = {"*": "integrations.manage"}

    @extend_schema(responses=ExternalCallSerializer(many=True))
    def get(self, request):
        calls = ExternalCall.objects.select_related("request__process")
        if status_filter := request.query_params.get("status"):
            calls = calls.filter(status=status_filter)
        return Response(ExternalCallSerializer(calls[:200], many=True).data)


class ExternalCallResendView(APIView):
    permission_classes = [HasPerm]
    perms = {"*": "integrations.manage"}

    @extend_schema(request=None, responses=ExternalCallSerializer)
    def post(self, request, pk):
        _require_enabled()
        call = ExternalCall.objects.select_related("request__process").filter(pk=pk).first()
        if call is None:
            raise service.IntegrationError("فراخوانی پیدا نشد.", "not_found", status_code=404)
        return Response(ExternalCallSerializer(service.resend_call(request, call)).data)
