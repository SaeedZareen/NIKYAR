"""
دسترسی فایل‌های پرونده‌ی پرسنلی؛ نقطه‌ی اتصال ماژول به هسته‌ی فایل (بسته‌ی اصلاحی ۱۶).

هسته ماژول را import نمی‌کند: این تابع با nikyar_file_owners روی AppConfig اعلام می‌شود و
هسته فقط وقتی صدایش می‌زند که ماژول در لایسنس باشد. قاعده همان قبلی است: عکس، مدرک
تحصیلی، سند و فایل اطلاعات تکمیلی پرونده برای کسی باز است که خود پرونده برایش خواندنی
است (access.readable)؛ ارجاع اطلاعات تکمیلی از جدول ارجاع واقعی خوانده می‌شود.
"""

from core.files import references

from . import access
from .models import Document, Education


def can_access(user, stored) -> bool:
    readable = access.readable(user)
    employee_ids = references.owner_ids(stored.pk, "employee_extra")
    if readable.filter(photo=stored).exists() or (employee_ids and readable.filter(pk__in=employee_ids).exists()):
        return True
    if Education.objects.filter(certificate=stored, employee__in=readable).exists():
        return True
    return Document.objects.filter(file=stored, employee__in=readable).exists()
