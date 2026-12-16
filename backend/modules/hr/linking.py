"""
اتصال حساب کاربری به پرونده‌ی پرسنلی با کلید پایدار (بسته‌ی اصلاحی ۷).

واردات حساب (هسته) این تابع را از ثبت‌نام nikyar_user_linkers صدا می‌زند؛ هسته ماژول را نمی‌شناسد.
کد پرسنلی یا کد ملیِ صریحِ ردیف اگر پرونده‌ای نیابد یا پرونده به حساب دیگری وصل باشد خطای ردیف است
(مدیر فایل را اصلاح می‌کند، نه اینکه حساب بی‌صدا بی‌پرونده بماند)؛ اتصال با موبایل فقط وقتی است که
دقیقاً یک پرونده‌ی بی‌حساب با آن موبایل باشد و نبودنش فقط یادداشت ردیف است، چون واردات حساب پیش از
واردات پرونده‌ها هم راه درستی است.
"""

from .models import Employee


def _find(keys: dict) -> tuple[Employee | None, str, str]:
    """(پرونده، یادداشت، خطا) از کلیدهای ردیف واردات حساب."""
    for field, label in (("personnel_code", "کد پرسنلی"), ("national_code", "کد ملی")):
        value = (keys.get(field) or "").strip()
        if value:
            employee = Employee.objects.filter(**{field: value}).first()
            if employee is None:
                return None, "", f"پرونده‌ی پرسنلی با {label} «{value}» پیدا نشد؛ اول پرونده‌ها را وارد کنید یا {label} را اصلاح کنید."
            return employee, f"به پرونده‌ی پرسنلی {employee.personnel_code} وصل می‌شود.", ""
    mobile = (keys.get("mobile") or "").strip()
    if mobile:
        matches = list(Employee.objects.filter(mobile=mobile)[:2])
        if len(matches) == 1:
            return matches[0], f"با موبایل به پرونده‌ی پرسنلی {matches[0].personnel_code} وصل می‌شود.", ""
        if len(matches) > 1:
            return None, "چند پرونده با این موبایل هست؛ اتصال خودکار انجام نشد و کد پرسنلی را در فایل بیاورید.", ""
        return None, "پرونده‌ای با این موبایل پیدا نشد؛ حساب بی‌پرونده ساخته می‌شود.", ""
    return None, "کلید اتصال به پرونده (کد پرسنلی، کد ملی یا موبایل) در ردیف نیست.", ""


def link_user(user, keys: dict, commit: bool) -> dict:
    """پیش‌نمایش (commit=False، user ممکن است None باشد) یا اتصال واقعی؛ خروجی {note, error}."""
    employee, note, error = _find(keys)
    if error or employee is None:
        return {"note": note, "error": error}
    if employee.user_id is not None and (user is None or employee.user_id != user.pk):
        explicit = bool((keys.get("personnel_code") or keys.get("national_code") or "").strip())
        message = f"پرونده‌ی پرسنلی {employee.personnel_code} پیش‌تر به حساب دیگری وصل است."
        return {"note": "" if explicit else message, "error": message if explicit else ""}
    if commit and user is not None and employee.user_id is None:
        employee.user = user
        employee.save(update_fields=["user", "updated_at"])
    return {"note": note, "error": ""}


def link_employee(employee: Employee, commit: bool) -> str:
    """
    اتصال پرونده‌ی واردشده به حساب موجود با موبایل یکتا؛ یادداشت ردیف واردات پرونده.
    پرونده‌ی وصل‌شده دست نمی‌خورد؛ موبایل چندحسابه یا حسابی که پرونده‌ی دیگری دارد یادداشت می‌گیرد.
    """
    if employee.user_id is not None:
        return "پرونده به حساب کاربری وصل است."
    if not employee.mobile:
        return "موبایل پرونده خالی است؛ اتصال خودکار به حساب انجام نشد."
    from core.accounts.models import User

    users = list(User.objects.filter(mobile=employee.mobile)[:2])
    if not users:
        return "حسابی با این موبایل پیدا نشد؛ پرونده بی‌حساب می‌ماند."
    if len(users) > 1:
        return "چند حساب با این موبایل هست؛ اتصال خودکار انجام نشد."
    other = Employee.objects.filter(user=users[0]).exclude(pk=employee.pk).first()
    if other is not None:
        return f"حساب این موبایل به پرونده‌ی {other.personnel_code} وصل است؛ اتصال خودکار انجام نشد."
    if commit and employee.pk:
        employee.user = users[0]
        employee.save(update_fields=["user", "updated_at"])
    return f"به حساب کاربری «{users[0].username}» وصل می‌شود."
