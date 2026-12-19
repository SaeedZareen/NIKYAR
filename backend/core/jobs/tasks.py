from core.kernel.validators import fa_digits

from . import service
from .registry import Daily, task


@task("jobs.cleanup", "پاک‌سازی سابقه‌ی کارهای قدیمی", schedule=Daily(lambda: "04:10"))
def cleanup_jobs() -> str:
    return f"{fa_digits(service.cleanup())} سابقه‌ی قدیمی‌تر از {fa_digits(service.keep_days())} روز حذف شد."


@task("retention.cleanup", "پاک‌سازی داده‌های رشدکننده‌ی قدیمی", schedule=Daily(lambda: "04:30"))
def cleanup_retention() -> str:
    from . import retention

    result = retention.run()
    total = sum(result.values())
    return f"{fa_digits(total)} ردیف قدیمی پاک شد (اعلان {fa_digits(result['notifications'])}، ارسال {fa_digits(result['deliveries'])}، سوابق {fa_digits(result['audit'])}، پیش‌نویس درخواست {fa_digits(result['request_drafts'])})."
