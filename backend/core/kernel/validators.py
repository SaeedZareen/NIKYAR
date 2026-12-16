"""اعتبارسنجی شناسه‌های ایرانی در سرور؛ هم‌ارز frontend/src/lib/validators.ts."""

import re

import jdatetime
from django.utils import timezone
from rest_framework import serializers

_FA = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")


def fa_digits(value) -> str:
    """ارقام لاتین را برای متن نمایشی فارسی می‌کند."""
    return str(value).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


def jalali_now() -> str:
    """زمان فعلی برای متن اعلان‌ها: «۱۴۰۵/۰۸/۱۶ ۱۰:۲۰»."""
    return jalali_datetime(timezone.now())


def jalali_datetime(value) -> str:
    """یک لحظه برای متن اعلان‌ها: «۱۴۰۵/۰۸/۱۶ ۱۰:۲۰»."""
    return fa_digits(jdatetime.datetime.fromgregorian(datetime=timezone.localtime(value)).strftime("%Y/%m/%d %H:%M"))


def only_digits(value: str) -> str:
    return re.sub(r"\D", "", str(value).translate(_FA))


def normalize_mobile(value: str) -> str:
    d = only_digits(value)
    if d.startswith("98") and len(d) == 12:
        return "0" + d[2:]
    if d.startswith("9") and len(d) == 10:
        return "0" + d
    return d


def validate_mobile(value: str) -> None:
    if not is_mobile(normalize_mobile(value)):
        raise serializers.ValidationError("شماره‌ی موبایل باید ۱۱ رقم باشد و با ۰۹ شروع شود.")


def validate_legal_national_id(value: str) -> str:
    """شناسه‌ی ملی اشخاص حقوقی: ۱۱ رقم با رقم کنترل. خروجی فقط رقم است."""
    d = only_digits(value)
    if len(d) != 11 or int(d[3:9]) == 0:
        raise serializers.ValidationError("شناسه‌ی ملی باید ۱۱ رقم باشد.")
    if not is_legal_national_id(d):
        raise serializers.ValidationError("شناسه‌ی ملی معتبر نیست؛ رقم‌ها را بررسی کنید.")
    return d


def validate_postal_code(value: str) -> str:
    d = only_digits(value)
    if not is_postal_code(d):
        raise serializers.ValidationError("کد پستی باید ۱۰ رقم باشد.")
    return d


def validate_phone(value: str) -> str:
    """تلفن ثابت با پیش‌شماره‌ی شهر (۱۱ رقم، با ۰ شروع می‌شود)."""
    d = only_digits(value)
    if not is_phone(d):
        raise serializers.ValidationError("تلفن را با پیش‌شماره‌ی شهر وارد کنید (۱۱ رقم، مثل ۰۲۱۸۸۰۰۰۰۰۰).")
    return d


# بررسی‌های خالص روی مقدار یکسان‌شده (فقط رقم لاتین؛ شبا با IR). هم‌ارز توابع isValid* در frontend/src/lib/validators.ts؛
# هر دو طرف با نمونه‌های مشترک shared/vectors/ir-identifiers.json آزموده می‌شوند.


def is_national_code(d: str) -> bool:
    """کد ملی ده‌رقمی با رقم کنترل (پیمانه‌ی ۱۱)."""
    if not re.fullmatch(r"\d{10}", d) or len(set(d)) == 1:
        return False
    rem = sum(int(d[i]) * (10 - i) for i in range(9)) % 11
    return int(d[9]) == (rem if rem < 2 else 11 - rem)


def is_legal_national_id(d: str) -> bool:
    """شناسه‌ی ملی اشخاص حقوقی: ۱۱ رقم با رقم کنترل."""
    if not re.fullmatch(r"\d{11}", d) or int(d[3:9]) == 0:
        return False
    dec = int(d[9]) + 2
    remainder = sum((int(d[i]) + dec) * c for i, c in enumerate([29, 27, 23, 19, 17] * 2)) % 11
    return remainder % 10 == int(d[10])


def is_mobile(d: str) -> bool:
    return bool(re.fullmatch(r"09\d{9}", d))


def is_phone(d: str) -> bool:
    return bool(re.fullmatch(r"0\d{10}", d))


def is_postal_code(d: str) -> bool:
    return bool(re.fullmatch(r"\d{10}", d))


def is_card_number(d: str) -> bool:
    """شماره‌ی کارت شانزده‌رقمی با الگوریتم لون."""
    if not re.fullmatch(r"\d{16}", d):
        return False
    total = 0
    for i, ch in enumerate(d):
        n = int(ch) * (2 if i % 2 == 0 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def is_iban(value: str) -> bool:
    """شبا: IR و ۲۴ رقم، با بررسی پیمانه‌ی ۹۷."""
    if not re.fullmatch(r"IR\d{24}", value):
        return False
    return int(value[4:] + "1827" + value[2:4]) % 97 == 1


def is_email(value: str) -> bool:
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value)) and len(value) <= 254


# ─── ایمنی الگوی regex طراح (بسته‌ی اصلاحی ۶-ب) ──────────────────────────
# الگوی دلخواه فیلد متنی را طراح می‌گذارد و ماشه‌اش دست هر پرکننده‌ای است؛ گروه تکرارشونده‌ای که
# درونش تکرار یا شاخه‌های هم‌پوشان دارد (مثل ^(a+)+$) روی ورودی خصمانه رشد نمایی می‌سازد و نخ سرور
# را می‌خواباند (ReDoS). این بررسی ساختاری هنگام ذخیره/انتشار تعریف چنین الگویی را رد می‌کند و در
# اجرا هم برای تعریف‌های قدیمیِ منتشرشده به کار می‌رود تا تطبیق اصلاً شروع نشود.

_QUANTIFIER = re.compile(r"(\+|\*|\?|\{(\d+)(?:,(\d*))?\})")
_ESCAPE_SETS = {
    "d": set("0123456789"),
    "w": set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"),
    "s": set(" \t\n\r\f\v"),
}


def _class_first(pattern: str, i: int) -> tuple[set[str] | None, int]:
    """مجموعه‌ی نویسه‌های آغازین یک کلاس [...] و جای پس از آن؛ None یعنی «هر نویسه‌ای» (نقیض/بازه‌ی بزرگ)."""
    j = i + 1
    negated = j < len(pattern) and pattern[j] == "^"
    if negated:
        j += 1
    chars: set[str] = set()
    unknown = negated
    first = True
    while j < len(pattern) and (pattern[j] != "]" or first):
        first = False
        if pattern[j] == "\\" and j + 1 < len(pattern):
            esc = pattern[j + 1]
            if esc in _ESCAPE_SETS:
                chars |= _ESCAPE_SETS[esc]
            elif esc in "DWS":
                unknown = True
            else:
                chars.add(esc)
            j += 2
            continue
        if j + 2 < len(pattern) and pattern[j + 1] == "-" and pattern[j + 2] != "]":
            lo, hi = ord(pattern[j]), ord(pattern[j + 2])
            if hi - lo > 512:
                unknown = True
            else:
                chars.update(chr(c) for c in range(lo, hi + 1))
            j += 3
            continue
        chars.add(pattern[j])
        j += 1
    return (None if unknown else chars), min(j + 1, len(pattern))


def _overlap(a: set[str] | None, b: set[str] | None) -> bool:
    return a is None or b is None or bool(a & b)


class _RegexFrame:
    """یک گروه در حال خواندن: تکرار درونی، شاخه‌های جایگزین و نویسه‌های آغازین هر شاخه."""

    def __init__(self):
        self.has_quantifier = False
        self.branches_first: list[set[str] | None] = []
        self.branch_first: set[str] | None = set()
        self.branch_atoms = 0
        self.branch_optional = 0
        self.nullable_branch = False
        self.adjacent_quantified = 0
        self.adjacent_first: set[str] | None = set()
        self.pending_first: set[str] | None = None
        self.has_pending = False

    def atom(self, first: set[str] | None) -> None:
        if self.branch_atoms == 0:
            self.branch_first = first
        self.branch_atoms += 1
        if self.has_pending:  # اتم قبلی تکرار نداشت؛ زنجیره‌ی تکرارهای چسبیده قطع شد
            self.adjacent_quantified = 0
        self.pending_first, self.has_pending = first, True

    def alternation(self) -> None:
        self.branches_first.append(self.branch_first if self.branch_atoms else set())
        self.nullable_branch = self.nullable_branch or self.branch_atoms == 0 or self.branch_optional == self.branch_atoms
        self.branch_first, self.branch_atoms, self.branch_optional = set(), 0, 0
        self.adjacent_quantified = 0
        self.has_pending = False

    def finish(self) -> None:
        self.alternation()

    @property
    def first(self) -> set[str] | None:
        if any(b is None for b in self.branches_first):
            return None
        out: set[str] = set()
        for branch in self.branches_first:
            out |= branch or set()
        return out

    @property
    def overlapping_alternation(self) -> bool:
        branches = [b for b in self.branches_first if b is None or b]
        return any(_overlap(branches[i], branches[j]) for i in range(len(branches)) for j in range(i + 1, len(branches)))


def dangerous_pattern(pattern: str) -> bool:
    """الگوی تکرار تودرتو/هم‌پوشان که تطبیقش می‌تواند نمایی شود؟ الگوی نادرست این‌جا داوری نمی‌شود."""
    if not isinstance(pattern, str) or not pattern:
        return False
    try:
        re.compile(pattern)
    except re.error:
        return False
    stack = [_RegexFrame()]
    i, pending_group = 0, None  # گروهی که تازه بسته شده و تکرارش هنوز خوانده نشده
    while i < len(pattern):
        ch = pattern[i]
        frame = stack[-1]
        if ch == "(":
            # پیشوندهای گروه: (?: (?= (?! (?<= (?<! (?P<نام> (?#توضیح) (?i) (?i:...)
            rest = pattern[i:]
            comment = re.match(r"\(\?#[^)]*\)", rest)
            flags = re.match(r"\(\?[aiLmsux-]+\)", rest)
            if comment or flags:
                i += (comment or flags).end()
                continue
            prefix = re.match(r"\(\?(?:[:=!<]|P<[^>]+>|[aiLmsux-]+:)", rest)
            stack.append(_RegexFrame())
            pending_group = None
            i += prefix.end() if prefix else 1
            continue
        if ch == ")" and len(stack) > 1:
            done = stack.pop()
            done.finish()
            pending_group = done
            stack[-1].atom(done.first)
            if done.has_quantifier:
                stack[-1].has_quantifier = True
            i += 1
            continue
        if ch == "|":
            frame.alternation()
            pending_group = None
            i += 1
            continue
        quantifier = _QUANTIFIER.match(pattern, i) if ch in "+*?{" else None
        if quantifier and (ch != "{" or quantifier.group(2) is not None):
            minimum = {"+": 1, "*": 0, "?": 0}.get(ch)
            maximum = {"+": None, "*": None, "?": 1}.get(ch)
            if ch == "{":
                minimum = int(quantifier.group(2))
                maximum = int(quantifier.group(3)) if quantifier.group(3) else (minimum if "," not in quantifier.group(1) else None)
            frame.has_quantifier = True
            if minimum == 0:
                frame.branch_optional += 1
            if (
                pending_group is not None
                and maximum != 1
                and (pending_group.has_quantifier or pending_group.nullable_branch or pending_group.overlapping_alternation)
            ):
                return True
            # تکرارهای چسبیده‌ی هم‌پوشان (.*.*.* یا a*a*a*) هم چندجمله‌ای/نمایی می‌شوند
            atom_first = pending_group.first if pending_group is not None else frame.pending_first
            if maximum is None and frame.adjacent_quantified and _overlap(atom_first, frame.adjacent_first):
                frame.adjacent_quantified += 1
                if frame.adjacent_quantified >= 3 or atom_first is None:
                    return True
            elif maximum is None:
                frame.adjacent_quantified = 1
            else:
                frame.adjacent_quantified = 0
            frame.adjacent_first = atom_first
            frame.has_pending = False
            pending_group = None
            i = quantifier.end()
            if i < len(pattern) and pattern[i] in "?+":  # تنبل/تصاحبی
                i += 1
            continue
        # اتم تازه
        if ch == "\\" and i + 1 < len(pattern):
            esc = pattern[i + 1]
            if esc in "bBAZz":
                i += 2
                continue
            first = _ESCAPE_SETS.get(esc)
            if esc in "DWS" or esc.isdigit():
                first = None
            elif first is None:
                first = {esc}
            frame.atom(first)
            pending_group = None
            i += 2
            continue
        if ch == "[":
            first, i = _class_first(pattern, i)
            frame.atom(first)
            pending_group = None
            continue
        if ch in "^$":
            i += 1
            continue
        first = None if ch == "." else {ch}
        frame.atom(first)
        pending_group = None
        i += 1
    return False
