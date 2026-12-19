"""
پوشاندن داده‌ی حساس در سوابق تغییرات: شبا، شماره‌ی حساب و کارت، کد ملی، شماره‌ی شناسنامه،
موبایل و شماره‌ی بیمه/مدرک کامل نگه داشته نمی‌شوند و فقط چهار رقم آخرشان برای پیگیری تغییر می‌ماند.
خواندن سوابق فقط مجوز audit.view می‌خواهد، پس سابقه نباید تاریخچه‌ی کامل مالی و هویتی کارکنان باشد.
"""

import re

# نام فیلدهایی که مقدارشان همیشه پوشیده ثبت می‌شود (در هر مدلی).
SENSITIVE_FIELDS = {
    "iban",
    "account_number",
    "card_number",
    "national_code",
    "id_number",
    "mobile",
}
# «number» به‌تنهایی عمومی است؛ فقط در این مدل‌ها شماره‌ی حساس است.
SENSITIVE_MODEL_FIELDS = {
    ("hr.insurance", "number"),
    ("hr.document", "number"),
    ("hr.dependent", "national_code"),
}
# کلیدهای اطلاعات تکمیلی (extra) و مانند آن که نامشان حساسیت را نشان می‌دهد.
SENSITIVE_KEY_PARTS = ("iban", "card", "account", "national", "insurance", "mobile", "sheba")

_IBAN = re.compile(r"\bIR\d{24}\b", re.IGNORECASE)
_CARD = re.compile(r"(?<!\d)\d{16}(?!\d)")
# در نمایش متنی dict اطلاعات تکمیلی: 'salary_iban': 'IR…' یا "mobile": "0912…"
_KEYED = re.compile(r"""(['"])(?P<key>[^'"]*(?:iban|card|account|national|insurance|mobile|sheba)[^'"]*)\1\s*:\s*(['"])(?P<value>[^'"]*)\3""", re.IGNORECASE)


def mask_value(value) -> str:
    """چهار رقم/نویسه‌ی آخر می‌ماند و بقیه پوشیده می‌شود؛ مقدار کوتاه کامل پوشیده است."""
    text = "" if value is None else str(value)
    if not text:
        return ""
    if len(text) <= 4:
        return "•••"
    return f"•••{text[-4:]}"


def mask_text(text: str) -> str:
    """شبا و شماره‌ی کارت هرجا در متن آمده باشند پوشیده می‌شوند (عنوان رکورد، متن اطلاعات تکمیلی)."""
    if not text:
        return text
    text = _KEYED.sub(lambda m: f"{m.group(1)}{m.group('key')}{m.group(1)}: {m.group(3)}{mask_value(m.group('value'))}{m.group(3)}", text)
    text = _IBAN.sub(lambda m: mask_value(m.group(0)), text)
    return _CARD.sub(lambda m: mask_value(m.group(0)), text)


def _mask_any(value, sensitive: bool):
    if isinstance(value, dict):
        return {key: _mask_any(item, sensitive or _key_is_sensitive(key)) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_mask_any(item, sensitive) for item in value]
    if isinstance(value, str):
        return mask_value(value) if sensitive and value else mask_text(value)
    return value


def _key_is_sensitive(key) -> bool:
    name = str(key).lower()
    return name in SENSITIVE_FIELDS or any(part in name for part in SENSITIVE_KEY_PARTS)


def mask_changes(model_label: str, changes: dict | None) -> dict:
    """رونوشت پوشیده‌ی تغییرات؛ ساختار {field: {label, old, new}} و شکل‌های دستی دیگر هم پوشش داده می‌شوند."""
    if not changes:
        return {}
    masked = {}
    for field, change in changes.items():
        sensitive = field in SENSITIVE_FIELDS or (model_label, field) in SENSITIVE_MODEL_FIELDS
        if isinstance(change, dict) and ("old" in change or "new" in change):
            masked[field] = {
                **change,
                "old": _mask_any(change.get("old", ""), sensitive),
                "new": _mask_any(change.get("new", ""), sensitive),
            }
        else:
            masked[field] = _mask_any(change, sensitive)
    return masked


def mask_object_repr(model_label: str, instance, text: str) -> str:
    """عنوان رکورد (مثلاً __str__ حساب بانکی که خود شباست) هم پوشیده ثبت می‌شود."""
    masked = mask_text(text or "")
    if instance is None and any(model == model_label for model, _field in SENSITIVE_MODEL_FIELDS):
        # ردیف گذشته‌ی بیمه/مدرک: شماره در عنوان رکورد است و نمونه‌ی زنده‌ای برای تطبیق دقیق نیست.
        masked = re.sub(r"(?<!\d)\d{6,}(?!\d)", lambda m: mask_value(m.group(0)), masked)
    if instance is not None:
        for field in instance._meta.get_fields():
            name = getattr(field, "name", "")
            if name in SENSITIVE_FIELDS or (model_label, name) in SENSITIVE_MODEL_FIELDS:
                value = getattr(instance, getattr(field, "attname", name), None)
                if value and str(value) in masked:
                    masked = masked.replace(str(value), mask_value(value))
    return masked
