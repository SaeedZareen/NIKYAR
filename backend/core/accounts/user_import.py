"""
ورود گروهی حساب‌های کاربری از اکسل (بسته‌ی اصلاحی ۷؛ روز اول سازمان).

همان الگوی واردات پرونده‌ی پرسنلی: فایل نمونه، نگاشت سرستون، پیش‌نمایش خطای هر ردیف پیش از ثبت.
هر ردیف: نام، نام خانوادگی، نام کاربری یا موبایل، سمت سازمانی، نقش و گذرواژه‌ی موقت با تغییر اجباری
در ورود اول؛ کد پرسنلی/کد ملی برای اتصال خودکار به پرونده (از ثبت‌نام nikyar_user_linkers ماژول‌ها).

رفتارهای صریح و آزموده:
- ردیف تکراری (نام کاربری یا موبایل موجود، یا تکرار در همین فایل) در پیش‌نمایش رد می‌شود؛ واردات
  حساب موجود را به‌روز نمی‌کند و گذرواژه‌اش را عوض نمی‌کند.
- سقف کاربران فعال لایسنس دور زده نمی‌شود: پیش‌نمایش نشان می‌دهد چند ردیف به‌علت سقف رد می‌شوند و
  ثبت فقط ردیف‌های درستِ در سقف است؛ ثبت ناقص بی‌صدا رخ نمی‌دهد.
- نقش فقط وقتی داده می‌شود که واردکننده خودش همه‌ی مجوزهایش را داشته باشد (سد granter، بسته‌ی ۳).
- سمت با عنوان و واحد پیدا می‌شود؛ عنوان چندواحدی بی واحد خطای ردیف است، نه حدس.
"""

from __future__ import annotations

import re

from django.contrib.auth import password_validation
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from core.audit.models import AuditLog
from core.audit.service import record
from core.kernel import spreadsheet
from core.kernel.api import BusinessError
from core.kernel.registry import user_linkers
from core.kernel.validators import fa_digits, normalize_mobile, only_digits, validate_mobile
from core.licensing import service as licensing
from core.org.models import Assignment, OrgUnit, Position

from . import security
from .models import Role, User
from .serializers import granter_permissions

FA = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
GENDERS = {"male": "مرد", "female": "زن"}

# کلید ← عنوان سرستون
COLUMNS = {
    "first_name": "نام",
    "last_name": "نام خانوادگی",
    "username": "نام کاربری",
    "mobile": "موبایل",
    "email": "ایمیل",
    "gender": "جنسیت",
    "position": "سمت سازمانی",
    "unit": "واحد",
    "role": "نقش",
    "password": "گذرواژه‌ی موقت",
    "personnel_code": "کد پرسنلی",
    "national_code": "کد ملی",
}
REQUIRED = ("first_name", "last_name", "password")


def columns() -> list[dict]:
    return [{"key": k, "label": label} for k, label in COLUMNS.items()]


def inspect(upload) -> dict:
    headers, rows = spreadsheet.read_rows(upload)
    return {"headers": headers, "suggested": spreadsheet.suggest_mapping(headers, columns()), "columns": columns(), "row_count": len(rows)}


def template() -> bytes:
    """فایل خالی با سرستون‌ها و برگه‌ی راهنمای مقدارهای مجاز (سمت‌ها و نقش‌های امروز سازمان)."""
    book, _sheet = spreadsheet.make_book(list(COLUMNS.values()), "حساب‌ها")
    guide = book.create_sheet("راهنما")
    guide.sheet_view.rightToLeft = True
    guide.append(["ستون", "مقدارهای مجاز"])
    guide.append(["نام کاربری یا موبایل", "دست‌کم یکی لازم است؛ بی نام کاربری، موبایل نام کاربری می‌شود. نام کاربری یا موبایل موجود رد می‌شود."])
    guide.append(["گذرواژه‌ی موقت", "برای هر ردیف لازم است و کاربر در ورود اول مجبور به تغییرش است."])
    guide.append(["جنسیت", "، ".join(GENDERS.values())])
    guide.append(
        [
            "سمت سازمانی",
            "عنوان سمت؛ اگر همان عنوان در چند واحد هست، ستون «واحد» هم لازم است: " + "، ".join(Position.objects.values_list("title", flat=True)[:200]),
        ]
    )
    guide.append(["واحد", "، ".join(OrgUnit.objects.values_list("name", flat=True)[:200])])
    guide.append(["نقش", "، ".join(Role.objects.values_list("name", flat=True)[:200])])
    guide.append(["کد پرسنلی / کد ملی", "برای اتصال خودکار حساب به پرونده‌ی پرسنلی؛ پرونده باید پیش‌تر وارد شده باشد."])
    guide.column_dimensions["A"].width = 22
    guide.column_dimensions["B"].width = 110
    return spreadsheet.book_bytes(book)


def _mobile(raw: str) -> str:
    digits = only_digits(raw.translate(FA))
    if len(digits) == 10 and digits.startswith("9"):
        digits = "0" + digits
    validate_mobile(digits)
    return normalize_mobile(digits)


def _link(user, keys: dict, commit: bool) -> tuple[str, str]:
    """یادداشت و خطای اتصال از اتصال‌دهنده‌های ماژول‌های فعال در لایسنس."""
    notes = []
    for path, module in user_linkers():
        if not licensing.module_enabled(module):
            continue
        result = import_string(path)(user, keys, commit)
        if result.get("error"):
            return "", result["error"]
        if result.get("note"):
            notes.append(result["note"])
    return " ".join(notes), ""


def _row(values: dict[str, str], request, seen: dict[str, set]) -> tuple[dict, dict[str, str]]:
    """داده‌ی ساخت حساب و خطای هر فیلد یک ردیف؛ seen نام کاربری/موبایل ردیف‌های قبلی فایل است."""
    data: dict = {}
    errors: dict[str, str] = {}
    for key in REQUIRED:
        if not values.get(key, "").strip():
            errors[key] = f"«{COLUMNS[key]}» لازم است."
    data["first_name"] = values.get("first_name", "").strip()
    data["last_name"] = values.get("last_name", "").strip()
    if len(data["first_name"]) > 150 or len(data["last_name"]) > 150:
        errors["first_name"] = "نام و نام خانوادگی حداکثر ۱۵۰ نویسه‌اند."

    mobile = ""
    if values.get("mobile", "").strip():
        try:
            mobile = _mobile(values["mobile"])
        except Exception:
            errors["mobile"] = "شماره‌ی موبایل معتبر نیست؛ مثل ۰۹۱۲۱۲۳۴۵۶۷ بنویسید."
    data["mobile"] = mobile
    username = values.get("username", "").strip() or mobile
    if not username:
        errors["username"] = "«نام کاربری» یا «موبایل» لازم است."
    else:
        try:
            UnicodeUsernameValidator()(username)
        except DjangoValidationError:
            errors["username"] = "نام کاربری فقط حرف، رقم و @ . + - _ می‌پذیرد."
    data["username"] = username
    if username and username in seen["username"]:
        errors["username"] = "این نام کاربری در ردیف دیگری از همین فایل هم آمده است."
    elif username and User.objects.filter(username=username).exists():
        errors["username"] = "این نام کاربری قبلاً برای کاربر دیگری ثبت شده است؛ واردات حساب موجود را به‌روز نمی‌کند."
    if mobile and mobile in seen["mobile"]:
        errors["mobile"] = "این موبایل در ردیف دیگری از همین فایل هم آمده است."
    elif mobile and User.objects.filter(mobile=mobile).exists():
        errors["mobile"] = "حسابی با این موبایل قبلاً ثبت شده است؛ واردات حساب موجود را به‌روز نمی‌کند."
    seen["username"].add(username)
    if mobile:
        seen["mobile"].add(mobile)

    email = values.get("email", "").strip()
    if email and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        errors["email"] = "نشانی ایمیل معتبر نیست."
    data["email"] = email

    gender = values.get("gender", "").strip()
    data["gender"] = next((code for code, label in GENDERS.items() if gender in (code, label)), "")
    if gender and not data["gender"]:
        errors["gender"] = "یکی از «مرد» یا «زن» را بنویسید."

    unit = None
    if values.get("unit", "").strip():
        unit = OrgUnit.objects.filter(name=values["unit"].strip()).first()
        if unit is None:
            errors["unit"] = f"واحد «{values['unit'].strip()}» در ساختار سازمانی نیست."
    data["position"] = None
    if values.get("position", "").strip():
        positions = Position.objects.filter(title=values["position"].strip(), is_active=True)
        if unit is not None:
            positions = positions.filter(unit=unit)
        found = list(positions.select_related("unit")[:2])
        if not found:
            errors["position"] = f"سمت «{values['position'].strip()}»" + (f" در واحد «{unit.name}»" if unit else "") + " در ساختار سازمانی نیست."
        elif len(found) > 1:
            errors["position"] = f"سمت «{values['position'].strip()}» در چند واحد هست؛ ستون «واحد» را هم پر کنید."
        else:
            data["position"] = found[0]

    data["role"] = None
    if values.get("role", "").strip():
        role = Role.objects.filter(name=values["role"].strip()).first()
        if role is None:
            errors["role"] = f"نقش «{values['role'].strip()}» وجود ندارد؛ اول آن را در «نقش‌ها» بسازید."
        elif not set(role.permissions) <= granter_permissions(request.user):
            errors["role"] = f"نقش «{role.name}» مجوزهایی دارد که خودتان ندارید و نمی‌توانید آن را بدهید."
        else:
            data["role"] = role

    password = values.get("password", "")
    data["password"] = password
    if password and "username" not in errors:
        probe = User(username=username, first_name=data["first_name"], last_name=data["last_name"], email=email)
        try:
            password_validation.validate_password(password, probe)
        except DjangoValidationError as exc:
            errors["password"] = exc.messages[0]

    data["keys"] = {
        "personnel_code": values.get("personnel_code", "").strip().translate(FA),
        "national_code": only_digits(values.get("national_code", "").translate(FA)).zfill(10) if values.get("national_code", "").strip() else "",
        "mobile": mobile,
    }
    return data, errors


def run(upload, mapping: dict[str, str], request, commit: bool) -> dict:
    """پیش‌نمایش یا ثبت؛ هر ردیف {row, username, name, action, errors, link_note} و شمارش و وضعیت سقف."""
    headers, rows = spreadsheet.read_rows(upload)
    keys = {h: mapping.get(h) for h in headers if mapping.get(h) in COLUMNS}
    missing = [COLUMNS[k] for k in REQUIRED if k not in keys.values()]
    if missing:
        raise BusinessError(f"ستون‌های {'، '.join(f'«{m}»' for m in missing)} را نگاشت کنید.")
    if "username" not in keys.values() and "mobile" not in keys.values():
        raise BusinessError("ستون «نام کاربری» یا «موبایل» را نگاشت کنید.")

    status = licensing.status()
    active = licensing.active_users()
    capacity = max(status.max_users - active, 0)
    results, valid = [], []
    seen: dict[str, set] = {"username": set(), "mobile": set()}
    over_capacity = 0
    for index, row in enumerate(rows, start=2):
        values = {key: row[headers.index(header)] for header, key in keys.items()}
        data, errors = _row(values, request, seen)
        note = ""
        if not errors:
            note, link_error = _link(None, data["keys"], commit=False)
            if link_error:
                errors["personnel_code" if data["keys"]["personnel_code"] else "national_code"] = link_error
        if not errors and len(valid) >= capacity:
            over_capacity += 1
            kind = "دوره‌ی آزمایشی" if status.kind == "trial" else "لایسنس"
            errors["username"] = (
                f"سقف کاربران فعال {kind} ({fa_digits(status.max_users)} کاربر) پر است و این ردیف ثبت نمی‌شود؛ "
                "کاربری را غیرفعال کنید یا لایسنس با کاربر بیشتر بگیرید."
            )
        result = {
            "row": index,
            "username": data["username"],
            "name": f"{data['first_name']} {data['last_name']}".strip(),
            "action": "error" if errors else "create",
            "link_note": note,
        }
        if errors:
            result["errors"] = {COLUMNS.get(k, "ردیف"): v for k, v in errors.items()}
        else:
            valid.append(data)
        results.append(result)

    if commit and valid:
        with transaction.atomic():
            # سقف در لحظه‌ی ثبت دوباره سنجیده می‌شود؛ پیش‌نمایش قول ثبت همه‌ی ردیف‌ها نیست.
            licensing.check_user_capacity(len(valid))
            for data in valid:
                user = User(
                    username=data["username"],
                    first_name=data["first_name"],
                    last_name=data["last_name"],
                    email=data["email"],
                    mobile=data["mobile"],
                    gender=data["gender"],
                )
                user.save()
                if data["role"] is not None:
                    user.roles.add(data["role"])
                security.set_password(user, data["password"], temporary=True)
                if data["position"] is not None:
                    Assignment.objects.create(user=user, position=data["position"], start_date=timezone.localdate(), is_primary=True)
                _link(user, data["keys"], commit=True)
                record(request, AuditLog.Action.CREATE, user, {"username": {"label": "نام کاربری", "old": "", "new": user.username}})
    counts = {
        "create": sum(1 for r in results if r["action"] == "create"),
        "error": sum(1 for r in results if r["action"] == "error"),
        "over_capacity": over_capacity,
    }
    return {
        "rows": results,
        "counts": counts,
        "license": {"max_users": status.max_users, "active_users": active, "capacity_left": capacity},
        "committed": bool(commit and valid),
    }
