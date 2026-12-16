"""
نقش‌های آماده‌ی روز اول (بسته‌ی اصلاحی ۷): سازمان تازه با نقش‌های حداقلیِ مستند شروع می‌کند، نه از صفر.

نقش‌ها از ثبت‌نام برنامه‌ها می‌آیند (nikyar_ready_roles) و فقط اگر نقشی با آن نام نباشد ساخته می‌شوند؛
تغییر بعدی سازمان بازنویسی نمی‌شود. نقش دارای جایگاه (slot) اگر سازمان هنوز برای آن جایگاه نقشی در
تنظیمات تعیین نکرده باشد، پیش‌فرض همان جایگاه می‌شود تا فرایند آماده‌ی مرخصی/مأموریت بی تنظیم دستی
گیرنده داشته باشد؛ نگاشت تعیین‌شده‌ی سازمان هرگز عوض نمی‌شود.
"""

from core.kernel.registry import all_permissions, ready_roles, role_slots
from core.licensing.service import module_enabled
from core.settings import service as settings_service

from .models import Role


def ensure_ready_roles(request=None) -> dict[str, Role]:
    """ساخت نقش‌های آماده‌ی غایب و نگاشت پیش‌فرض جایگاه‌های خالی؛ نام ← نقش."""
    known = all_permissions()
    roles: dict[str, Role] = {}
    defaults: dict[str, dict[str, int]] = {}
    slots = role_slots()
    for spec, module in ready_roles():
        if not module_enabled(module):
            continue
        role, _created = Role.objects.get_or_create(
            name=spec.name,
            defaults={"description": spec.description, "permissions": sorted(p for p in spec.permissions if p in known)},
        )
        roles[spec.name] = role
        slot = slots.get(spec.slot) if spec.slot else None
        if slot and slot.settings_section and slot.role_id() is None:
            defaults.setdefault(slot.settings_section, {})[slot.settings_field] = role.pk
    for section, values in defaults.items():
        current = settings_service.read(section)
        merged = {**current, **{k: v for k, v in values.items() if current.get(k) is None}}
        if merged != current:
            if request is not None:
                settings_service.write(request, section, merged)
            else:
                from core.settings.models import SettingsValue

                SettingsValue.objects.update_or_create(section=section, defaults={"values": merged})
    return roles
