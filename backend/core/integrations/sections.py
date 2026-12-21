from rest_framework import serializers


class IntegrationSettings(serializers.Serializer):
    """
    تنظیمات اتصال بیرونی (6.10). برخلاف بخش‌های دیگر، خواندن و نوشتن این بخش با مجوز
    integrations.manage است نه settings.manage (core.settings.views) و فرم آن در صفحه‌ی
    «اتصال بیرونی» است، نه صفحه‌ی تنظیمات.
    """

    enabled = serializers.BooleanField(label="اتصال بیرونی روشن است", default=False)
    rate_per_minute = serializers.IntegerField(label="سقف نرخ هر کلید در دقیقه", default=60, min_value=1, max_value=10000)
    webhook_max_attempts = serializers.IntegerField(label="سقف تلاش ارسال وب‌هوک", default=5, min_value=1, max_value=10)
