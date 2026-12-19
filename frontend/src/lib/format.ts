// قالب‌بندی نمایشی سبک: ارقام فارسی و جداکننده‌ی هزارگان (بی کتابخانه‌ی تاریخ،
// تا صفحه‌ی ورود آن را نکشد؛ تاریخ شمسی در lib/jalali است). مقدارها در کد و API لاتین می‌مانند.

const FA_DIGITS = "۰۱۲۳۴۵۶۷۸۹"
const AR_DIGITS = "٠١٢٣٤٥٦٧٨٩"

/** ارقام لاتین را فارسی می‌کند (برای متن نمایشی). */
export function toFaDigits(value: string | number): string {
  return String(value).replace(/\d/g, (d) => FA_DIGITS[Number(d)])
}

/** ارقام فارسی و عربی را لاتین می‌کند (پیش از اعتبارسنجی و ارسال). */
export function toEnDigits(value: string): string {
  return value
    .replace(/[۰-۹]/g, (d) => String(FA_DIGITS.indexOf(d)))
    .replace(/[٠-٩]/g, (d) => String(AR_DIGITS.indexOf(d)))
}

/** فقط رقم‌ها (پس از یکسان‌سازی)؛ برای فیلدهایی مثل کد ملی و موبایل. */
export function onlyDigits(value: string): string {
  return toEnDigits(value).replace(/\D/g, "")
}

const numberFormat = new Intl.NumberFormat("fa-IR")

/** عدد با ارقام فارسی و جداکننده‌ی «٬». */
export function formatNumber(value: number | null | undefined): string {
  return value == null || Number.isNaN(value) ? "—" : numberFormat.format(value)
}

/** مبلغ به تومان: «۱۲٬۴۵۰٬۰۰۰ تومان». */
export function formatMoney(value: number | null | undefined): string {
  return value == null ? "—" : `${formatNumber(value)} تومان`
}

/** حجم فایل: «۸۵۰ بایت»، «۱۲ کیلوبایت»، «۲٫۵ مگابایت». */
export function formatFileSize(bytes: number): string {
  const units = ["بایت", "کیلوبایت", "مگابایت", "گیگابایت"]
  let value = bytes
  let i = 0
  while (value >= 1024 && i < units.length - 1) {
    value /= 1024
    i++
  }
  const digits = i === 0 || value >= 10 ? 0 : 1
  return `${new Intl.NumberFormat("fa-IR", { maximumFractionDigits: digits }).format(value)} ${units[i]}`
}

const ONES = ["", "یک", "دو", "سه", "چهار", "پنج", "شش", "هفت", "هشت", "نه"]
const TEENS = ["ده", "یازده", "دوازده", "سیزده", "چهارده", "پانزده", "شانزده", "هفده", "هجده", "نوزده"]
const TENS = ["", "", "بیست", "سی", "چهل", "پنجاه", "شصت", "هفتاد", "هشتاد", "نود"]
const HUNDREDS = ["", "یکصد", "دویست", "سیصد", "چهارصد", "پانصد", "ششصد", "هفتصد", "هشتصد", "نهصد"]
const SCALES = ["", "هزار", "میلیون", "میلیارد", "هزار میلیارد"]

function threeDigits(n: number): string {
  const parts = [HUNDREDS[Math.floor(n / 100)]]
  const rest = n % 100
  if (rest >= 10 && rest < 20) parts.push(TEENS[rest - 10])
  else parts.push(TENS[Math.floor(rest / 10)], ONES[rest % 10])
  return parts.filter(Boolean).join(" و ")
}

/** عدد صحیح به حروف فارسی (مثل نوشتن مبلغ چک): ۲۵۰۰۰۰۰ ← «دو میلیون و پانصد هزار». */
export function numberToWords(value: number): string {
  if (!Number.isSafeInteger(value) || value < 0) return ""
  if (value === 0) return "صفر"
  const groups: string[] = []
  let n = value
  for (let i = 0; n > 0 && i < SCALES.length; i++, n = Math.floor(n / 1000)) {
    const g = n % 1000
    if (g) groups.unshift([threeDigits(g), SCALES[i]].filter(Boolean).join(" "))
  }
  return groups.join(" و ")
}

/** مدت به دقیقه: ۲۷۰ ← «۴ ساعت و ۳۰ دقیقه». */
export function formatDuration(minutes: number): string {
  const h = Math.floor(minutes / 60)
  const m = minutes % 60
  return [h && `${toFaDigits(h)} ساعت`, m && `${toFaDigits(m)} دقیقه`].filter(Boolean).join(" و ") || "۰ دقیقه"
}

/**
 * درستی تاریخ شمسی «۱۴۰۵/۰۸/۱۴» با حساب ساده (ماه‌های ۳۱/۳۰ روزه و کبیسه‌ی چرخه‌ی ۳۳ساله،
 * هم‌خوان با jdatetime سرور در بازه‌ی ۱۲۰۰ تا ۱۶۰۰)؛ برای اعتبارسنجی فرم بی کتابخانه‌ی تاریخ.
 */
export function isValidJalaliDate(value: string): boolean {
  const m = /^(\d{4})\/(\d{2})\/(\d{2})$/.exec(toEnDigits(value.trim()))
  if (!m) return false
  const [year, month, day] = [Number(m[1]), Number(m[2]), Number(m[3])]
  if (month < 1 || month > 12 || day < 1) return false
  const leap = [1, 5, 9, 13, 17, 22, 26, 30].includes(year % 33)
  return day <= (month <= 6 ? 31 : month <= 11 ? 30 : leap ? 30 : 29)
}
