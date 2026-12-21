"""
اتصال بیرونی (6.10): کلید API، مقصد وب‌هوک، سابقه‌ی ارسال و فراخوانی بیرونی فرایند (گام دوم).

متن کلید API هرگز در پایگاه نمی‌نشیند؛ فقط هش SHA-256 آن (مثل کد پیگیری 6.9) و متن
کامل فقط یک بار هنگام ساخت/چرخش نشان داده می‌شود. راز امضای وب‌هوک باید برای امضای
هر ارسال خوانا باشد، پس مثل کلید درگاه پیامک رمز شده نگه داشته می‌شود
(core.kernel.secrets) و فقط یک بار هنگام ساخت/چرخش نشان داده می‌شود.

رویداد وب‌هوک (WebhookEvent) و کار ارسالش در همان تراکنش تغییر داده ساخته می‌شوند
(outbox): نه رویداد گم می‌شود نه رویدادِ تغییری که برگشته فرستاده می‌شود.
"""

import uuid

from django.conf import settings
from django.db import models

SCOPES = ("read", "start", "submit_form")
EVENTS = ("request.created", "request.stage_changed", "request.finished", "form.submitted")


class ApiKey(models.Model):
    """کلید API یک نرم‌افزار بیرونی؛ به یک کاربر سامانه‌ای وصل است و درخواست به نام او ثبت می‌شود."""

    name = models.CharField("نام", max_length=150)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="کاربر سامانه‌ای", on_delete=models.PROTECT, related_name="+")
    key_hash = models.CharField("هش کلید", max_length=64, unique=True)
    # چند نویسه‌ی اول برای شناختن کلید در فهرست، بی آن‌که متن کامل جایی بماند
    prefix = models.CharField("پیشوند نمایشی", max_length=16)
    scopes = models.JSONField("دامنه‌ی دسترسی", default=list)
    all_processes = models.BooleanField("همه‌ی فرایندهای منتشرشده", default=False)
    processes = models.ManyToManyField("workflow.Process", verbose_name="فرایندهای مجاز", blank=True, related_name="+")
    expires_at = models.DateTimeField("انقضا", null=True, blank=True)
    revoked_at = models.DateTimeField("زمان ابطال", null=True, blank=True)
    last_used_at = models.DateTimeField("آخرین استفاده", null=True, blank=True)
    use_count = models.PositiveIntegerField("شمار استفاده", default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="سازنده", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField("زمان ساخت", auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "کلید API"
        verbose_name_plural = "کلیدهای API"

    def __str__(self):
        return f"{self.name} ({self.prefix}…)"


class ExternalRecord(models.Model):
    """درخواست/ثبت فرمی که با یک کلید ساخته شده؛ مبنای خواندن همان رکورد با همان کلید."""

    class Kind(models.TextChoices):
        REQUEST = "request", "درخواست فرایند"
        SUBMISSION = "submission", "ثبت فرم"

    key = models.ForeignKey(ApiKey, verbose_name="کلید", on_delete=models.CASCADE, related_name="records")
    kind = models.CharField("نوع", max_length=12, choices=Kind.choices)
    subject_id = models.BigIntegerField("شناسه‌ی رکورد")
    created_at = models.DateTimeField("زمان ساخت", auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "رکورد ساخته‌شده با کلید"
        verbose_name_plural = "رکوردهای ساخته‌شده با کلید"
        constraints = [models.UniqueConstraint(fields=["key", "kind", "subject_id"], name="external_record_unique")]
        indexes = [models.Index(fields=["kind", "subject_id"], name="external_record_subject_idx")]

    def __str__(self):
        return f"{self.get_kind_display()} {self.subject_id}"


class WebhookDestination(models.Model):
    """مقصد وب‌هوک سازمان: نشانی، رویدادهای انتخابی و راز امضا (رمز شده)."""

    name = models.CharField("نام", max_length=150)
    url = models.URLField("نشانی", max_length=500)
    events = models.JSONField("رویدادها", default=list)
    # داده‌ی فرم پیش‌فرض در پیام نیست؛ سازمان برای هر مقصد جدا روشنش می‌کند
    include_data = models.BooleanField("همراه داده‌ی فرم", default=False)
    is_active = models.BooleanField("فعال", default=True)
    # مقصد داخل شبکه‌ی سازمان است و مدیر با هشدار تأییدش کرده است
    is_internal = models.BooleanField("مقصد داخلی", default=False)
    secret_encrypted = models.TextField("راز امضا (رمز شده)", blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, verbose_name="سازنده", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField("زمان ساخت", auto_now_add=True)
    updated_at = models.DateTimeField("آخرین تغییر", auto_now=True)

    class Meta:
        ordering = ["name", "id"]
        verbose_name = "مقصد وب‌هوک"
        verbose_name_plural = "مقصدهای وب‌هوک"

    def __str__(self):
        return self.name


class WebhookEvent(models.Model):
    """
    یک رویداد درشت برای بیرون (outbox). شناسه‌ی یکتا برای حذف تکرار نزد گیرنده است؛
    ارسال دست‌کم یک بار است و ترتیب رسیدن تضمین نمی‌شود.
    """

    event_id = models.UUIDField("شناسه‌ی رویداد", default=uuid.uuid4, unique=True)
    type = models.CharField("نوع رویداد", max_length=40, db_index=True)
    subject_kind = models.CharField("نوع رکورد", max_length=12)
    subject_id = models.BigIntegerField("شناسه‌ی رکورد")
    # بدنه‌ی پایه‌ی پیام (بی داده‌ی فرم) و داده‌ی فرم جدا؛ داده فقط برای مقصد «همراه داده» می‌رود
    payload = models.JSONField("بدنه‌ی پایه", default=dict)
    data = models.JSONField("داده‌ی فرم", default=dict, blank=True)
    created_at = models.DateTimeField("زمان رویداد", auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "رویداد وب‌هوک"
        verbose_name_plural = "رویدادهای وب‌هوک"

    def __str__(self):
        return f"{self.type} {self.event_id}"


class WebhookDelivery(models.Model):
    """ارسال یک رویداد به یک مقصد: وضعیت، تلاش‌ها و سابقه برای صفحه‌ی مدیریت اتصال."""

    class Status(models.TextChoices):
        QUEUED = "queued", "در صف ارسال"
        DELIVERED = "delivered", "رسیده"
        FAILED = "failed", "ناموفق"

    event = models.ForeignKey(WebhookEvent, verbose_name="رویداد", on_delete=models.CASCADE, related_name="deliveries")
    destination = models.ForeignKey(WebhookDestination, verbose_name="مقصد", on_delete=models.CASCADE, related_name="deliveries")
    status = models.CharField("وضعیت", max_length=10, choices=Status.choices, default=Status.QUEUED, db_index=True)
    attempts = models.PositiveSmallIntegerField("تلاش‌ها", default=0)
    last_status_code = models.PositiveSmallIntegerField("کد پاسخ آخر", null=True, blank=True)
    last_error = models.CharField("خطای آخر", max_length=500, blank=True)
    next_attempt_at = models.DateTimeField("تلاش بعدی", null=True, blank=True)
    delivered_at = models.DateTimeField("زمان رسیدن", null=True, blank=True)
    created_at = models.DateTimeField("زمان ساخت", auto_now_add=True)
    updated_at = models.DateTimeField("آخرین تغییر", auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "ارسال وب‌هوک"
        verbose_name_plural = "ارسال‌های وب‌هوک"
        constraints = [models.UniqueConstraint(fields=["event", "destination"], name="webhook_delivery_unique")]
        indexes = [models.Index(fields=["status", "next_attempt_at"], name="webhook_delivery_queue_idx")]

    def __str__(self):
        return f"{self.event.type} ← {self.destination.name} ({self.get_status_display()})"


class ExternalCall(models.Model):
    """
    فراخوانی بیرونی یک اقدام خودکار فرایند (6.10 گام دوم): در همان تراکنش جلو رفتن
    درخواست ساخته می‌شود (outbox) و ارسالش از صف کار بیرون از تراکنش انجام می‌شود؛
    درخواست منتظر پاسخ نمی‌ماند. شناسه‌ی یکتا برای حذف تکرار نزد گیرنده است و ارسال
    دست‌کم یک بار است. نام مقصد snapshot است تا با حذف مقصد، سابقه خوانا بماند.
    """

    class Status(models.TextChoices):
        QUEUED = "queued", "در صف ارسال"
        DELIVERED = "delivered", "رسیده"
        FAILED = "failed", "ناموفق"

    call_id = models.UUIDField("شناسه‌ی فراخوانی", default=uuid.uuid4, unique=True)
    request = models.ForeignKey("workflow.Request", verbose_name="درخواست", on_delete=models.CASCADE, related_name="external_calls")
    destination = models.ForeignKey(WebhookDestination, verbose_name="مقصد", null=True, blank=True, on_delete=models.SET_NULL, related_name="external_calls")
    destination_name = models.CharField("نام مقصد", max_length=150)
    element = models.CharField("مرحله‌ی فرایند", max_length=100, blank=True)
    title = models.CharField("عنوان اقدام", max_length=200, blank=True)
    # نگاشت و مقصد پاسخ همان‌طور که هنگام رسیدن درخواست به اقدام بوده (نسخه‌ی منتشرشده ثابت است)
    config = models.JSONField("تنظیم اقدام", default=dict)
    # مقدارهای نگاشت‌شده‌ی همان لحظه؛ تلاش دوباره همان بدنه را می‌فرستد، نه داده‌ی بعدی درخواست را
    payload = models.JSONField("داده‌ی نگاشت‌شده", default=dict, blank=True)
    status = models.CharField("وضعیت", max_length=10, choices=Status.choices, default=Status.QUEUED, db_index=True)
    attempts = models.PositiveSmallIntegerField("تلاش‌ها", default=0)
    last_status_code = models.PositiveSmallIntegerField("کد پاسخ آخر", null=True, blank=True)
    last_error = models.CharField("خطای آخر", max_length=500, blank=True)
    # مقدار خوانده‌شده از پاسخ که فیلد فرم را پر کرده (اگر سازمان خواسته باشد)
    response_value = models.JSONField("مقدار پاسخ", null=True, blank=True)
    next_attempt_at = models.DateTimeField("تلاش بعدی", null=True, blank=True)
    delivered_at = models.DateTimeField("زمان رسیدن", null=True, blank=True)
    created_at = models.DateTimeField("زمان ساخت", auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField("آخرین تغییر", auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        verbose_name = "فراخوانی بیرونی"
        verbose_name_plural = "فراخوانی‌های بیرونی"
        indexes = [models.Index(fields=["status", "next_attempt_at"], name="external_call_queue_idx")]

    def __str__(self):
        return f"{self.title or 'فراخوانی بیرونی'} ← {self.destination_name} ({self.get_status_display()})"
