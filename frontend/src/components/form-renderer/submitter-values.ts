/**
 * مقدار نمایشی «مشخصات ثبت‌کننده»: اگر سرور هنگام ثبت نهایی مقدار را ذخیره کرده (مشاهده‌ی
 * ثبت یا کارتابل مدیر)، همان درخواست‌دهنده دیده می‌شود و هیچ موردی از کاربر جاری پر نمی‌شود؛
 * فقط هنگام پر کردن فرم که هنوز مقداری ذخیره نشده، مشخصات کاربر جاری پیش‌نمایش است.
 */
export function submitterDisplayValues(
  items: string[],
  stored: Record<string, string | undefined> | undefined,
  current: Record<string, string | undefined>,
): Record<string, string | undefined> {
  const source = stored && Object.values(stored).some(Boolean) ? stored : current
  return Object.fromEntries(items.map((k) => [k, source[k]]))
}
