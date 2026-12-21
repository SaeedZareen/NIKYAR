from django.apps import AppConfig

from core.kernel.registry import NotificationKind, SettingsSection, WorkflowAction


def _action(name: str):
    """تابع اقدام با بارگذاری دیرهنگام (مدل‌ها هنگام ساخت AppConfig هنوز آماده نیستند)."""

    def call(*args):
        from . import service

        return getattr(service, name)(*args)

    return call


class IntegrationsConfig(AppConfig):
    name = "core.integrations"
    label = "integrations"
    verbose_name = "اتصال بیرونی"
    nikyar_permissions = {"integrations.manage": "مدیریت اتصال بیرونی (کلید API و وب‌هوک)"}
    nikyar_settings = [
        SettingsSection(
            code="integrations",
            title="اتصال بیرونی",
            description="کلید اصلی اتصال نرم‌افزارهای دیگر، سقف نرخ کلیدها و سقف تلاش وب‌هوک؛ پیش‌فرض خاموش.",
            serializer="core.integrations.sections.IntegrationSettings",
        ),
    ]
    # اقدام «فراخوانی بیرونی» طراح فرایند (6.10 گام دوم): مقصد از مقصدهای تعریف‌شده‌ی
    # سازمان، اجرا از صف کار و اطلاع‌رسانی پس‌زمینه، نه دروازه‌ی تصمیم.
    nikyar_workflow_actions = [
        WorkflowAction(
            code="external_call",
            title="فراخوانی بیرونی",
            check=_action("check_external_call"),
            check_publish=_action("check_external_call_publish"),
            run=_action("run_external_call"),
        ),
    ]
    nikyar_notifications = [
        NotificationKind(
            code="integrations.webhook_failed",
            title="ناموفق ماندن ارسال وب‌هوک",
            template="ارسال وب‌هوک رویداد «{event}» به مقصد «{destination}» پس از {attempts} تلاش ناموفق ماند. جزئیات و ارسال دوباره در «اتصال بیرونی».",
            placeholders={
                "event": ("نوع رویداد", "request.finished"),
                "destination": ("نام مقصد", "نرم‌افزار حسابداری"),
                "attempts": ("تعداد تلاش", "۵"),
            },
            channels=("email",),
        ),
        NotificationKind(
            code="integrations.external_call_failed",
            title="ناموفق ماندن فراخوانی بیرونی فرایند",
            template="فراخوانی بیرونی «{title}» به مقصد «{destination}» پس از {attempts} تلاش ناموفق ماند؛ خود درخواست جلو رفته است. جزئیات و ارسال دوباره در «اتصال بیرونی».",
            placeholders={
                "title": ("عنوان اقدام", "ثبت در حسابداری"),
                "destination": ("نام مقصد", "نرم‌افزار حسابداری"),
                "attempts": ("تعداد تلاش", "۵"),
            },
            channels=("email",),
        ),
    ]
