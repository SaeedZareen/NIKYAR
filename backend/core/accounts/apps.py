from django.apps import AppConfig

from core.kernel.registry import LookupItemSpec, LookupSpec, NotificationKind, ReadyRole


class AccountsConfig(AppConfig):
    name = "core.accounts"
    label = "accounts"
    verbose_name = "کاربران و نقش‌ها"
    nikyar_permissions = {
        "accounts.users.view": "مشاهده‌ی کاربران",
        "accounts.users.manage": "تعریف و ویرایش کاربران",
        "accounts.roles.manage": "تعریف نقش‌ها و مجوزها",
    }
    # نقش‌های آماده‌ی روز اول: کمترین مجوز لازم هر جایگاه؛ مجوز حساس (لایسنس) در هیچ‌کدام نیست.
    nikyar_ready_roles = [
        ReadyRole(name="کارمند", description="کاربر عادی سازمان: کارتابل، درخواست‌ها و فرم‌ها؛ بدون مجوز مدیریتی."),
        ReadyRole(
            name="مدیر واحد",
            description="مشاهده‌ی کاربران و ساختار سازمانی؛ تأیید درخواست‌های واحد از کارتابل خودش.",
            permissions=("accounts.users.view", "org.view"),
        ),
        ReadyRole(
            name="مدیر سامانه",
            description="راهبر سامانه: کاربران، نقش‌ها، تنظیمات، ساختار سازمانی، پشتیبان و سوابق؛ بدون مدیریت لایسنس.",
            permissions=(
                "accounts.users.view",
                "accounts.users.manage",
                "accounts.roles.manage",
                "audit.view",
                "backup.manage",
                "delegation.manage",
                "jobs.manage",
                "lookups.manage",
                "monitoring.view",
                "org.view",
                "org.manage",
                "settings.manage",
                "workcalendar.manage",
            ),
        ),
    ]
    nikyar_lookups = [
        LookupSpec(
            code="gender",
            name="جنسیت",
            system=True,
            description="عنوان خطاب کاربران (آقای / خانم) بر اساس این فهرست است.",
            items=[LookupItemSpec("male", "مرد"), LookupItemSpec("female", "زن")],
        ),
    ]
    nikyar_notifications = [
        NotificationKind(
            code="accounts.created",
            title="ایجاد حساب کاربری",
            template="{name}، حساب کاربری شما در نیک‌یار ساخته شد. نام کاربری: {username}",
            placeholders={"name": ("نام کاربر با عنوان", "خانم زهرا موسوی"), "username": ("نام کاربری", "zmousavi")},
            channels=("email",),
        ),
        NotificationKind(
            code="accounts.password_changed",
            title="تغییر گذرواژه",
            template="گذرواژه‌ی شما در {when} توسط {by} تغییر کرد. اگر این کار شما نبوده، به راهبر سامانه خبر دهید.",
            placeholders={"when": ("زمان تغییر", "۱۴۰۵/۰۸/۱۶ ۱۰:۲۰"), "by": ("تغییردهنده", "خودتان")},
            channels=("sms", "email"),
        ),
        NotificationKind(
            code="accounts.login_code",
            title="کد ورود (رمز دوم)",
            template="کد ورود به نیک‌یار: {code}\nاین کد را به هیچ‌کس ندهید.",
            placeholders={"code": ("کد", "۴۸۲۹۱۶")},
            channels=("sms",),
            direct=True,
        ),
        NotificationKind(
            code="accounts.reset_code",
            title="کد بازیابی گذرواژه",
            template="کد بازیابی گذرواژه‌ی نیک‌یار: {code}\nاگر این درخواست از شما نبوده، به راهبر سامانه خبر دهید.",
            placeholders={"code": ("کد", "۴۸۲۹۱۶")},
            channels=("sms",),
            direct=True,
        ),
        NotificationKind(
            code="accounts.locked",
            title="قفل شدن حساب",
            template="حساب شما پس از چند تلاش ناموفق ورود تا {until} قفل شد. اگر این تلاش‌ها کار شما نبوده، به راهبر سامانه خبر دهید.",
            placeholders={"until": ("پایان قفل", "۱۴۰۵/۰۸/۱۶ ۱۰:۳۵")},
            channels=("sms", "email"),
        ),
    ]
