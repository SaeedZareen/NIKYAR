from django.conf import settings
from django.db.models import Count, Prefetch, Q
from django.utils import timezone
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_field, extend_schema_view
from rest_framework import filters, generics, permissions, serializers
from rest_framework.response import Response

from core.audit.models import AuditLog
from core.audit.service import AuditedModelViewSet, record
from core.kernel.api import BusinessError, HasPerm, MultiValueFilter
from core.kernel.collation import PersianOrderingFilter
from core.kernel.fields import JalaliDateField
from core.settings import service as settings_service

from .models import Assignment, OrgUnit, Position
from .service import subtree_ids

PERMS = {"list": "org.view", "retrieve": "org.view", "*": "org.manage"}


class OrgUnitSerializer(serializers.ModelSerializer):
    position_count = serializers.IntegerField(read_only=True)
    member_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = OrgUnit
        fields = ["id", "name", "code", "parent", "order", "is_active", "position_count", "member_count"]

    def validate_parent(self, parent):
        unit = self.instance
        if unit and parent and (parent == unit or unit in parent.ancestors()):
            raise serializers.ValidationError("واحد نمی‌تواند زیرمجموعه‌ی خودش یا زیرمجموعه‌هایش باشد.")
        return parent


class AssignmentSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.__str__", read_only=True)
    position_title = serializers.CharField(source="position.__str__", read_only=True)
    start_date = JalaliDateField(label="تاریخ شروع")
    end_date = JalaliDateField(label="تاریخ پایان", required=False, allow_null=True)

    class Meta:
        model = Assignment
        fields = ["id", "user", "user_name", "position", "position_title", "start_date", "end_date", "is_primary"]

    def validate(self, attrs):
        start, end = attrs.get("start_date", getattr(self.instance, "start_date", None)), attrs.get("end_date", getattr(self.instance, "end_date", None))
        if start and end and end < start:
            raise serializers.ValidationError({"end_date": "تاریخ پایان نمی‌تواند پیش از تاریخ شروع باشد."})
        return attrs


class HolderSerializer(serializers.Serializer):
    assignment = serializers.IntegerField()
    user = serializers.IntegerField()
    name = serializers.CharField()


class PositionSerializer(serializers.ModelSerializer):
    unit_name = serializers.CharField(source="unit.name", read_only=True)
    holders = serializers.SerializerMethodField()

    class Meta:
        model = Position
        fields = ["id", "title", "unit", "unit_name", "is_manager", "is_active", "holders"]
        validators = []  # یکتایی مدیر را با پیام فارسی در validate بررسی می‌کنیم.

    @extend_schema_field(HolderSerializer(many=True))
    def get_holders(self, obj):
        return [{"assignment": a.id, "user": a.user_id, "name": str(a.user)} for a in getattr(obj, "current_assignments", [])]

    def validate(self, attrs):
        unit = attrs.get("unit", getattr(self.instance, "unit", None))
        is_manager = attrs.get("is_manager", getattr(self.instance, "is_manager", False))
        is_active = attrs.get("is_active", getattr(self.instance, "is_active", True))
        if unit and is_manager and is_active:
            others = Position.objects.filter(unit=unit, is_manager=True, is_active=True).exclude(pk=getattr(self.instance, "pk", None))
            if others.exists():
                raise serializers.ValidationError({"is_manager": f"واحد «{unit}» سمت مدیر دیگری دارد: «{others.first().title}»."})
        return attrs


class OrgUnitViewSet(AuditedModelViewSet):
    serializer_class = OrgUnitSerializer
    permission_classes = [HasPerm]
    perms = PERMS
    filter_backends = [PersianOrderingFilter]
    ordering_fields = ["order", "name"]
    ordering = ["order", "name"]
    pagination_class = None

    def get_queryset(self):
        today = timezone.localdate()
        current = Q(positions__assignments__start_date__lte=today) & (
            Q(positions__assignments__end_date__isnull=True) | Q(positions__assignments__end_date__gt=today)
        )
        return OrgUnit.objects.annotate(
            position_count=Count("positions", filter=Q(positions__is_active=True), distinct=True),
            member_count=Count("positions__assignments__user", filter=current, distinct=True),
        )

    def perform_destroy(self, instance):
        if instance.children.exists() or instance.positions.exists():
            raise BusinessError("این واحد زیرواحد یا سمت دارد؛ ابتدا آن‌ها را جابه‌جا یا حذف کنید، یا واحد را غیرفعال کنید.")
        super().perform_destroy(instance)


class PositionViewSet(AuditedModelViewSet):
    serializer_class = PositionSerializer
    permission_classes = [HasPerm]
    perms = PERMS
    filter_backends = [filters.SearchFilter, PersianOrderingFilter, MultiValueFilter]
    search_fields = ["title", "unit__name"]
    filter_fields = {"unit": "unit_id", "is_active": "is_active"}
    ordering_fields = ["title", "is_manager"]
    ordering = ["-is_manager", "title"]
    pagination_class = None

    def get_queryset(self):
        current = Assignment.objects.current(timezone.localdate()).select_related("user")
        return Position.objects.select_related("unit").prefetch_related(Prefetch("assignments", queryset=current, to_attr="current_assignments"))

    def perform_destroy(self, instance):
        if instance.assignments.exists():
            raise BusinessError("این سمت سابقه‌ی انتصاب دارد؛ به‌جای حذف، آن را غیرفعال کنید.")
        super().perform_destroy(instance)


class AssignmentViewSet(AuditedModelViewSet):
    serializer_class = AssignmentSerializer
    permission_classes = [HasPerm]
    perms = PERMS
    filter_backends = [MultiValueFilter]
    filter_fields = {"user": "user_id", "position": "position_id"}
    pagination_class = None
    queryset = Assignment.objects.select_related("user", "position__unit")

    def _guard_self(self, target_user_id):
        """انتصاب خود و تغییر سمت خود با org.manage ممنوع است (مدیرکل مستثناست)؛ تلاش در سوابق می‌ماند."""
        try:
            target_user_id = int(target_user_id)
        except (TypeError, ValueError):
            target_user_id = None
        if self.request.user.is_superuser or target_user_id != self.request.user.pk:
            return
        record(
            self.request,
            AuditLog.Action.UPDATE,
            label=f"تلاش ناموفق برای تغییر سمت خود: {self.request.user}",
            changes={"assignment": {"label": "انتصاب", "old": "", "new": "تلاش برای انتصاب یا تغییر سمت خود رد شد"}},
        )
        raise BusinessError("نمی‌توانید خودتان را منصوب کنید یا سمت خودتان را تغییر دهید؛ این کار با مدیر سامانه یا مدیر دیگری است.")

    def create(self, request, *args, **kwargs):
        self._guard_self(request.data.get("user") if isinstance(request.data, dict) else None)
        return super().create(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        self._guard_self(self.get_object().user_id)
        if isinstance(request.data, dict):
            self._guard_self(request.data.get("user"))
        return super().partial_update(request, *args, **kwargs)

    def destroy(self, request, *args, **kwargs):
        self._guard_self(self.get_object().user_id)
        return super().destroy(request, *args, **kwargs)


class BrandingSerializer(serializers.Serializer):
    name = serializers.CharField()
    short_name = serializers.CharField()
    logo_url = serializers.CharField(help_text="نشانی تصویر لوگو؛ خالی یعنی بدون لوگو.")
    version = serializers.CharField(help_text="نسخه‌ی نیک‌یار، برای صفحه‌ی ورود.")
    password_reset = serializers.BooleanField(help_text="«فراموشی گذرواژه» با کد پیامکی در صفحه‌ی ورود")


class UnitLookupSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    parent = serializers.IntegerField(allow_null=True)


class UnitLookupView(generics.ListAPIView):
    """واحدهای فعال برای انتخاب در فرم‌ها (برای هر کاربر واردشده؛ فقط نام و بالادست)."""

    permission_classes = [HasPerm]
    perms = {"*": None}
    serializer_class = UnitLookupSerializer
    pagination_class = None

    def list(self, request, *args, **kwargs):
        units = OrgUnit.objects.filter(is_active=True).order_by("order", "name")
        return Response([{"id": u.pk, "name": u.name, "parent": u.parent_id} for u in units])


class PositionLookupSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    title = serializers.CharField()
    unit_name = serializers.CharField()


@extend_schema_view(get=extend_schema(parameters=[OpenApiParameter("unit", int, description="شناسه‌ی واحد (با زیرواحدها)")]))
class PositionLookupView(generics.ListAPIView):
    """سمت‌های فعال برای انتخاب در فرم‌ها؛ ?unit= فقط سمت‌های آن واحد و زیرواحدهایش."""

    permission_classes = [HasPerm]
    perms = {"*": None}
    serializer_class = PositionLookupSerializer
    pagination_class = None

    def list(self, request, *args, **kwargs):
        positions = Position.objects.filter(is_active=True).select_related("unit").order_by("unit__order", "unit__name", "-is_manager", "title")
        unit = request.query_params.get("unit")
        if unit and unit.isdigit():
            positions = positions.filter(unit_id__in=subtree_ids(int(unit)))
        return Response([{"id": p.pk, "title": p.title, "unit_name": p.unit.name} for p in positions])


class BrandingView(generics.GenericAPIView):
    """نام و لوگوی سازمان و نسخه‌ی نیک‌یار برای صفحه‌ی ورود و نوار بالا؛ بدون نیاز به ورود."""

    permission_classes = [permissions.AllowAny]
    serializer_class = BrandingSerializer

    def get(self, request):
        profile = settings_service.read("org-profile")
        logo_url = f"/api/files/{profile['logo']}/download/?inline=1" if profile["logo"] else ""
        from core.accounts.challenges import reset_available

        return Response(self.get_serializer({**profile, "logo_url": logo_url, "version": settings.VERSION, "password_reset": reset_available()}).data)
