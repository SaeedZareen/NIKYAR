"""
قفل تعمیرات: هنگام بازیابی پشتیبان، درخواست‌های نوشتن و اجراکننده‌ی کارها نگه داشته می‌شوند تا
نوشتن هم‌زمان روی پایگاه در حال تعویض ننشیند یا گم نشود و کاری روی پایگاه قدیم دوباره اجرا نشود.

قفل یک فایل در DATA_DIR است (فرایند وب و اجراکننده‌ی جدا هر دو می‌بینندش) و شناسه‌ی فرایند و زمان
شروع را نگه می‌دارد؛ قفل فرایند مرده (قطع برق وسط بازیابی) کهنه حساب می‌شود و راه را نمی‌بندد.
"""

import json
import os
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from django.conf import settings
from django.http import JsonResponse

from .api import BusinessError

MESSAGE = "سامانه در حال بازیابی پشتیبان است؛ چند لحظه دیگر دوباره تلاش کنید."


def _lock_path() -> Path:
    return Path(settings.DATA_DIR) / "maintenance.lock"


def _pid_alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def active() -> bool:
    """آیا تعمیراتی در جریان است؟ قفل کهنه‌ی فرایند مرده فعال نیست."""
    try:
        data = json.loads(_lock_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return _pid_alive(data.get("pid"))


@contextmanager
def maintenance(reason: str = "restore"):
    """قفل را می‌گیرد و در پایان (موفق یا ناموفق) برمی‌دارد؛ تعمیرات هم‌زمان دوم رد می‌شود."""
    path = _lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"reason": reason, "pid": os.getpid(), "started_at": datetime.now(UTC).isoformat()})
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        if active():
            raise BusinessError("عملیات تعمیراتی دیگری (بازیابی پشتیبان) در جریان است؛ تا پایان آن صبر کنید.") from None
        path.unlink(missing_ok=True)  # قفل کهنه‌ی فرایند مرده
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    try:
        os.write(fd, payload.encode())
        os.close(fd)
        yield
    finally:
        path.unlink(missing_ok=True)


class MaintenanceMiddleware:
    """در زمان تعمیرات، نوشتن (هر متد غیر از خواندن) با پاسخ روشن ۵۰۳ نگه داشته می‌شود؛ خواندن باز است."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.method not in ("GET", "HEAD", "OPTIONS") and request.path.startswith("/api/") and active():
            return JsonResponse({"detail": MESSAGE, "code": "maintenance"}, status=503)
        return self.get_response(request)
