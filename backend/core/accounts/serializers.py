from django.contrib.auth import password_validation
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.validators import UniqueValidator

from core.files.fields import FileRefField
from core.files.types import IMAGE_EXTENSIONS
from core.kernel.registry import all_permissions
from core.kernel.validators import normalize_mobile, validate_mobile
from core.settings.service import read as read_settings

from . import security
from .models import Role, User


def granter_permissions(user) -> set[str]:
    """مجوزهایی که این کاربر می‌تواند به نقش یا کاربری بدهد: همه برای مدیر سامانه، وگرنه فقط مجوزهای خودش."""
    return set(all_permissions()) if user.is_superuser else set(user.permission_codes())


class RoleSerializer(serializers.ModelSerializer):
    user_count = serializers.IntegerField(read_only=True)
    permissions = serializers.ListField(child=serializers.CharField(), required=False, label="مجوزها")

    class Meta:
        model = Role
        fields = ["id", "name", "description", "permissions", "user_count"]

    def validate_permissions(self, value):
        known = all_permissions()
        unknown = [code for code in value if code not in known]
        if unknown:
            raise serializers.ValidationError(f"مجوز ناشناخته: {'، '.join(unknown)}")
        before = set(self.instance.permissions) if self.instance else set()
        missing = sorted(set(value) - before - granter_permissions(self.context["request"].user))
        if missing:
            raise serializers.ValidationError(f"این مجوزها را خودتان ندارید و نمی‌توانید به نقشی بدهید: {'، '.join(known[c] for c in missing)}")
        return sorted(set(value))


class UserSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(source="get_full_name", read_only=True)
    role_names = serializers.SlugRelatedField(source="roles", slug_field="name", many=True, read_only=True)
    positions = serializers.SerializerMethodField()
    password = serializers.CharField(write_only=True, required=False, allow_blank=True, label="گذرواژه")
    must_change_password = serializers.BooleanField(
        write_only=True, required=False, label="تغییر گذرواژه در ورود بعدی", help_text="فقط همراه گذرواژه‌ی تازه؛ پیش‌فرض بله (گذرواژه‌ی موقت)"
    )
    locked_until = serializers.DateTimeField(read_only=True, help_text="خالی یعنی قفل نیست")
    auth_source = serializers.ChoiceField(choices=User.AuthSource.choices, read_only=True, help_text="ldap: گذرواژه در Active Directory است")

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "first_name",
            "last_name",
            "full_name",
            "gender",
            "email",
            "mobile",
            "is_active",
            "is_superuser",
            "roles",
            "role_names",
            "positions",
            "last_login",
            "date_joined",
            "password",
            "must_change_password",
            "locked_until",
            "auth_source",
        ]
        read_only_fields = ["last_login", "date_joined"]
        extra_kwargs = {
            "first_name": {"required": True, "allow_blank": False},
            "last_name": {"required": True, "allow_blank": False},
            "username": {
                "validators": [
                    UnicodeUsernameValidator(),
                    UniqueValidator(queryset=User.objects.all(), message="این نام کاربری قبلاً برای کاربر دیگری ثبت شده است."),
                ]
            },
        }

    def get_fields(self):
        fields = super().get_fields()
        if self.instance is None:  # کاربر جدید: گذرواژه الزامی و همراه با خطاهای دیگر گزارش می‌شود.
            fields["password"].required = True
            fields["password"].allow_blank = False
        return fields

    def get_positions(self, obj) -> list[str]:
        return [str(a.position) for a in getattr(obj, "current_assignments", [])]

    def validate_mobile(self, value):
        if not value:
            return ""
        validate_mobile(value)
        return normalize_mobile(value)

    def validate_roles(self, value):
        before = set(self.instance.roles.all()) if self.instance else set()
        allowed = granter_permissions(self.context["request"].user)
        too_much = [r.name for r in value if r not in before and not set(r.permissions) <= allowed]
        if too_much:
            raise serializers.ValidationError(
                f"نقش «{too_much[0]}» مجوزهایی دارد که خودتان ندارید؛ فقط مدیر سامانه یا دارنده‌ی همه‌ی آن مجوزها می‌تواند آن را بدهد."
            )
        return value

    def validate_is_superuser(self, value):
        request = self.context.get("request")
        if value and not (request and request.user.is_superuser):
            raise serializers.ValidationError("فقط مدیر سامانه می‌تواند کاربر مدیر سامانه تعریف کند.")
        return value

    def validate(self, attrs):
        # سد granter برای بازنشانی و غیرفعال‌سازی هم هست: مدیر کاربران حساب پرمجوزتر از خودش را نمی‌گیرد.
        request = self.context.get("request")
        taking_over = (
            self.instance is not None
            and request is not None
            and not request.user.is_superuser
            and self.instance.pk != request.user.pk
            and (attrs.get("password") or attrs.get("is_active") is False)
            and not set(self.instance.permission_codes()) <= granter_permissions(request.user)
        )
        if taking_over:
            raise serializers.ValidationError(
                "این کاربر مجوزهایی دارد که خودتان ندارید؛ بازنشانی گذرواژه یا غیرفعال‌کردنش فقط با مدیر سامانه یا دارنده‌ی همه‌ی آن مجوزها ممکن است."
            )
        password = attrs.get("password")
        if password and self.instance is not None and self.instance.auth_source == User.AuthSource.LDAP:
            raise serializers.ValidationError({"password": "گذرواژه‌ی این کاربر در Active Directory است و همان‌جا عوض می‌شود."})
        if password:
            user = self.instance or User(username=attrs.get("username", ""), first_name=attrs.get("first_name", ""))
            try:
                password_validation.validate_password(password, user)
            except DjangoValidationError as e:
                raise serializers.ValidationError({"password": e.messages[0]}) from None
        return attrs

    def to_representation(self, instance):
        data = super().to_representation(instance)
        if instance.locked_until and instance.locked_until <= timezone.now():
            data["locked_until"] = None
        return data

    def create(self, validated):
        password = validated.pop("password")
        validated.pop("must_change_password", None)
        # گذرواژه‌ای که مدیر سامانه برای دیگری می‌گذارد همیشه موقت است؛ کلاینت خاموشش نمی‌کند.
        temporary = True
        roles = validated.pop("roles", [])
        user = User(**validated)
        user.save()
        user.roles.set(roles)
        security.set_password(user, password, temporary=temporary)
        return user

    def update(self, instance, validated):
        password = validated.pop("password", "")
        validated.pop("must_change_password", None)
        instance = super().update(instance, validated)
        if password:
            # بازنشانی گذرواژه‌ی دیگری همیشه با تغییر اجباری در ورود بعدی است.
            security.set_password(instance, password, temporary=instance != self.context["request"].user)
        return instance


class MeAssignmentSerializer(serializers.Serializer):
    unit_id = serializers.IntegerField()
    unit = serializers.CharField()
    position_id = serializers.IntegerField()
    position = serializers.CharField()


class MeSerializer(serializers.ModelSerializer):
    full_name = serializers.CharField(source="get_full_name", read_only=True)
    signature = serializers.SerializerMethodField(help_text="شناسه‌ی فایل تصویر امضا؛ خالی یعنی ثبت نشده.")
    permissions = serializers.SerializerMethodField()
    positions = serializers.SerializerMethodField()
    assignment = serializers.SerializerMethodField(help_text="سمت اصلی جاری؛ null یعنی بدون سمت.")
    forms_viewer = serializers.SerializerMethodField(help_text="ثبت‌های فرمی را می‌بیند (طراح یا نقش بیننده)؛ برای منوی «ثبت‌های فرم‌ها».")
    workflow_manager = serializers.SerializerMethodField(help_text="مجوز «مدیریت همه‌ی درخواست‌ها» یا مدیر دست‌کم یک فرایند؛ برای منوی «مدیریت درخواست‌ها».")
    flags = serializers.SerializerMethodField(help_text="پرچم‌های منوی ماژول‌ها (nikyar_session_flags)؛ پرچم ماژول خارج از لایسنس false است.")
    profile = serializers.SerializerMethodField(help_text="مقدار منبع‌های «پیش‌پر از حساب کاربر» فرم‌ساز، از جمله مقدارهای ماژول‌ها (مثل کد ملی).")
    must_change_password = serializers.SerializerMethodField(help_text="گذرواژه‌ی موقت یا منقضی: پیش از هر کار باید عوض شود.")
    idle_minutes = serializers.SerializerMethodField(help_text="پایان نشست پس از این چند دقیقه بی‌کاری؛ ۰ یعنی خاموش.")
    password_policy = serializers.SerializerMethodField(help_text="شرح قاعده‌ی گذرواژه برای فرم‌های تغییر گذرواژه")

    class Meta:
        model = User
        fields = [
            "id",
            "username",
            "first_name",
            "last_name",
            "full_name",
            "title",
            "gender",
            "email",
            "mobile",
            "signature",
            "is_superuser",
            "permissions",
            "positions",
            "assignment",
            "forms_viewer",
            "workflow_manager",
            "flags",
            "profile",
            "must_change_password",
            "idle_minutes",
            "password_policy",
            "auth_source",
        ]

    def get_must_change_password(self, obj) -> bool:
        return security.password_change_required(obj)

    def get_idle_minutes(self, obj) -> int:
        return read_settings("system")["idle_minutes"]

    def get_password_policy(self, obj) -> str:
        return security.PolicyValidator().get_help_text()

    def get_signature(self, obj) -> str:
        return str(obj.signature_id) if obj.signature_id else ""

    def get_positions(self, obj) -> list[str]:
        today = timezone.localdate()
        return [str(a.position) for a in obj.assignments.current(today).select_related("position__unit")]

    @extend_schema_field(MeAssignmentSerializer(allow_null=True))
    def get_assignment(self, obj):
        from core.org.service import primary_assignment

        a = primary_assignment(obj)
        if a is None:
            return None
        return {"unit_id": a.position.unit_id, "unit": a.position.unit.name, "position_id": a.position_id, "position": a.position.title}

    def get_permissions(self, obj) -> list[str]:
        return sorted(all_permissions()) if obj.is_superuser else sorted(obj.permission_codes())

    def get_workflow_manager(self, obj) -> bool:
        from core.workflow.manage import is_manager

        return is_manager(obj)

    def get_flags(self, obj) -> dict[str, bool]:
        from core.kernel.registry import session_flags

        return session_flags(obj)

    def get_profile(self, obj) -> dict[str, str]:
        from core.forms.fieldtypes import user_profile

        return user_profile(obj)

    def get_forms_viewer(self, obj) -> bool:
        from core.forms.service import viewable_forms

        return viewable_forms(obj).exists()


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(label="نام کاربری")
    password = serializers.CharField(label="گذرواژه", trim_whitespace=False)


class ChangePasswordSerializer(serializers.Serializer):
    current_password = serializers.CharField(label="گذرواژه‌ی فعلی", trim_whitespace=False)
    new_password = serializers.CharField(label="گذرواژه‌ی جدید", trim_whitespace=False)

    def validate_current_password(self, value):
        if self.context["request"].user.auth_source == User.AuthSource.LDAP:
            raise serializers.ValidationError("گذرواژه‌ی شما در Active Directory است؛ آن را در ویندوز عوض کنید.")
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("گذرواژه‌ی فعلی درست نیست.")
        return value

    def validate_new_password(self, value):
        password_validation.validate_password(value, self.context["request"].user)
        return value


class PermissionItemSerializer(serializers.Serializer):
    code = serializers.CharField()
    label = serializers.CharField()


class PermissionGroupSerializer(serializers.Serializer):
    app = serializers.CharField()
    title = serializers.CharField()
    permissions = PermissionItemSerializer(many=True)


class ProfileSerializer(serializers.ModelSerializer):
    """آنچه هر کاربر خودش در «حساب من» تغییر می‌دهد؛ نام و نقش را مدیر سامانه تعیین می‌کند."""

    signature = FileRefField(label="تصویر امضا", extensions=IMAGE_EXTENSIONS)

    class Meta:
        model = User
        fields = ["email", "mobile", "signature"]
        extra_kwargs = {"email": {"error_messages": {"invalid": "نشانی ایمیل معتبر نیست."}}}

    def validate_mobile(self, value):
        if not value:
            return ""
        validate_mobile(value)
        return normalize_mobile(value)

    def to_representation(self, instance):
        return {"email": instance.email, "mobile": instance.mobile, "signature": str(instance.signature_id) if instance.signature_id else ""}

    def update(self, instance, validated):
        old = str(instance.signature_id) if instance.signature_id else ""
        new = validated.pop("signature", old)
        if new != old:
            self.fields["signature"].on_change(old, new, user=self.context["request"].user)
            instance.signature_id = new or None
        return super().update(instance, validated)


class UserImportInspectSerializer(serializers.Serializer):
    file = serializers.FileField(label="فایل")


class UserImportRunSerializer(serializers.Serializer):
    file = serializers.FileField(label="فایل")
    mapping = serializers.JSONField(help_text="سرستون فایل ← کلید فیلد حساب")
    commit = serializers.BooleanField(default=False)

    def validate_mapping(self, value):
        if not isinstance(value, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
            raise serializers.ValidationError("نگاشت ستون‌ها معتبر نیست.")
        return value


class UserImportColumnSerializer(serializers.Serializer):
    key = serializers.CharField()
    label = serializers.CharField()


class UserImportInspectResultSerializer(serializers.Serializer):
    headers = serializers.ListField(child=serializers.CharField())
    suggested = serializers.DictField(child=serializers.CharField())
    columns = UserImportColumnSerializer(many=True)
    row_count = serializers.IntegerField()


class UserImportRowSerializer(serializers.Serializer):
    row = serializers.IntegerField()
    username = serializers.CharField()
    name = serializers.CharField()
    action = serializers.ChoiceField(choices=["create", "error"])
    link_note = serializers.CharField(allow_blank=True)
    errors = serializers.DictField(child=serializers.CharField(), required=False)


class UserImportCountsSerializer(serializers.Serializer):
    create = serializers.IntegerField()
    error = serializers.IntegerField()
    over_capacity = serializers.IntegerField()


class UserImportLicenseSerializer(serializers.Serializer):
    max_users = serializers.IntegerField()
    active_users = serializers.IntegerField()
    capacity_left = serializers.IntegerField()


class UserImportResultSerializer(serializers.Serializer):
    rows = UserImportRowSerializer(many=True)
    counts = UserImportCountsSerializer()
    license = UserImportLicenseSerializer()
    committed = serializers.BooleanField()
