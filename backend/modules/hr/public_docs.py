"""سند عمومی ماژول پرسنلی برای اصالت QR (6.9): نامه‌ی صادرشده، بی متن و نام صاحب نامه."""

from . import access
from .models import Letter


def letter_document(subject_id: int, user=None) -> dict | None:
    letters = Letter.objects.all()
    if user is not None:
        letters = letters.filter(employee__in=access.readable(user))
    letter = letters.filter(pk=subject_id).first()
    if letter is None:
        return None
    return {
        "doc_type": letter.get_kind_display(),
        "number": letter.number,
        "issued_on": letter.issued_on,
        "module": "hr",
        "valid": True,
    }
