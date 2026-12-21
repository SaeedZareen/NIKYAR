/** نمایش کد پیگیری عمومی هنگام تایپ: حروف بزرگ و گروه‌های چهارتایی با خط تیره (6.9). */
export function formatTrackingCode(value: string): string {
  const raw = value
    .toUpperCase()
    .replace(/[^0-9A-Z]/g, "")
    .slice(0, 20)
  return raw.replace(/(.{4})(?=.)/g, "$1-")
}
