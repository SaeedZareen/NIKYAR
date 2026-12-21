import re

from django.db import transaction
from django.db.models import Count, Max, OuterRef, Q
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field, inline_serializer
from rest_framework import filters, generics, mixins, serializers, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from core.accounts.models import Role, User
from core.audit.models import AuditLog
from core.audit.service import AuditedModelViewSet, record
from core.forms.models import Form, FormVersion
from core.kernel.api import BusinessError, HasPerm, MultiValueFilter
from core.kernel.fields import JalaliDateField
from core.kernel.registry import role_slots, slot_modules, workflow_actions
from core.licensing.service import module_enabled
from core.lookups.models import LookupItem
from core.numbering.pattern import validate as validate_pattern

from . import bpmn, discussion, inbox, manage, performance, quick, ready, service, tracking
from .models import Process, ProcessVersion, Request, RequestComment, Task

CATEGORY_LIST = "process-category"


class ProcessSerializer(serializers.ModelSerializer):
    category = serializers.PrimaryKeyRelatedField(queryset=LookupItem.objects.filter(list__code=CATEGORY_LIST), allow_null=True, required=False, label="دسته")
    category_title = serializers.CharField(source="category.title", read_only=True, default="")
    form = serializers.PrimaryKeyRelatedField(
        queryset=Form.objects.regular(), label="فرم اصلی", error_messages={"null": "فرم اصلی را انتخاب کنید.", "required": "فرم اصلی را انتخاب کنید."}
    )
    form_title = serializers.CharField(source="form.title", read_only=True)
    published_version = serializers.IntegerField(read_only=True, allow_null=True, help_text="شماره‌ی آخرین نسخه‌ی منتشرشده؛ null یعنی هنوز منتشر نشده.")
    draft_version = serializers.IntegerField(read_only=True, allow_null=True, help_text="شناسه‌ی نسخه‌ی پیش‌نویس باز؛ null یعنی پیش‌نویسی نیست.")
    request_count = serializers.IntegerField(read_only=True)
    start_roles = serializers.PrimaryKeyRelatedField(queryset=Role.objects.all(), many=True, required=False, label="نقش‌های شروع‌کننده")
    admin_roles = serializers.PrimaryKeyRelatedField(queryset=Role.objects.all(), many=True, required=False, label="مدیران فرایند")
    on_behalf_roles = serializers.PrimaryKeyRelatedField(queryset=Role.objects.all(), many=True, required=False, label="ثبت به نام دیگری")

    class Meta:
        model = Process
        fields = [
            "id",
            "code",
            "title",
            "description",
            "category",
            "category_title",
            "form",
            "form_title",
            "is_active",
            "start_by_everyone",
            "public_tracking",
            "start_roles",
            "admin_roles",
            "on_behalf_roles",
            "number_pattern",
            "number_reset",
            "published_version",
            "draft_version",
            "request_count",
        ]

    def validate_code(self, value):
        if self.instance is not None and value != self.instance.code:
            raise serializers.ValidationError("شناسه پس از ساخت تغییر نمی‌کند.")
        return value

    def validate(self, attrs):
        pattern = attrs.get("number_pattern", getattr(self.instance, "number_pattern", ""))
        reset = attrs.get("number_reset", getattr(self.instance, "number_reset", "year"))
        if pattern:
            try:
                validate_pattern(pattern, reset)
            except serializers.ValidationError as exc:
                raise serializers.ValidationError({"number_pattern": exc.detail["pattern"]}) from exc
        return attrs

    def validate_form(self, value):
        if value.current_version() is None:
            raise serializers.ValidationError("این فرم هنوز منتشر نشده است؛ ابتدا آن را در فرم‌ساز منتشر کنید.")
        return value


class ProcessVersionSerializer(serializers.ModelSerializer):
    published_by_name = serializers.CharField(source="published_by.title", read_only=True, default="")

    class Meta:
        model = ProcessVersion
        fields = ["id", "process", "number", "status", "created_at", "published_at", "published_by_name"]
        read_only_fields = fields


class ProcessVersionDetailSerializer(ProcessVersionSerializer):
    problems = serializers.SerializerMethodField(
        help_text="ایرادهای انتشار به ازای شناسه‌ی عنصر BPMN (یا «bpmn»/«form» برای کل فرایند)؛ خالی یعنی آماده‌ی انتشار."
    )

    class Meta(ProcessVersionSerializer.Meta):
        fields = [*ProcessVersionSerializer.Meta.fields, "bpmn", "problems"]
        read_only_fields = [f for f in fields if f != "bpmn"]

    def get_problems(self, obj) -> dict[str, str]:
        return service.problems(obj) if obj.status == ProcessVersion.Status.DRAFT else {}

    def validate_bpmn(self, value):
        if self.instance.status != ProcessVersion.Status.DRAFT:
            raise BusinessError("نسخه‌ی منتشرشده تغییر نمی‌کند؛ پیش‌نویس تازه بسازید.")
        bpmn.parse_xml(value)  # فقط خوانا بودن؛ ایرادهای طراحی در problems می‌آیند تا ذخیره‌ی خودکار متوقف نشود
        return value


class ActionTypeSerializer(serializers.Serializer):
    code = serializers.CharField()
    title = serializers.CharField()
    params = serializers.ListField(child=serializers.DictField(), help_text="پارامترهای ویرایشگر عمومی اقدام ماژول (خالی برای اقدام‌های هسته)")


class RoleSlotSerializer(serializers.Serializer):
    code = serializers.CharField()
    title = serializers.CharField()


class ReadyProcessSerializer(serializers.Serializer):
    code = serializers.CharField()
    title = serializers.CharField()
    description = serializers.CharField()
    group = serializers.CharField()
    process = serializers.IntegerField(allow_null=True, help_text="فرایند نصب‌شده (برای ویرایش در فرایندساز)")
    active = serializers.BooleanField()


class ReadyActiveSerializer(serializers.Serializer):
    active = serializers.BooleanField()


class FormOptionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField()


class ProcessCopySerializer(serializers.Serializer):
    code = serializers.CharField(max_length=40, label="شناسه")

    def validate_code(self, value):
        if not re.match(r"^[a-z][a-z0-9-]{1,39}$", value):
            raise serializers.ValidationError("شناسه با حرف کوچک لاتین شروع می‌شود و فقط حرف کوچک لاتین، رقم و - دارد.")
        if Process.objects.filter(code=value).exists():
            raise serializers.ValidationError("این شناسه برای فرایند دیگری استفاده شده است.")
        return value


class TargetFormFieldSerializer(serializers.Serializer):
    id = serializers.CharField()
    label = serializers.CharField()
    type = serializers.CharField()
    required = serializers.BooleanField()


class ExternalDestinationSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    is_active = serializers.BooleanField()


class TargetFormSerializer(serializers.Serializer):
    code = serializers.CharField()
    title = serializers.CharField()
    fields = TargetFormFieldSerializer(many=True)


class ProcessViewSet(AuditedModelViewSet):
    """فرایندها برای طراحان (فرایندساز)."""

    serializer_class = ProcessSerializer
    permission_classes = [HasPerm]
    perms = {"*": service.DESIGN}
    filter_backends = [MultiValueFilter]
    filter_fields = {"is_active": "is_active", "category": "category_id"}
    lookup_value_regex = r"\d+"
    pagination_class = None

    def get_queryset(self):
        drafts = ProcessVersion.objects.filter(process=OuterRef("pk"), status=ProcessVersion.Status.DRAFT)
        return (
            Process.objects.select_related("category", "form")
            .annotate(
                published_version=Max("versions__number", filter=Q(versions__status=ProcessVersion.Status.PUBLISHED)),
                draft_version=drafts.values("pk")[:1],
                request_count=Count("requests", distinct=True),
            )
            .order_by("title")
        )

    @transaction.atomic
    def perform_create(self, serializer):
        super().perform_create(serializer)
        service.create(serializer.instance)
        service.sync_numbering(serializer.instance)
        serializer.instance = self.get_queryset().get(pk=serializer.instance.pk)

    @transaction.atomic
    def perform_update(self, serializer):
        super().perform_update(serializer)
        service.sync_numbering(serializer.instance)
        serializer.instance = self.get_queryset().get(pk=serializer.instance.pk)

    def perform_destroy(self, instance):
        if instance.requests.exists():
            raise BusinessError("این فرایند درخواست دارد و حذف نمی‌شود؛ آن را غیرفعال کنید.")
        super().perform_destroy(instance)

    @extend_schema(responses=FormOptionSerializer(many=True))
    @action(detail=False, url_path="form-options")
    def form_options(self, request):
        """فرم‌های منتشرشده برای انتخاب «فرم اصلی»."""
        forms = Form.objects.regular().filter(versions__status=FormVersion.Status.PUBLISHED).distinct().order_by("title")
        return Response([{"id": f.pk, "title": f.title} for f in forms])

    @extend_schema(responses=TargetFormSerializer(many=True))
    @action(detail=False, url_path="target-forms")
    def target_forms(self, request):
        """فرم‌های منتشرشده با فیلدهایشان، برای اقدام «ثبت در فرم دیگر»."""
        from core.forms import engine as form_engine

        rows = []
        for form in Form.objects.regular().filter(versions__status=FormVersion.Status.PUBLISHED).distinct().order_by("title"):
            definition = form.current_version().definition
            fields = [
                {"id": f["id"], "label": f.get("label", f["id"]), "type": f["type"], "required": bool(f.get("required"))}
                for f in form_engine.value_fields(definition)
            ]
            rows.append({"code": form.code, "title": form.title, "fields": fields})
        return Response(rows)

    @extend_schema(responses=ExternalDestinationSerializer(many=True))
    @action(detail=False, url_path="external-destinations")
    def external_destinations(self, request):
        """مقصدهای تعریف‌شده‌ی سازمان برای اقدام «فراخوانی بیرونی»؛ فقط نام و فعال بودن، بی نشانی و راز."""
        from core.integrations.models import WebhookDestination

        rows = [{"id": d.pk, "name": d.name, "is_active": d.is_active} for d in WebhookDestination.objects.all()]
        return Response(rows)

    @extend_schema(responses=ActionTypeSerializer(many=True))
    @action(detail=False, url_path="action-types")
    def action_types(self, request):
        """اقدام‌های خودکار رجیستری (هسته و ماژول‌ها) برای پانل ویژگی‌ها."""
        return Response([{"code": a.code, "title": a.title, "params": list(a.params)} for a in workflow_actions().values()])

    @extend_schema(responses=RoleSlotSerializer(many=True))
    @action(detail=False, url_path="role-slots")
    def role_slots(self, request):
        """نقش‌هایی که در تنظیمات تعیین می‌شوند (گیرنده‌ی «نقش تعیین‌شده در تنظیمات»)."""
        return Response([{"code": s.code, "title": s.title} for code, s in role_slots().items() if module_enabled(slot_modules().get(code))])

    @extend_schema(responses={200: {"type": "object", "additionalProperties": True}})
    @action(detail=True, url_path="form-definition")
    def form_definition(self, request, pk=None):
        """تعریف آخرین نسخه‌ی منتشرشده‌ی فرم اصلی (فیلدها برای گیرنده، دسترسی و شرط‌ها)."""
        version = self.get_object().form.current_version()
        return Response(version.definition if version else {"sections": []})

    @extend_schema(request=None, responses=ProcessSerializer)
    @action(detail=False, methods=["post"], url_path="from-template")
    def from_template(self, request):
        """الگوی «درخواست خرید سه‌مرحله‌ای» با فرم «درخواست خرید»."""
        with transaction.atomic():
            process = service.from_template(request.user)
            record(request, AuditLog.Action.CREATE, process)
        return Response(ProcessSerializer(self.get_queryset().get(pk=process.pk)).data, status=201)

    @extend_schema(request=None, responses=ProcessVersionDetailSerializer)
    @action(detail=True, methods=["post"], url_path="new-draft")
    def new_draft(self, request, pk=None):
        """پیش‌نویس تازه از آخرین نسخه (یا همان پیش‌نویس موجود)."""
        with transaction.atomic():
            version = service.new_draft(self.get_object())
            record(request, AuditLog.Action.CREATE, version)
        return Response(ProcessVersionDetailSerializer(version).data)

    @extend_schema(request=ProcessCopySerializer, responses=ProcessSerializer)
    @action(detail=True, methods=["post"])
    def copy(self, request, pk=None):
        params = ProcessCopySerializer(data=request.data)
        params.is_valid(raise_exception=True)
        with transaction.atomic():
            clone = service.copy(self.get_object(), params.validated_data["code"])
            record(request, AuditLog.Action.CREATE, clone)
        return Response(ProcessSerializer(self.get_queryset().get(pk=clone.pk)).data, status=201)


class ProcessVersionViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    """
    نسخه‌های فرایند. ویرایش فقط روی پیش‌نویس (فایل BPMN)؛ ذخیره‌های پیاپی فرایندساز در سوابق ثبت نمی‌شوند،
    انتشار ثبت می‌شود. هر پاسخ جزئیات، ایرادهای انتشار (problems) را دارد.
    """

    queryset = ProcessVersion.objects.select_related("process__form", "published_by")
    permission_classes = [HasPerm]
    perms = {"*": service.DESIGN}
    filter_backends = [MultiValueFilter]
    filter_fields = {"process": "process_id", "status": "status"}
    pagination_class = None
    http_method_names = ["get", "patch", "post", "head", "options"]

    def get_serializer_class(self):
        return ProcessVersionSerializer if self.action == "list" else ProcessVersionDetailSerializer

    @extend_schema(request=None, responses=ProcessVersionDetailSerializer)
    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        """انتشار پیش‌نویس؛ از این پس درخواست‌های تازه با همین نسخه شروع می‌شوند."""
        with transaction.atomic():
            version = service.publish(self.get_object(), request.user)
            record(request, AuditLog.Action.UPDATE, version, {"status": {"label": "وضعیت", "old": "پیش‌نویس", "new": "منتشرشده"}})
        return Response(ProcessVersionDetailSerializer(version).data)


class ProcessLookupSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField()


class ProcessLookupView(generics.ListAPIView):
    """عنوان فرایندهای فعال برای انتخاب (مثلاً جانشینی ویژه‌ی چند فرایند)؛ برای هر کاربر واردشده."""

    permission_classes = [HasPerm]
    perms = {"*": None}
    serializer_class = ProcessLookupSerializer
    pagination_class = None

    def list(self, request, *args, **kwargs):
        return Response([{"id": p.pk, "title": p.title} for p in Process.objects.filter(is_active=True).order_by("title")])


# ─── شروع درخواست ───────────────────────────────────────────────────────


class StartableProcessSerializer(serializers.ModelSerializer):
    category_title = serializers.CharField(source="category.title", read_only=True, default="")

    class Meta:
        model = Process
        fields = ["id", "title", "description", "category_title"]


class StartContextSerializer(serializers.Serializer):
    """آنچه صفحه‌ی پر کردن لازم دارد: تعریف فرم اصلی و دو طرح اعتبارسنجی (ارسال و پیش‌نویس)."""

    process = serializers.IntegerField()
    title = serializers.CharField()
    description = serializers.CharField(allow_blank=True)
    definition = serializers.DictField()
    schema = serializers.DictField()
    draft_schema = serializers.DictField()
    on_behalf = serializers.BooleanField(help_text="کاربر می‌تواند درخواست را به نام دیگری ثبت کند")


class StartViewSet(viewsets.ReadOnlyModelViewSet):
    """فرایندهایی که کاربر اجازه‌ی شروعشان را دارد («درخواست جدید») و زمینه‌ی پر کردن فرم هر کدام."""

    permission_classes = [HasPerm]
    perms = {"*": None}
    serializer_class = StartableProcessSerializer
    pagination_class = None

    def get_queryset(self):
        return service.startable_processes(self.request.user).select_related("category").order_by("category__order", "title")

    @extend_schema(responses=StartContextSerializer)
    def retrieve(self, request, *args, **kwargs):
        return Response(service.start_context(self.get_object(), request.user))


class RequestSerializer(serializers.ModelSerializer):
    process_title = serializers.CharField(source="process.title", read_only=True)
    requester_name = serializers.CharField(source="requester.title", read_only=True)
    created_by_name = serializers.CharField(source="created_by.title", read_only=True, default="")
    status_label = serializers.CharField(source="get_status_display", read_only=True)
    data = serializers.DictField(read_only=True)

    current_step = serializers.SerializerMethodField(help_text="عنوان مرحله‌های منتظر (درخواست در جریان)")
    tracking_code = serializers.SerializerMethodField(help_text="کد پیگیری عمومی؛ فقط در پاسخ همان ارسال نهایی که صادر شده، وگرنه خالی (متن کد ذخیره نمی‌شود)")

    class Meta:
        model = Request
        fields = [
            "id",
            "process",
            "process_title",
            "number",
            "status",
            "status_label",
            "requester",
            "requester_name",
            "created_by",
            "created_by_name",
            "data",
            "created_at",
            "updated_at",
            "submitted_at",
            "finished_at",
            "current_step",
            "tracking_code",
        ]
        read_only_fields = fields

    def get_tracking_code(self, obj) -> str:
        return getattr(obj, "_tracking_code", "")

    def get_current_step(self, obj) -> str:
        return "، ".join(t.title for t in obj.tasks.all() if t.status == Task.Status.OPEN)


class RequestDetailSerializer(RequestSerializer):
    context = serializers.SerializerMethodField(help_text="زمینه‌ی پر کردن فرم (فقط پیش‌نویس)")

    class Meta(RequestSerializer.Meta):
        fields = [*RequestSerializer.Meta.fields, "context"]
        read_only_fields = fields

    @extend_schema_field(StartContextSerializer(allow_null=True))
    def get_context(self, obj):
        if obj.status != Request.Status.DRAFT or obj.process.current_version() is None:
            return None
        return service.start_context(obj.process, self.context["request"].user)


class RequestWriteSerializer(serializers.Serializer):
    process = serializers.PrimaryKeyRelatedField(queryset=Process.objects.all(), required=False, help_text="فقط هنگام ایجاد")
    data = serializers.DictField()
    submit = serializers.BooleanField(default=False, help_text="false: ذخیره‌ی پیش‌نویس؛ true: ارسال و شروع فرایند")
    requester = serializers.PrimaryKeyRelatedField(
        queryset=User.objects.filter(is_active=True), required=False, allow_null=True, help_text="ثبت به نام دیگری (با مجوز همان فرایند)"
    )


class TaskEventSerializer(serializers.Serializer):
    kind = serializers.CharField()
    kind_label = serializers.CharField()
    step = serializers.CharField()
    actor = serializers.CharField()
    on_behalf_of = serializers.CharField()
    decision = serializers.CharField()
    comment = serializers.CharField()
    at = serializers.DateTimeField()


class TrackTaskSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField()
    candidates = serializers.ListField(child=serializers.CharField())
    mine = serializers.BooleanField(help_text="کار منتظر خود کاربر است (مثلاً «اصلاح درخواست» پس از بازگشت)")
    due_at = serializers.DateTimeField(allow_null=True)
    overdue = serializers.BooleanField()


class ApprovalSerializer(serializers.Serializer):
    step = serializers.CharField()
    actor = serializers.CharField()
    on_behalf_of = serializers.CharField()
    decision = serializers.CharField()
    comment = serializers.CharField()
    at = serializers.DateTimeField()
    signature = serializers.CharField(help_text="شناسه‌ی فایل امضای «حساب من» تأییدکننده؛ خالی یعنی ثبت نشده")


class ManageStepSerializer(serializers.Serializer):
    element = serializers.CharField()
    title = serializers.CharField()


class PublicTrackingSerializer(serializers.Serializer):
    enabled = serializers.BooleanField(help_text="پیگیری عمومی این فرایند روشن است")
    active = serializers.BooleanField(help_text="کد فعال دارد")
    code = serializers.CharField(help_text="متن کد؛ فقط برای خود متقاضی/ثبت‌کننده")
    issued_at = serializers.DateTimeField(allow_null=True)
    expires_at = serializers.DateTimeField(allow_null=True, help_text="انقضا پس از پایان درخواست؛ در جریان خالی")


class TrackingCodeSerializer(serializers.Serializer):
    code = serializers.CharField()


class ExternalCallStateSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField()
    destination_name = serializers.CharField()
    status = serializers.CharField()
    status_label = serializers.CharField()
    attempts = serializers.IntegerField()
    last_status_code = serializers.IntegerField(allow_null=True)
    last_error = serializers.CharField()
    created_at = serializers.DateTimeField()
    delivered_at = serializers.DateTimeField(allow_null=True)


class RequestTrackSerializer(RequestSerializer):
    """درخواست با زمینه‌ی صفحه‌ی پیگیری (tracking.context)."""

    definition = serializers.DictField()
    bpmn = serializers.CharField()
    done = serializers.ListField(child=serializers.CharField(), help_text="عنصرهای انجام‌شده‌ی نمودار")
    active = serializers.ListField(child=serializers.CharField(), help_text="عنصرهای جاری نمودار")
    waiting = TrackTaskSerializer(many=True)
    history = TaskEventSerializer(many=True)
    approvals = ApprovalSerializer(many=True)
    can_cancel = serializers.BooleanField()
    can_manage = serializers.BooleanField(help_text="کاربر این درخواست در جریان را مدیریت می‌کند")
    public_tracking = PublicTrackingSerializer(help_text="کد پیگیری عمومی (6.9)")
    external_calls = ExternalCallStateSerializer(many=True, help_text="فراخوانی‌های بیرونی این درخواست (6.10 گام دوم)")
    steps = ManageStepSerializer(many=True, help_text="مرحله‌های گذشته برای «ارسال به مرحله»")

    class Meta(RequestSerializer.Meta):
        fields = [
            *RequestSerializer.Meta.fields,
            "definition",
            "bpmn",
            "done",
            "active",
            "waiting",
            "history",
            "approvals",
            "can_cancel",
            "can_manage",
            "public_tracking",
            "external_calls",
            "steps",
        ]
        read_only_fields = fields


class ManageActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=[("reassign", "ارجاع دوباره"), ("move", "ارسال به مرحله"), ("restart", "شروع دوباره"), ("cancel", "لغو")])
    reason = serializers.CharField(allow_blank=True, max_length=500)
    task = serializers.IntegerField(required=False, help_text="reassign: کار منتظر")
    users = serializers.ListField(child=serializers.IntegerField(), required=False, help_text="reassign: گیرنده‌های تازه")
    element = serializers.CharField(required=False, help_text="move: شناسه‌ی مرحله")


class CancelRequestSerializer(serializers.Serializer):
    reason = serializers.CharField(required=False, allow_blank=True, default="", max_length=500)


class RequestViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """
    درخواست‌هایی که کاربر ثبت کرده یا به نامش ثبت شده. پیش‌نویس فقط برای پرکننده‌اش دیده، ویرایش و حذف می‌شود.
    پیگیری (`track/`، `cancel/`) برای همه‌ی شرکت‌کنندگان درخواست است (tracking.py)؛ کارتابل در TaskViewSet.
    """

    queryset = Request.objects.all()
    permission_classes = [HasPerm]
    perms = {"*": None}
    filter_backends = [MultiValueFilter]
    filter_fields = {"status": "status", "process": "process_id"}

    def get_queryset(self):
        user = self.request.user
        mine = Request.objects.select_related("process", "requester", "created_by").prefetch_related("tasks")
        return mine.filter(Q(created_by=user) | (Q(requester=user) & ~Q(status=Request.Status.DRAFT))).order_by("-updated_at")

    def get_serializer_class(self):
        return RequestDetailSerializer if self.action == "retrieve" else RequestSerializer

    def _tracked(self) -> Request:
        """درخواست برای پیگیری: درخواست‌دهنده و شرکت‌کنندگان (همان دسترسی گفت‌وگو)؛ نه پیش‌نویس."""
        request = Request.objects.select_related("process", "requester", "created_by", "version__form_version").filter(pk=self.kwargs["pk"]).first()
        if request is None or not discussion.can_discuss(self.request.user, request):
            raise NotFound()
        return request

    @extend_schema(responses=RequestTrackSerializer)
    @action(detail=True)
    def track(self, request, pk=None):
        from core.public.service import tracking_state

        target = self._tracked()
        state = tracking_state(target, request.user)
        return Response({**RequestSerializer(target).data, **tracking.context(target, request.user), "public_tracking": state})

    @extend_schema(request=None, responses=TrackingCodeSerializer)
    @action(detail=True, methods=["post"], url_path="tracking-code")
    def tracking_code(self, request, pk=None):
        """صدور دوباره‌ی کد پیگیری عمومی به دست خود متقاضی/ثبت‌کننده؛ کد قبلی باطل می‌شود."""
        from core.public.service import reissue_tracking

        target = self._tracked()
        if request.user.pk not in (target.requester_id, target.created_by_id):
            raise NotFound()
        return Response({"code": reissue_tracking(target)})

    @extend_schema(request=ManageActionSerializer, responses=RequestTrackSerializer)
    @action(detail=True, methods=["post"])
    def manage(self, request, pk=None):
        """کار مدیر روی درخواست در جریان: reassign (task، users)، move (element)، restart، cancel؛ همه با دلیل."""
        params = ManageActionSerializer(data=request.data)
        params.is_valid(raise_exception=True)
        data, target = params.validated_data, self._tracked()
        kind, reason = data["action"], data["reason"]
        if kind == "reassign":
            people = list(User.objects.filter(pk__in=data.get("users") or []))
            manage.reassign(target, request.user, data.get("task") or 0, people, reason)
        elif kind == "move":
            manage.move_to(target, request.user, data.get("element", ""), reason)
        elif kind == "restart":
            manage.restart(target, request.user, reason)
        else:
            manage.cancel(target, request.user, reason)
        record(request, AuditLog.Action.UPDATE, target)
        return self.track(request, pk)

    @extend_schema(request=CancelRequestSerializer, responses=RequestTrackSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        params = CancelRequestSerializer(data=request.data)
        params.is_valid(raise_exception=True)
        target = tracking.cancel(self._tracked(), request.user, params.validated_data["reason"])
        record(request, AuditLog.Action.UPDATE, target)
        return self.track(request, pk)

    @extend_schema(request=RequestWriteSerializer, responses={201: RequestSerializer})
    def create(self, request, *args, **kwargs):
        params = self._params(request)
        if params.get("process") is None:
            raise BusinessError("فرایند مشخص نشده است.", {"process": "فرایند را انتخاب کنید."})
        saved = service.save_request(
            user=request.user, process=params["process"], data=params["data"], submit=params["submit"], requester=params.get("requester")
        )
        self._audit(request, saved)
        return Response(RequestSerializer(saved).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=RequestWriteSerializer, responses=RequestSerializer)
    def partial_update(self, request, *args, **kwargs):
        params = self._params(request)
        saved = service.save_request(
            user=request.user, request=self.get_object(), data=params["data"], submit=params["submit"], requester=params.get("requester")
        )
        self._audit(request, saved)
        return Response(RequestSerializer(saved).data)

    def perform_destroy(self, instance):
        service.delete_draft(self.request.user, instance)

    @staticmethod
    def _params(request) -> dict:
        serializer = RequestWriteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        return serializer.validated_data

    @staticmethod
    def _audit(request, saved):
        # پیش‌نویس‌ها (ذخیره‌ی خودکار) ثبت نمی‌شوند؛ ارسال در سوابق می‌آید.
        if saved.status != Request.Status.DRAFT:
            record(request, AuditLog.Action.CREATE, saved)


# ─── کارتابل ────────────────────────────────────────────────────────────

DONE_LIMIT = 500
MANAGE_LIMIT = 1000


class InboxTaskSerializer(serializers.ModelSerializer):
    request = serializers.IntegerField(source="request_id", read_only=True)
    number = serializers.CharField(source="request.number", read_only=True)
    process_title = serializers.CharField(source="request.process.title", read_only=True)
    requester_name = serializers.CharField(source="request.requester.title", read_only=True)
    group = serializers.SerializerMethodField(help_text="کار گروهی (چند گیرنده)")
    claimed_by_name = serializers.SerializerMethodField()
    on_behalf_of_name = serializers.SerializerMethodField()
    decision_label = serializers.SerializerMethodField()
    overdue = serializers.SerializerMethodField()
    status_label = serializers.CharField(source="get_status_display", read_only=True)

    class Meta:
        model = Task
        fields = [
            "id",
            "title",
            "status",
            "status_label",
            "request",
            "number",
            "process_title",
            "requester_name",
            "group",
            "claimed_by_name",
            "on_behalf_of_name",
            "decision",
            "decision_label",
            "comment",
            "created_at",
            "completed_at",
            "due_at",
            "overdue",
        ]
        read_only_fields = fields

    def get_overdue(self, obj) -> bool:
        """کار باز که مهلتش گذشته است."""
        return obj.status == Task.Status.OPEN and obj.due_at is not None and obj.due_at <= timezone.now()

    def get_group(self, obj) -> bool:
        count = getattr(obj, "candidate_count", None)
        return (count if count is not None else obj.candidates.count()) > 1

    def get_claimed_by_name(self, obj) -> str:
        return str(obj.claimed_by) if obj.claimed_by_id else ""

    def get_on_behalf_of_name(self, obj) -> str:
        return str(obj.on_behalf_of) if obj.on_behalf_of_id else ""

    def get_decision_label(self, obj) -> str:
        if not obj.decision:
            return ""
        # تعریف فرایند به‌ازای نسخه در همان درخواست کش می‌شود؛ وگرنه هر ردیف کارتابل
        # یک کوئری نسخه + نسخه‌ی فرم می‌گیرد (N+1 در کارتابل انجام‌شده‌ی ۵۰۰ ردیفی).
        cache = getattr(self, "_decisions_cache", None)
        if cache is None:
            cache = self._decisions_cache = {}
        key = (obj.request.version_id, obj.element)
        if key not in cache:
            version = ProcessVersion.objects.select_related("form_version").get(pk=key[0])
            cache[key] = service.decisions_for(version, obj.element)
        return next((d["label"] for d in cache[key] if d["value"] == obj.decision), obj.decision)


class TaskDecisionSerializer(serializers.Serializer):
    value = serializers.CharField()
    label = serializers.CharField()
    comment = serializers.CharField(required=False, help_text="required یا optional")


class TaskVoteSerializer(serializers.Serializer):
    candidate = serializers.CharField()
    decision = serializers.CharField(help_text="برچسب تصمیم؛ خالی یعنی هنوز نظر نداده")
    comment = serializers.CharField(help_text="یادداشت نظر گیرنده")
    actor = serializers.CharField(help_text="جانشینی که به نیابت نظر داده (خالی اگر خود گیرنده)")
    at = serializers.DateTimeField(allow_null=True)


class TaskRequestSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    number = serializers.CharField()
    process_title = serializers.CharField()
    requester_name = serializers.CharField()
    created_by_name = serializers.CharField()
    submitted_at = serializers.DateTimeField(allow_null=True)
    status = serializers.CharField()
    status_label = serializers.CharField()


class TaskDetailSerializer(InboxTaskSerializer):
    """کار با زمینه‌ی صفحه‌ی انجام کار (inbox.context)."""

    detail = serializers.SerializerMethodField()

    class Meta(InboxTaskSerializer.Meta):
        fields = [*InboxTaskSerializer.Meta.fields, "detail"]
        read_only_fields = fields

    @extend_schema_field(
        inline_serializer(
            "TaskContext",
            {
                "can_act": serializers.BooleanField(),
                "on_behalf_of": serializers.CharField(help_text="انجام به نیابت از (جانشینی)"),
                "group": serializers.BooleanField(),
                "can_claim": serializers.BooleanField(),
                "can_release": serializers.BooleanField(),
                "candidates": serializers.ListField(child=serializers.CharField()),
                "completion": serializers.ChoiceField(choices=Task.Completion.choices, help_text="any: یکی کافی است؛ all: همه‌ی گیرنده‌ها"),
                "votes": TaskVoteSerializer(many=True),
                "voted": serializers.BooleanField(help_text="کاربر در این کار نظر داده است"),
                "definition": serializers.DictField(help_text="تعریف فرم با دسترسی همین مرحله، بی فیلدهای پنهان"),
                "schema": serializers.DictField(help_text="طرح اعتبارسنجی همان تعریف"),
                "data": serializers.DictField(),
                "decisions": TaskDecisionSerializer(many=True),
                "history": TaskEventSerializer(many=True),
                "request": TaskRequestSerializer(),
            },
        )
    )
    def get_detail(self, obj):
        r = obj.request
        return {
            **inbox.context(obj, self.context["request"].user),
            "request": {
                "id": r.pk,
                "number": r.number,
                "process_title": r.process.title,
                "requester_name": r.requester.title,
                "created_by_name": r.created_by.title if r.created_by_id and r.created_by_id != r.requester_id else "",
                "submitted_at": r.submitted_at,
                "status": r.status,
                "status_label": r.get_status_display(),
            },
        }


class CompleteTaskSerializer(serializers.Serializer):
    decision = serializers.CharField()
    comment = serializers.CharField(required=False, allow_blank=True, default="")
    data = serializers.DictField(required=False, help_text="فیلدهای قابل ویرایش همین مرحله")


class TaskViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """
    کارتابل: ?box=mine (منتظر من)، group (گروهی)، delegated (جانشینی)، done (انجام‌شده).
    هر کار برای گیرنده‌ها، جانشین مجاز، انجام‌دهنده، مدیران فرایند و مدیر سامانه دیدنی است.
    """

    permission_classes = [HasPerm]
    perms = {"*": None}
    pagination_class = None

    def get_queryset(self):
        if self.action == "list":
            name = self.request.query_params.get("box", "mine")
            if name not in inbox.BOXES:
                raise BusinessError("زبانه‌ی کارتابل نامعتبر است.")
            tasks = inbox.box(self.request.user, name)
            return tasks.order_by("-completed_at", "-pk")[:DONE_LIMIT] if name == "done" else tasks.order_by("created_at", "pk")
        return Task.objects.select_related(
            "request__process", "request__requester", "request__created_by", "request__version__form_version", "claimed_by", "on_behalf_of"
        )

    def get_serializer_class(self):
        return InboxTaskSerializer if self.action == "list" else TaskDetailSerializer

    def get_object(self):
        task = super().get_object()
        if not inbox.can_view(self.request.user, task):
            raise NotFound()
        return task

    @extend_schema(parameters=[OpenApiParameter("box", str, enum=list(inbox.BOXES))])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @extend_schema(
        responses=inline_serializer(
            "TaskCounts", {"mine": serializers.IntegerField(), "group": serializers.IntegerField(), "delegated": serializers.IntegerField()}
        )
    )
    @action(detail=False)
    def counts(self, request):
        return Response(inbox.counts(request.user))

    @extend_schema(request=CompleteTaskSerializer, responses=TaskDetailSerializer)
    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        task = self.get_object()
        params = CompleteTaskSerializer(data=request.data)
        params.is_valid(raise_exception=True)
        service.complete(task, request.user, params.validated_data["decision"], params.validated_data["comment"], params.validated_data.get("data"))
        record(request, AuditLog.Action.UPDATE, task.request)
        return Response(TaskDetailSerializer(self.get_queryset().get(pk=task.pk), context={"request": request}).data)

    @extend_schema(request=None, responses=TaskDetailSerializer)
    @action(detail=True, methods=["post"])
    def claim(self, request, pk=None):
        inbox.claim(self.get_object(), request.user)
        return Response(TaskDetailSerializer(self.get_queryset().get(pk=pk), context={"request": request}).data)

    @extend_schema(request=None, responses=TaskDetailSerializer)
    @action(detail=True, methods=["post"])
    def release(self, request, pk=None):
        inbox.release(self.get_object(), request.user)
        return Response(TaskDetailSerializer(self.get_queryset().get(pk=pk), context={"request": request}).data)


# ─── گفت‌وگوی درخواست ────────────────────────────────────────────────────


class RequestCommentSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source="author.title", read_only=True)
    mine = serializers.SerializerMethodField()

    class Meta:
        model = RequestComment
        fields = ["id", "request", "author_name", "mine", "text", "at"]
        read_only_fields = ["id", "author_name", "mine", "at"]

    def get_mine(self, obj) -> bool:
        return obj.author_id == self.context["request"].user.pk


class RequestCommentViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, viewsets.GenericViewSet):
    """گفت‌وگوی یک درخواست (?request=شناسه) برای شرکت‌کنندگانش؛ هر پیام به دیگران اعلان می‌شود."""

    serializer_class = RequestCommentSerializer
    permission_classes = [HasPerm]
    perms = {"*": None}
    pagination_class = None

    def get_queryset(self):
        if self.action != "list":
            return RequestComment.objects.none()
        request = self._request(self.request.query_params.get("request"))
        return request.comments.select_related("author")

    def _request(self, pk) -> Request:
        request = Request.objects.select_related("process").filter(pk=pk).first() if str(pk).isdigit() else None
        if request is None or not discussion.can_discuss(self.request.user, request):
            raise NotFound()
        return request

    @extend_schema(parameters=[OpenApiParameter("request", int, required=True)])
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    def create(self, request, *args, **kwargs):
        target = self._request(request.data.get("request"))
        comment = discussion.post(target, request.user, str(request.data.get("text", "")))
        return Response(RequestCommentSerializer(comment, context={"request": request}).data, status=status.HTTP_201_CREATED)


# ─── تأیید با یک کلیک از ایمیل ───────────────────────────────────────────


class QuickActionSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["ready", "used", "expired", "closed", "invalid"])
    message = serializers.CharField()
    step = serializers.CharField()
    process_title = serializers.CharField()
    number = serializers.CharField()
    requester_name = serializers.CharField()
    user_name = serializers.CharField(help_text="گیرنده‌ی ایمیل")
    decision_label = serializers.CharField()


def _quick_data(action) -> dict:
    status = quick.state(action)
    if action is None:
        return {
            "status": status,
            "message": quick.MESSAGES[status],
            "step": "",
            "process_title": "",
            "number": "",
            "requester_name": "",
            "user_name": "",
            "decision_label": "",
        }
    task, request = action.task, action.task.request
    label = next((d["label"] for d in service.decisions_of(task) if d["value"] == action.decision), action.decision)
    return {
        "status": status,
        "message": quick.MESSAGES[status],
        "step": task.title,
        "process_title": request.process.title,
        "number": request.number,
        "requester_name": request.requester.title,
        "user_name": action.user.title,
        "decision_label": label,
    }


class QuickActionView(APIView):
    """صفحه‌ی عمومی پیوند ایمیل: GET وضعیت و شرح، POST ثبت تصمیم (بی ورود؛ نشانه‌ی یک‌بارمصرف و زمان‌دار)."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(responses=QuickActionSerializer)
    def get(self, request, token):
        return Response(_quick_data(quick.find(token)))

    @extend_schema(request=None, responses=QuickActionSerializer)
    def post(self, request, token):
        return Response(_quick_data(quick.use(token)))


# ─── مدیریت درخواست‌ها ───────────────────────────────────────────────────


class ManagedRequestSerializer(RequestSerializer):
    unassigned = serializers.SerializerMethodField(help_text="کار منتظر سپرده به مدیران فرایند (بی‌گیرنده)")
    overdue = serializers.SerializerMethodField(help_text="کار منتظری که مهلتش گذشته")
    stuck = serializers.SerializerMethodField(help_text="گیرکرده: در جریان، بی کار منتظر و بی انتظار زمان‌دار")

    class Meta(RequestSerializer.Meta):
        fields = [*RequestSerializer.Meta.fields, "unassigned", "overdue", "stuck"]
        read_only_fields = fields

    def get_unassigned(self, obj) -> bool:
        return any(t.status == Task.Status.OPEN and t.fallback for t in obj.tasks.all())

    def get_overdue(self, obj) -> bool:
        now = timezone.now()
        return any(t.status == Task.Status.OPEN and t.due_at and t.due_at <= now for t in obj.tasks.all())

    def get_stuck(self, obj) -> bool:
        return obj.status == Request.Status.RUNNING and obj.wake_at is None and not any(t.status == Task.Status.OPEN for t in obj.tasks.all())


class ManagedRequestViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """
    «مدیریت درخواست‌ها»: همه‌ی درخواست‌های ثبت‌شده (مجوز workflow.manage) یا درخواست‌های فرایندهایی که کاربر مدیرشان است.
    فیلتر process، status و problem (unassigned: کار بی‌گیرنده، overdue: دیرکرده، stuck: گیرکرده)؛ جست‌وجوی شماره، فرایند و درخواست‌دهنده.
    """

    serializer_class = ManagedRequestSerializer
    permission_classes = [HasPerm]
    perms = {"*": None}
    filter_backends = [MultiValueFilter, filters.SearchFilter]
    filter_fields = {"status": "status", "process": "process_id"}
    search_fields = ["number", "process__title", "requester__first_name", "requester__last_name"]
    pagination_class = None

    def get_queryset(self):
        if not manage.is_manager(self.request.user):
            raise PermissionDenied()
        requests = manage.managed_requests(self.request.user)
        problem = self.request.query_params.get("problem")
        if problem:
            requests = requests.filter(manage.problem_filter(problem)).distinct()
        return requests.order_by("-submitted_at", "-pk")

    @extend_schema(parameters=[OpenApiParameter("problem", str, enum=["unassigned", "overdue", "stuck"])])
    def list(self, request, *args, **kwargs):
        rows = self.filter_queryset(self.get_queryset())[:MANAGE_LIMIT]
        return Response(self.get_serializer(rows, many=True).data)


class PerformanceQuerySerializer(serializers.Serializer):
    process = serializers.IntegerField(required=False)
    start = JalaliDateField(required=False)
    end = JalaliDateField(required=False)

    def validate(self, attrs):
        if attrs.get("start") and attrs.get("end") and attrs["start"] > attrs["end"]:
            raise serializers.ValidationError({"end": "پایان بازه پیش از آغاز آن است."})
        return attrs


class PerformanceStatsSerializer(serializers.Serializer):
    done = serializers.IntegerField()
    open = serializers.IntegerField()
    avg_hours = serializers.FloatField(allow_null=True)
    max_hours = serializers.FloatField(allow_null=True)
    late = serializers.IntegerField()
    late_percent = serializers.IntegerField(allow_null=True)


class PerformanceSummarySerializer(serializers.Serializer):
    requests = serializers.IntegerField()
    running = serializers.IntegerField()
    completed = serializers.IntegerField()
    rejected = serializers.IntegerField()
    cancelled = serializers.IntegerField()
    avg_hours = serializers.FloatField(allow_null=True)
    max_hours = serializers.FloatField(allow_null=True)
    tasks = serializers.IntegerField()
    late = serializers.IntegerField()
    late_percent = serializers.IntegerField(allow_null=True)


class PerformanceProcessSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField()
    requests = serializers.IntegerField()
    running = serializers.IntegerField()
    avg_hours = serializers.FloatField(allow_null=True)
    max_hours = serializers.FloatField(allow_null=True)
    late_percent = serializers.IntegerField(allow_null=True)


class PerformanceStepSerializer(PerformanceStatsSerializer):
    key = serializers.CharField()
    process = serializers.CharField()
    title = serializers.CharField()


class PerformancePersonSerializer(PerformanceStatsSerializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    unit = serializers.CharField()


class PerformanceUnitSerializer(PerformanceStatsSerializer):
    id = serializers.IntegerField(allow_null=True)
    name = serializers.CharField()


class PerformanceProcessOptionSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField()


class PerformanceReportSerializer(serializers.Serializer):
    summary = PerformanceSummarySerializer()
    processes = PerformanceProcessSerializer(many=True)
    steps = PerformanceStepSerializer(many=True)
    people = PerformancePersonSerializer(many=True)
    units = PerformanceUnitSerializer(many=True)
    process_options = PerformanceProcessOptionSerializer(many=True)


class PerformanceView(APIView):
    """
    «گزارش عملکرد» (4.8): زمان فرایندها و مرحله‌ها به ساعت کاری، گلوگاه‌ها، دیرکرد و بار کاری افراد و واحدها،
    برای درخواست‌هایی که در بازه ارسال شده‌اند؛ فقط برای مدیران (همان دامنه‌ی «مدیریت درخواست‌ها»).
    """

    permission_classes = [HasPerm]
    perms = {"*": None}

    @extend_schema(parameters=[PerformanceQuerySerializer], responses=PerformanceReportSerializer)
    def get(self, request):
        if not manage.is_manager(request.user):
            raise PermissionDenied()
        query = PerformanceQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        return Response(performance.report(request.user, **query.validated_data))


class ReadyProcessViewSet(viewsets.ViewSet):
    """فرایندهای آماده: فهرست با وضعیت نصب، فعال‌سازی یا غیرفعال‌سازی هر کدام و «فعال‌سازی همه»."""

    permission_classes = [HasPerm]
    perms = {"*": service.DESIGN}
    lookup_value_regex = r"[a-z][a-z0-9-]*"

    @extend_schema(responses=ReadyProcessSerializer(many=True))
    def list(self, request):
        return Response(ready.catalogue())

    @extend_schema(request=ReadyActiveSerializer, responses=ReadyProcessSerializer)
    @action(detail=True, methods=["post"])
    def active(self, request, pk=None):
        s = ReadyActiveSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        process = ready.set_active(pk, s.validated_data["active"], request.user)
        if process is not None:
            record(request, AuditLog.Action.UPDATE, process, {"is_active": {"label": "فعال", "old": "", "new": "بله" if process.is_active else "خیر"}})
        return Response(next(r for r in ready.catalogue() if r["code"] == pk))

    @extend_schema(request=None, responses=ReadyProcessSerializer(many=True))
    @action(detail=False, methods=["post"], url_path="activate-all")
    def activate_all(self, request):
        # هر فرایند جدا نصب می‌شود؛ فرایندی که پیش‌نیازش (مثل نقش تنظیمات) آماده نیست بقیه را نگه نمی‌دارد
        problems = []
        for code in ready.available():
            try:
                ready.install(code, request.user)
            except BusinessError as exc:
                problems.append(str(exc.detail))
        if problems:
            raise BusinessError(" ".join(problems))
        return Response(ready.catalogue())
