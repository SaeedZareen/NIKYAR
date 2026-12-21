from core.jobs.registry import task

from . import service


@task(service.DELIVER_TASK, "ارسال وب‌هوک", max_attempts=20)
def deliver_webhook(delivery_id: int) -> str:
    """
    یک تلاش ارسال وب‌هوک. تلاش دوباره با فاصله‌ی افزایشی را خود ارسال برنامه‌ریزی می‌کند؛
    سقف تلاش کار صف فقط برای مرگ پیاپی اجراکننده است تا رویداد گم نشود.
    """
    return service.deliver(delivery_id)


@task(service.CALL_TASK, "فراخوانی بیرونی فرایند", max_attempts=20)
def execute_external_call(call_id: int) -> str:
    """یک تلاش فراخوانی بیرونی اقدام فرایند؛ تلاش دوباره را خود اجرا برنامه‌ریزی می‌کند."""
    return service.execute_call(call_id)
