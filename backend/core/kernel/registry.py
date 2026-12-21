"""
ثبت‌نام قابلیت‌های هر برنامه (هسته یا ماژول) در یک‌جا.

هر AppConfig می‌تواند این‌ها را اعلام کند:

    nikyar_permissions = {"accounts.users.view": "مشاهده‌ی کاربران", ...}
    nikyar_lookups = [LookupSpec(code="gender", name="جنسیت", system=True, items=[...])]
    nikyar_settings = [SettingsSection(code="org-profile", title="مشخصات سازمان", serializer="core.org.sections.OrgProfileSettings")]
    nikyar_numbering = [NumberingSpec(code="leave", title="درخواست مرخصی", default_pattern="{year}/مرخصی/{seq:5}")]
    nikyar_workflow_actions = [WorkflowAction(code="set_field", title="تنظیم مقدار یک فیلد", check=..., run=...)]
    nikyar_record_sources = [RecordSource(code="form", title="ثبت‌های فرم", provider="core.forms.records.FormRecords")]
    nikyar_profile_values = [ProfileValue(code="national_code", title="کد ملی", types=frozenset({"national_code"}), resolve="modules.warehouse.profile.national_code")]
    nikyar_session_flags = {"warehouse_viewer": "modules.warehouse.access.is_viewer"}
    nikyar_role_slots = [RoleSlot(code="warehouse.keeper", title="انباردار", resolve="modules.warehouse.roles.keeper_role")]
    nikyar_ready_processes = [ReadyProcess(code="warehouse-issue", title="حواله‌ی انبار", group="انبار", build="modules.warehouse.ready.issue")]
    nikyar_ready_roles = [ReadyRole(name="کارمند", description="...", permissions=[])]
    nikyar_user_linkers = ["modules.warehouse.linking.link_user"]  # اتصال حساب تازه به رکورد ماژول
    nikyar_file_owners = [FileOwnerSpec(owner_type="warehouse_item_extra", model="warehouse.Item", json_field="extra",
                                        custom_fields_code="warehouse-item", can_access="modules.warehouse.file_access.can_access")]
    nikyar_enum_overrides = {"ItemStatusEnum": "modules.warehouse.models.Item.Status"}
    nikyar_public_documents = [PublicDocumentSpec(code="letter", title="نامه‌ی پرسنلی", provider="modules.warehouse.public_docs.letter")]
    nikyar_api_prefix = "warehouse"  # اختیاری؛ پیش‌فرض برچسب برنامه است

فهرست کامل مجوزها از همین‌جا ساخته می‌شود و نقش‌ها فقط مجوزهای ثبت‌شده را می‌پذیرند. قرارداد در
راه‌اندازی با system check سنجیده می‌شود (core/kernel/checks.py): کد تکراری، مجوز ناشناخته،
ارجاع رشته‌ای خراب و عمل نگاشت‌نشده‌ی نما خطای راه‌اندازی است، نه رفتار زمان اجرا.
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from django.apps import apps


@dataclass(frozen=True)
class LookupItemSpec:
    code: str
    title: str


@dataclass(frozen=True)
class LookupSpec:
    """فهرست پایه. system=True یعنی منطق برنامه به کدهایش وابسته است و کاربر نمی‌تواند تغییرش دهد."""

    code: str
    name: str
    system: bool = False
    items: list[LookupItemSpec] = field(default_factory=list)
    description: str = ""


@dataclass(frozen=True)
class SettingsSection:
    """
    بخش صفحه‌ی تنظیمات. serializer مسیر نقطه‌دار یک Serializer است که فیلدها، برچسب‌ها،
    پیش‌فرض‌ها (هر فیلد باید default داشته باشد) و اعتبارسنجی بخش را تعریف می‌کند؛
    نشانی API بخش: /api/settings/<code>/
    بخشی که داده‌ی خودش را دارد (مثل فهرست شمارنده‌ها) serializer ندارد و API و فرمش را خودش می‌سازد.
    """

    code: str
    title: str
    serializer: str = ""
    description: str = ""


@dataclass(frozen=True)
class NumberingSpec:
    """
    نوع سندی که شماره‌ی یکتا می‌گیرد (درخواست، نامه، کد پرسنلی). الگو و شروع دوباره را سازمان
    در «تنظیمات › شماره‌گذاری اسناد» تغییر می‌دهد؛ این‌ها فقط مقدار اولیه‌اند.
    صدور شماره: core.numbering.service.allocate("<code>")
    """

    code: str
    title: str
    default_pattern: str = "{year}/{seq:5}"
    default_reset: str = "year"


@dataclass(frozen=True)
class NotificationKind:
    """
    نوع اعلان. template متن پیش‌فرض با جای‌گذارهای {name}؛ سازمان آن را در «تنظیمات › متن اعلان‌ها» تغییر می‌دهد.
    placeholders: {نام: (شرح فارسی، مقدار نمونه برای پیش‌نمایش)}. ارسال: core.notifications.service.notify(...)
    """

    code: str
    title: str
    template: str
    placeholders: dict[str, tuple[str, str]] = field(default_factory=dict)
    # کانال‌های بیرونی پیش‌فرض («sms»، «email»)؛ اعلان درون سامانه همیشه هست. سازمان و هر کاربر می‌توانند تغییرش دهند.
    channels: tuple[str, ...] = ()
    # پیامک مستقیم (مثل کد ورود): فقط پیامک، بی اعلان درون سامانه، و کاربر نمی‌تواند خاموشش کند
    direct: bool = False


@dataclass(frozen=True)
class ModuleSpec:
    """
    ماژول قابل فروش (دبیرخانه، پرسنلی و…)، اعلام‌شده با nikyar_module روی AppConfig ماژول.
    ماژولی که در لایسنس نیست از منو و API حذف می‌شود؛ هسته همیشه فعال است.
    """

    code: str
    title: str
    description: str = ""


@dataclass(frozen=True)
class WorkflowAction:
    """
    اقدام خودکار فرایند (کار خودکار در فرایندساز). تنظیمات هر اقدام در ویژگی `action` همان کار است.
    check(config, form_definition) پیام فارسی ایراد یا None؛ ساختاری است و هنگام اجرای نسخه‌ی
    منتشرشده هم تکرار می‌شود، پس نباید به وضعیت زنده‌ی بیرون از تعریف (مثل فعال بودن مقصد) وابسته باشد.
    check_publish(config, form_definition) اختیاری و فقط هنگام انتشار است: همان سنجش وضعیت زنده
    (مثل مقصد ناموجود یا غیرفعال) که پس از انتشار نباید درخواست در جریان را بشکند.
    run(context, config) هنگام رسیدن درخواست به کار؛ context.request، context.data (داده‌ی قابل
    تغییر درخواست)، context.element و context.title (شناسه و عنوان همان کار خودکار).
    """

    code: str
    title: str
    check: Callable[[dict, dict], str | None]
    run: Callable[[object, dict], None]
    check_publish: Callable[[dict, dict], str | None] | None = None
    # پارامترهای تنظیم اقدام ماژول برای ویرایشگر عمومی فرایندساز (اقدام‌های هسته ویرایشگر خودشان را دارند):
    # {"name", "label", "type": "choice"|"field", "options": {مقدار: برچسب} (choice), "field_types": [...] (field),
    #  "required": bool, "when": {"<پارامتر دیگر>": [مقدارها]}}
    params: tuple = ()


@dataclass(frozen=True)
class RecordSource:
    """
    منبع فیلد «ارجاع به ثبت یا درخواست» (ثبت‌های یک فرم، درخواست‌های یک فرایند). مقدار ویژگی «منبع» در تعریف فرم
    «<code>:<شناسه‌ی هدف>» است (مثلاً form:purchase-request)؛ شناسه‌ی لاتین هدف، تا انتقال فرم بین دو نصب سالم بماند.
    provider مسیر نقطه‌دار کلاسی با این متدهای ایستا:
      targets() -> list[tuple[str, str]]       هدف‌ها برای طراح (شناسه، عنوان)
      selectable(user, target) -> QuerySet      موارد نهایی‌شده‌ای که کاربر می‌بیند و انتخاب می‌کند
      records(target, ids) -> QuerySet          موارد نهایی‌شده‌ی هدف با این شناسه‌ها (برای نمایش نام)
      item(obj) -> dict                         {id، number، title، date، person}
      url(obj) -> str                           صفحه‌ی مشاهده در رابط کاربری؛ "" یعنی صفحه‌ای ندارد
    """

    code: str
    title: str
    provider: str

    def api(self):
        from django.utils.module_loading import import_string

        return import_string(self.provider)


@dataclass(frozen=True)
class ProfileValue:
    """
    مقدار افزوده‌ی حساب کاربر از یک ماژول (مثل کد ملی از پرونده‌ی پرسنلی) برای «پیش‌پر از حساب کاربر» فرم‌ساز.
    types: نوع‌های فیلدی که این مقدار را می‌پذیرند؛ resolve: مسیر تابع (user) -> str.
    """

    code: str
    title: str
    types: frozenset[str]
    resolve: str

    def value(self, user) -> str:
        from django.utils.module_loading import import_string

        return import_string(self.resolve)(user) or ""


@dataclass(frozen=True)
class CustomFieldsSpec:
    """
    فیلدهای دلخواه یک رکورد ماژول (مثل پرونده‌ی پرسنلی) که سازمان با طراح فرم‌ساز می‌سازد. برای هر spec یک فرم پنهان با
    کاربرد «فیلدهای سفارشی» و شناسه‌ی code ساخته می‌شود؛ مقدارها را خود ماژول با core.forms.custom_fields.clean روی رکوردش نگه می‌دارد.
    """

    code: str
    title: str


@dataclass(frozen=True)
class RoleSlot:
    """
    نقشی که سازمان در تنظیمات تعیین می‌کند (مثل «کارشناس منابع انسانی» در تنظیمات منابع انسانی) و گیرنده‌ی مرحله‌های
    فرایند می‌شود ({"type": "role_slot", "slot": code}). resolve: مسیر تابع () -> شناسه‌ی نقش یا None؛ هنگام رسیدن کار خوانده
    می‌شود، پس تغییر تنظیمات بی ویرایش فرایندها اثر می‌کند.
    """

    code: str
    title: str
    resolve: str
    # جایی که شناسه‌ی نقش ذخیره می‌شود (بخش و فیلد تنظیمات)؛ برای نگاشت پیش‌فرض نقش آماده‌ی همان جایگاه
    settings_section: str = ""
    settings_field: str = ""

    def role_id(self) -> int | None:
        from django.utils.module_loading import import_string

        return import_string(self.resolve)()


@dataclass(frozen=True)
class ReadyRole:
    """
    نقش آماده‌ی روز اول سازمان تازه (core.accounts.ready_roles): با راه‌اندازی نخست ساخته می‌شود تا مدیر IT
    از صفر و از میان همه‌ی مجوزها نقش نسازد. slot کد جایگاه نقشی است که این نقش پیش‌فرضش می‌شود (اگر سازمان
    هنوز نقشی برای آن جایگاه تعیین نکرده باشد)؛ نقش ساخته‌شده مثل هر نقش دیگری ویرایش و حذف می‌شود و
    ساخت دوباره تغییر سازمان را بازنویسی نمی‌کند.
    """

    name: str
    description: str = ""
    permissions: tuple = ()
    slot: str = ""


@dataclass(frozen=True)
class ReadyProcess:
    """
    فرم و فرایند آماده‌ای که برنامه همراه خود می‌آورد و سازمان با یک کلیک نصب و فعال می‌کند (core.workflow.ready).
    build: مسیر تابع () -> {"form": تعریف فرم، "bpmn": متن BPMN، "category"?, "number_pattern"?, "starters"?}؛ starters کد
    جایگاه نقشی است که فقط دارندگانش درخواست را شروع می‌کنند (بی آن، همه‌ی کاربران)؛
    check: مسیر تابع اختیاری (request) -> {فیلد: پیام} که پیش از ارسال نهایی هر درخواست قاعده‌های کسب‌وکار را می‌سنجد
    (مثل مانده‌ی مرخصی). پس از نصب، فرم و فرایند مثل هر فرم و فرایند دیگری با فرم‌ساز و فرایندساز تغییر می‌کنند.
    """

    code: str
    title: str
    group: str
    build: str
    description: str = ""
    check: str = ""


@dataclass(frozen=True)
class FileOwnerSpec:
    """
    رکورد ماژول که فایل نگه می‌دارد؛ نقطه‌ی اتصال مرز هسته/ماژول در دسترسی فایل (بسته‌ی ۱۶).

    owner_type نام نوع صاحب در جدول ارجاع فایل است و پس از انتشار نباید عوض شود. model برچسب
    مدل («warehouse.Item») و json_field فیلد JSON همان رکورد است که مقدار فیلدهای دلخواه
    (custom_fields_code) در آن نگه داشته می‌شود؛ ارجاع واقعی فایل‌های آن با همان تعریف فرم
    سنجیده و در FileReference هم‌سان می‌شود، بی آن‌که هسته ماژول را import کند.
    can_access مسیر تابع (user, stored_file) -> bool خود ماژول است و برای همه‌ی فایل‌های
    رکوردهایش (کلید خارجی و اطلاعات تکمیلی) تصمیم می‌گیرد؛ ماژول خارج از لایسنس صدا زده نمی‌شود.
    """

    owner_type: str
    model: str
    json_field: str = ""
    custom_fields_code: str = ""
    can_access: str = ""


@dataclass(frozen=True)
class PublicDocumentSpec:
    """
    نوع سند ماژول برای اصالت QR (6.9)؛ provider مسیر تابع (subject_id, user=None) -> dict | None است:
    با user فقط سندی که کاربر می‌بیند (برای برگه‌ی چاپ)، بی user وجود و اعتبار سند (صفحه‌ی عمومی).
    خروجی {doc_type، number، issued_on، module، valid} است؛ متن سند و نام صاحبش هرگز در آن نیست.
    ماژول خارج از لایسنس از مسیر عمومی هم دیده نمی‌شود.
    """

    code: str
    title: str
    provider: str

    def provider_fn(self):
        from django.utils.module_loading import import_string

        return import_string(self.provider)


@dataclass(frozen=True)
class PermissionGroup:
    app_label: str
    title: str
    permissions: dict[str, str]


def permission_groups() -> list[PermissionGroup]:
    groups = []
    for config in apps.get_app_configs():
        perms = getattr(config, "nikyar_permissions", None)
        if perms:
            groups.append(PermissionGroup(config.label, str(config.verbose_name), dict(perms)))
    return groups


def all_permissions() -> dict[str, str]:
    return {code: label for g in permission_groups() for code, label in g.permissions.items()}


def lookup_specs() -> list[LookupSpec]:
    return [spec for config in apps.get_app_configs() for spec in getattr(config, "nikyar_lookups", [])]


def settings_sections() -> list[SettingsSection]:
    return [spec for config in apps.get_app_configs() for spec in getattr(config, "nikyar_settings", [])]


def numbering_specs() -> list[NumberingSpec]:
    return [spec for config in apps.get_app_configs() for spec in getattr(config, "nikyar_numbering", [])]


def notification_kinds() -> list[NotificationKind]:
    return [kind for config in apps.get_app_configs() for kind in getattr(config, "nikyar_notifications", [])]


def module_specs() -> list[ModuleSpec]:
    return [config.nikyar_module for config in apps.get_app_configs() if getattr(config, "nikyar_module", None)]


def workflow_actions() -> dict[str, WorkflowAction]:
    return {a.code: a for config in apps.get_app_configs() for a in getattr(config, "nikyar_workflow_actions", [])}


def record_sources() -> dict[str, RecordSource]:
    return {r.code: r for config in apps.get_app_configs() for r in getattr(config, "nikyar_record_sources", [])}


def profile_values() -> dict[str, ProfileValue]:
    return {v.code: v for config in apps.get_app_configs() for v in getattr(config, "nikyar_profile_values", [])}


def session_flags(user) -> dict[str, bool]:
    """
    پرچم‌های نشست اعلام‌شده با nikyar_session_flags ({نام: مسیر تابع (user) -> bool})، برای نمایش منو.
    پرچم ماژولی که در لایسنس نیست همیشه False است.
    """
    from django.utils.module_loading import import_string

    from core.licensing.service import module_enabled

    flags = {}
    for config in apps.get_app_configs():
        module = getattr(config, "nikyar_module", None)
        enabled = module is None or module_enabled(module.code)
        for name, path in getattr(config, "nikyar_session_flags", {}).items():
            flags[name] = enabled and bool(import_string(path)(user))
    return flags


def role_slots() -> dict[str, RoleSlot]:
    return {slot.code: slot for config in apps.get_app_configs() for slot in getattr(config, "nikyar_role_slots", [])}


def slot_modules() -> dict[str, str | None]:
    """کد جایگاه نقش ← کد ماژول اعلام‌کننده (None برای هسته)."""
    result = {}
    for config in apps.get_app_configs():
        module = getattr(config, "nikyar_module", None)
        for slot in getattr(config, "nikyar_role_slots", []):
            result[slot.code] = module.code if module else None
    return result


def ready_processes() -> dict[str, tuple[ReadyProcess, str | None]]:
    """کد ← (فرایند آماده، کد ماژول اعلام‌کننده یا None برای هسته)."""
    result = {}
    for config in apps.get_app_configs():
        module = getattr(config, "nikyar_module", None)
        for spec in getattr(config, "nikyar_ready_processes", []):
            result[spec.code] = (spec, module.code if module else None)
    return result


def custom_field_specs() -> list[CustomFieldsSpec]:
    return [spec for config in apps.get_app_configs() for spec in getattr(config, "nikyar_custom_fields", [])]


def ready_roles() -> list[tuple[ReadyRole, str | None]]:
    """(نقش آماده، کد ماژول اعلام‌کننده یا None برای هسته) به ترتیب اعلام."""
    result = []
    for config in apps.get_app_configs():
        module = getattr(config, "nikyar_module", None)
        result.extend((spec, module.code if module else None) for spec in getattr(config, "nikyar_ready_roles", []))
    return result


def user_linkers() -> list[tuple[str, str | None]]:
    """
    (مسیر تابع اتصال، کد ماژول)؛ تابع (user, keys, commit) -> {"note": str, "error": str} حساب تازه‌ی
    واردشده را به رکورد ماژول (مثل پرونده‌ی پرسنلی) وصل می‌کند. keys کلیدهای پایدار ردیف واردات است
    (کد پرسنلی، کد ملی، موبایل)؛ error یعنی اتصال خواسته‌شده ممکن نیست و ردیف رد می‌شود.
    """
    result = []
    for config in apps.get_app_configs():
        module = getattr(config, "nikyar_module", None)
        result.extend((path, module.code if module else None) for path in getattr(config, "nikyar_user_linkers", []))
    return result


def file_owners() -> list[FileOwnerSpec]:
    """صاحب‌های فایل اعلام‌شده‌ی برنامه‌ها؛ هسته ارجاع و دسترسی فایل ماژول را از همین‌جا می‌خواند."""
    return [spec for config in apps.get_app_configs() for spec in getattr(config, "nikyar_file_owners", [])]


def file_access_checkers() -> list[tuple[str, str | None]]:
    """
    (مسیر تابع دسترسی فایل، کد ماژول اعلام‌کننده یا None برای هسته)؛ تابع (user, stored_file) -> bool.
    از can_access صاحب‌های فایل و اعلام مستقیم nikyar_file_access ساخته می‌شود.
    """
    result = []
    for config in apps.get_app_configs():
        module = getattr(config, "nikyar_module", None)
        code = module.code if module else None
        result.extend((spec.can_access, code) for spec in getattr(config, "nikyar_file_owners", []) if spec.can_access)
        result.extend((path, code) for path in getattr(config, "nikyar_file_access", []))
    return result


def enum_overrides() -> dict[str, str]:
    """نام enum سند API ← مسیر انتخاب‌های مدل؛ هر ماژول enum خودش را اعلام می‌کند، نه تنظیمات هسته."""
    return {name: path for config in apps.get_app_configs() for name, path in getattr(config, "nikyar_enum_overrides", {}).items()}


def public_documents() -> dict[str, PublicDocumentSpec]:
    return {spec.code: spec for config in apps.get_app_configs() for spec in getattr(config, "nikyar_public_documents", [])}
