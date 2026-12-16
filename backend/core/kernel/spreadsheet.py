"""
خواندن و ساختن فایل اکسل واردات‌ها (پرونده‌ی پرسنلی، حساب کاربری): یک پیاده‌سازی برای همه‌ی واردات‌ها.

read_rows سرستون‌ها و ردیف‌های متنی xlsx/csv را می‌دهد؛ suggest_mapping نگاشت پیشنهادی سرستون به
فیلد است؛ make_book/book_bytes فایل نمونه و خروجی را می‌سازند (متن کاربر هرگز فرمول اکسل نمی‌شود).
"""

from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime

import jdatetime
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font

from .api import BusinessError

MAX_ROWS = 2000


def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return jdatetime.date.fromgregorian(date=value).strftime("%Y/%m/%d")
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def read_rows(upload) -> tuple[list[str], list[list[str]]]:
    """سرستون‌ها و ردیف‌ها (رشته) از xlsx یا csv؛ ردیف‌های کاملاً خالی کنار گذاشته می‌شوند."""
    name = (upload.name or "").lower()
    try:
        if name.endswith(".csv"):
            text = upload.read().decode("utf-8-sig")
            table = [list(r) for r in csv.reader(io.StringIO(text))]
        elif name.endswith(".xlsx"):
            sheet = load_workbook(upload, read_only=True, data_only=True).worksheets[0]
            table = [[_cell(v) for v in row] for row in sheet.iter_rows(values_only=True)]
        else:
            raise BusinessError("فقط فایل اکسل (xlsx) یا CSV پذیرفته می‌شود.")
    except BusinessError:
        raise
    except Exception:  # فایل خراب یا قالب نادرست؛ پیام عمومی فارسی
        raise BusinessError("فایل خوانده نشد؛ آن را در اکسل باز و دوباره با قالب xlsx ذخیره کنید.") from None
    table = [[str(c).strip() for c in row] for row in table]
    table = [row for row in table if any(row)]
    if not table:
        raise BusinessError("فایل خالی است.")
    headers, rows = table[0], table[1:]
    if len(rows) > MAX_ROWS:
        raise BusinessError(f"در هر فایل حداکثر {MAX_ROWS:,} ردیف پذیرفته می‌شود.".replace(",", "٬"))
    return headers, [row + [""] * (len(headers) - len(row)) for row in rows]


def suggest_mapping(headers: list[str], columns: list[dict]) -> dict[str, str]:
    """نگاشت پیشنهادی: سرستون ← کلید فیلدی که عنوانش (بی فاصله و نیم‌فاصله) همان است."""
    norm = lambda s: re.sub(r"[\s‌‌]+", "", s or "")  # noqa: E731
    by_label = {norm(c["label"]): c["key"] for c in columns}
    return {h: by_label[norm(h)] for h in headers if norm(h) in by_label}


def make_book(headers: list[str], title: str) -> tuple[Workbook, object]:
    book = Workbook()
    sheet = book.active
    sheet.title = title
    sheet.sheet_view.rightToLeft = True
    sheet.append(headers)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for i in range(1, len(headers) + 1):
        sheet.column_dimensions[sheet.cell(row=1, column=i).column_letter].width = 18
    return book, sheet


def book_bytes(book: Workbook) -> bytes:
    # هر متن آغازشده با «=» را openpyxl فرمول می‌نویسد؛ داده‌ی کاربر (نام، واحد، فیلد دلخواه) هرگز فرمول اجرا نکند
    for sheet in book.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    out = io.BytesIO()
    book.save(out)
    return out.getvalue()
