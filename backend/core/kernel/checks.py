"""
System check قرارداد ماژول (بسته‌ی اصلاحی ۱۶، یافته‌ی P2-۵ بررسی هسته).

قرارداد ماژول بعدی در راه‌اندازی سنجیده می‌شود، نه هنگام درخواست کاربر: کد تکراری در هر
رجیستری (پیش‌تر «آخرین برنده» بی‌صدا بازنویسی می‌کرد)، کد مجوز ناشناخته در نقش آماده و
نقشه‌ی perms نماها، ارجاع رشته‌ای خراب، عمل نگاشت‌نشده‌ی نما (HasPerm پیش‌فرض بسته است)
و نمای ماژولی بی HasPerm که از گیت لایسنس رد می‌شد، همه خطای راه‌اندازی‌اند
(manage.py check و هر فرمان راه‌اندازی). نمای عمومی عمدی ماژول با nikyar_public = True
اعلام می‌شود. چک به پایگاه داده دست نمی‌زند.
"""

import re
import string

from django.apps import apps
from django.core.checks import Error, register
from django.utils.module_loading import import_string

_PREFIX = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def _err(code: str, message: str) -> Error:
    return Error(message, id=f"nikyar.{code}")


def _duplicates(errors: list, kind: str, entries) -> None:
    """entries: (کد، اعلام‌کننده)؛ هر کد فقط یک اعلام‌کننده می‌تواند داشته باشد."""
    seen: dict[str, str] = {}
    for code, owner in entries:
        if code in seen:
            errors.append(_err("E001", f"کد تکراری در رجیستری {kind}: «{code}» در {seen[code]} و {owner} اعلام شده است."))
        else:
            seen[code] = owner


def _resolve_ref(path: str):
    """مسیر نقطه‌دار، از جمله ویژگی تودرتو مثل «modules.x.models.Item.Status» (enum سند API)."""
    parts = path.split(".")
    for cut in range(len(parts) - 1, 0, -1):
        try:
            target = import_string(".".join(parts[: cut + 1]))
        except Exception:
            continue
        for attr in parts[cut + 1 :]:
            target = getattr(target, attr)
        return target
    return import_string(path)


def _check_ref(errors: list, path: str, owner: str, callable_required: bool = True) -> None:
    if not path:
        return
    try:
        target = _resolve_ref(path)
    except Exception as exc:
        errors.append(_err("E002", f"ارجاع رشته‌ای خراب در {owner}: «{path}» بارگذاری نمی‌شود ({type(exc).__name__})."))
        return
    if callable_required and not callable(target):
        errors.append(_err("E002", f"ارجاع رشته‌ای در {owner} فراخوانی‌پذیر نیست: «{path}»."))


def _specs(configs, attr: str):
    return [(spec, config) for config in configs for spec in getattr(config, attr, []) or []]


def _check_registry(configs) -> list:
    errors: list = []
    label = lambda c: getattr(c, "label", "?")  # noqa: E731

    permissions: dict[str, str] = {}
    for config in configs:
        for code in getattr(config, "nikyar_permissions", {}) or {}:
            if code in permissions:
                errors.append(_err("E001", f"کد تکراری در رجیستری مجوزها: «{code}» در {permissions[code]} و {label(config)} اعلام شده است."))
            permissions.setdefault(code, label(config))

    for attr, kind in [
        ("nikyar_lookups", "فهرست‌های پایه"),
        ("nikyar_settings", "بخش‌های تنظیمات"),
        ("nikyar_numbering", "شماره‌گذاری"),
        ("nikyar_notifications", "نوع‌های اعلان"),
        ("nikyar_workflow_actions", "اقدام‌های گردش کار"),
        ("nikyar_record_sources", "منبع‌های ارجاع"),
        ("nikyar_profile_values", "مقدارهای پروفایل"),
        ("nikyar_role_slots", "جایگاه‌های نقش"),
        ("nikyar_ready_processes", "فرایندهای آماده"),
        ("nikyar_custom_fields", "فیلدهای دلخواه"),
        ("nikyar_public_documents", "سندهای عمومی"),
    ]:
        _duplicates(errors, kind, [(spec.code, label(c)) for spec, c in _specs(configs, attr)])
    _duplicates(errors, "نقش‌های آماده", [(spec.name, label(c)) for spec, c in _specs(configs, "nikyar_ready_roles")])
    _duplicates(errors, "صاحب‌های فایل", [(spec.owner_type, label(c)) for spec, c in _specs(configs, "nikyar_file_owners")])
    _duplicates(
        errors,
        "پرچم‌های نشست",
        [(name, label(c)) for c in configs for name in getattr(c, "nikyar_session_flags", {}) or {}],
    )
    _duplicates(
        errors,
        "نام‌های enum سند API",
        [(name, label(c)) for c in configs for name in getattr(c, "nikyar_enum_overrides", {}) or {}],
    )

    modules = [(c.nikyar_module, c) for c in configs if getattr(c, "nikyar_module", None)]
    _duplicates(errors, "ماژول‌ها", [(spec.code, label(c)) for spec, c in modules])
    _duplicates(
        errors,
        "پیشوندهای API ماژول",
        [(str(getattr(c, "nikyar_api_prefix", "") or label(c)).strip("/"), label(c)) for _, c in modules],
    )
    for spec, config in modules:
        prefix = str(getattr(config, "nikyar_api_prefix", "") or label(config)).strip("/")
        if not _PREFIX.match(prefix):
            errors.append(_err("E003", f"پیشوند API ماژول «{spec.code}» نامعتبر است: «{prefix}»."))
        if not str(getattr(config, "name", "")).startswith("modules."):
            errors.append(_err("E003", f"ماژول «{spec.code}» باید زیر backend/modules باشد، نه «{getattr(config, 'name', '?')}»."))

    for spec, config in _specs(configs, "nikyar_lookups"):
        _duplicates(errors, f"گزینه‌های فهرست «{spec.code}»", [(item.code, label(config)) for item in spec.items])

    settings_codes = {spec.code for spec, _ in _specs(configs, "nikyar_settings")}
    slot_codes = {spec.code for spec, _ in _specs(configs, "nikyar_role_slots")}
    custom_codes = {spec.code for spec, _ in _specs(configs, "nikyar_custom_fields")}

    # ارجاع‌های رشته‌ای: خرابی‌شان در راه‌اندازی دیده شود، نه وسط درخواست کاربر.
    for spec, config in _specs(configs, "nikyar_settings"):
        _check_ref(errors, spec.serializer, f"بخش تنظیمات «{spec.code}» ({label(config)})")
    for spec, config in _specs(configs, "nikyar_record_sources"):
        _check_ref(errors, spec.provider, f"منبع ارجاع «{spec.code}» ({label(config)})")
    for spec, config in _specs(configs, "nikyar_public_documents"):
        _check_ref(errors, spec.provider, f"سند عمومی «{spec.code}» ({label(config)})")
    for spec, config in _specs(configs, "nikyar_profile_values"):
        _check_ref(errors, spec.resolve, f"مقدار پروفایل «{spec.code}» ({label(config)})")
    for spec, config in _specs(configs, "nikyar_role_slots"):
        _check_ref(errors, spec.resolve, f"جایگاه نقش «{spec.code}» ({label(config)})")
        if spec.settings_section and spec.settings_section not in settings_codes:
            errors.append(_err("E004", f"جایگاه نقش «{spec.code}» به بخش تنظیمات ناشناخته اشاره می‌کند: «{spec.settings_section}»."))
    for spec, config in _specs(configs, "nikyar_ready_processes"):
        _check_ref(errors, spec.build, f"فرایند آماده‌ی «{spec.code}» ({label(config)})")
        _check_ref(errors, spec.check, f"بررسی فرایند آماده‌ی «{spec.code}» ({label(config)})")
    for config in configs:
        for name, path in (getattr(config, "nikyar_session_flags", {}) or {}).items():
            _check_ref(errors, path, f"پرچم نشست «{name}» ({label(config)})")
        for path in getattr(config, "nikyar_user_linkers", []) or []:
            _check_ref(errors, path, f"اتصال حساب کاربر ({label(config)})")
        for path in getattr(config, "nikyar_file_access", []) or []:
            _check_ref(errors, path, f"دسترسی فایل ({label(config)})")
        _check_ref(errors, getattr(config, "nikyar_demo_seed", "") or "", f"داده‌ی نمونه ({label(config)})")
        for name, path in (getattr(config, "nikyar_enum_overrides", {}) or {}).items():
            _check_ref(errors, path, f"enum سند API «{name}» ({label(config)})", callable_required=False)

    for spec, config in _specs(configs, "nikyar_workflow_actions"):
        if not callable(spec.check) or not callable(spec.run) or (spec.check_publish is not None and not callable(spec.check_publish)):
            errors.append(_err("E002", f"اقدام گردش کار «{spec.code}» ({label(config)}) تابع بررسی/اجرا ندارد."))

    for spec, _ in _specs(configs, "nikyar_notifications"):
        fields = {name for _, name, _, _ in string.Formatter().parse(spec.template) if name}
        unknown = fields - set(spec.placeholders)
        if unknown:
            errors.append(_err("E004", f"متن اعلان «{spec.code}» جای‌گذار اعلام‌نشده دارد: {sorted(unknown)}."))

    for spec, config in _specs(configs, "nikyar_ready_roles"):
        for code in spec.permissions:
            if code not in permissions:
                errors.append(_err("E005", f"نقش آماده‌ی «{spec.name}» ({label(config)}) مجوز ناشناخته دارد: «{code}»."))
        if spec.slot and spec.slot not in slot_codes:
            errors.append(_err("E004", f"نقش آماده‌ی «{spec.name}» به جایگاه نقش ناشناخته اشاره می‌کند: «{spec.slot}»."))

    for spec, config in _specs(configs, "nikyar_file_owners"):
        _check_ref(errors, spec.can_access, f"دسترسی فایل صاحب «{spec.owner_type}» ({label(config)})")
        if spec.custom_fields_code and spec.custom_fields_code not in custom_codes:
            errors.append(_err("E004", f"صاحب فایل «{spec.owner_type}» به فیلدهای دلخواه ناشناخته اشاره می‌کند: «{spec.custom_fields_code}»."))
        try:
            model = apps.get_model(spec.model)
        except Exception:
            model = None
        if model is None:
            errors.append(_err("E004", f"صاحب فایل «{spec.owner_type}» مدل ناشناخته دارد: «{spec.model}»."))
        elif spec.json_field and spec.json_field not in {f.name for f in model._meta.get_fields()}:
            errors.append(_err("E004", f"صاحب فایل «{spec.owner_type}» فیلد JSON ندارد: «{spec.model}.{spec.json_field}»."))

    return errors, set(permissions)


def _routed_views():
    """(کلاس نما، عمل‌ها) از روی نشانی‌های واقعی؛ عمل‌های ViewSet از نگاشت router می‌آید."""
    from django.urls import get_resolver

    found: dict[type, set] = {}

    def walk(patterns):
        for pattern in patterns:
            if hasattr(pattern, "url_patterns"):
                walk(pattern.url_patterns)
                continue
            callback = pattern.callback
            cls = getattr(callback, "cls", None) or getattr(callback, "view_class", None)
            if cls is None:
                continue
            actions = set((getattr(callback, "actions", None) or {}).values())
            if not actions:
                for klass in cls.__mro__:
                    if klass.__name__ in ("APIView", "View", "object"):
                        break
                    actions |= {m for m in ("get", "post", "put", "patch", "delete") if m in klass.__dict__}
            found.setdefault(cls, set()).update(actions)

    walk(get_resolver().url_patterns)
    return list(found.items())


def _check_views(views, known_permissions: set) -> list:
    errors = []
    for cls, actions in views:
        name = f"{cls.__module__}.{cls.__qualname__}"
        permission_classes = getattr(cls, "permission_classes", None) or []
        has_perm_gate = any(p.__name__ == "HasPerm" for p in permission_classes)
        config = apps.get_containing_app_config(cls.__module__)
        if config is not None and getattr(config, "nikyar_module", None) and not has_perm_gate and not getattr(cls, "nikyar_public", False):
            errors.append(_err("E010", f"نمای ماژولی {name} HasPerm ندارد و از گیت لایسنس ماژول رد می‌شود؛ نمای عمومی عمدی nikyar_public = True می‌خواهد."))
            continue
        if not has_perm_gate:
            continue
        perms = getattr(cls, "perms", None)
        if not isinstance(perms, dict):
            errors.append(_err("E011", f"نمای {name} نقشه‌ی perms ندارد؛ هر عمل باید صریح نگاشت شود (None یعنی هر کاربر واردشده)."))
            continue
        for action in sorted(actions):
            if action not in perms and "*" not in perms:
                errors.append(_err("E011", f"عمل «{action}» نمای {name} در perms نگاشت نشده است؛ پیش‌فرض بسته است و باید صریح اعلام شود."))
        for key, code in perms.items():
            if code is not None and code not in known_permissions:
                errors.append(_err("E012", f"نمای {name} برای «{key}» مجوز ناشناخته دارد: «{code}»."))
    return errors


def check_module_contract(configs=None, views=None) -> list:
    """همه‌ی خطاهای قرارداد ماژول؛ خالی یعنی قرارداد سالم است."""
    configs = list(apps.get_app_configs()) if configs is None else list(configs)
    errors, known_permissions = _check_registry(configs)
    if views is None:
        views = _routed_views()
    errors.extend(_check_views(views, known_permissions))
    return errors


@register()
def module_contract_check(app_configs=None, **kwargs):
    return check_module_contract()
