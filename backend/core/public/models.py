from django.db import models


class PublicToken(models.Model):
    """
    نشانه‌ی عمومی 6.9: کد پیگیری درخواست یا نشانه‌ی اصالت سند چاپی.

    متن کد/نشانه هرگز در پایگاه نمی‌نشیند؛ فقط هش SHA-256 آن با ایندکس یکتا.
    سند با (subject_kind, subject_id) شناخته می‌شود تا هسته به مدل ماژول‌ها
    (نامه‌ی پرسنلی) وابسته نشود؛ نوع و شماره و تاریخ صدور هنگام صدور ثابت می‌شوند
    تا صفحه‌ی اصالت حتی پس از حذف سند هم همان را نشان دهد و «باطل‌شده» بگوید.
    """

    class Purpose(models.TextChoices):
        TRACKING = "tracking", "پیگیری درخواست"
        AUTHENTICITY = "authenticity", "اصالت سند"

    purpose = models.CharField("هدف", max_length=15, choices=Purpose.choices)
    subject_kind = models.CharField("نوع سند", max_length=30)
    subject_id = models.BigIntegerField("شناسه‌ی سند")
    token_hash = models.CharField("هش نشانه", max_length=64, unique=True)
    doc_type = models.CharField("عنوان نوع سند", max_length=150, blank=True)
    doc_number = models.CharField("شماره‌ی سند", max_length=80, blank=True)
    issued_on = models.DateField("تاریخ صدور سند", null=True, blank=True)
    module_code = models.CharField("ماژول سند", max_length=40, blank=True)
    # نسل نشانه: متن از کلید سامانه و نسل مشتق می‌شود تا صفحه‌ی متقاضی و چاپ دوباره همان را نشان دهند، بی نگه‌داری متن
    generation = models.PositiveIntegerField("نسل نشانه", default=1)
    created_at = models.DateTimeField("زمان صدور نشانه", auto_now_add=True)
    revoked_at = models.DateTimeField("زمان ابطال", null=True, blank=True)
    last_used_at = models.DateTimeField("آخرین استفاده", null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "نشانه‌ی عمومی"
        verbose_name_plural = "نشانه‌های عمومی"
        indexes = [models.Index(fields=["purpose", "subject_kind", "subject_id", "revoked_at"], name="public_token_subject_idx")]

    def __str__(self):
        return f"{self.get_purpose_display()} — {self.subject_kind}:{self.subject_id}"
