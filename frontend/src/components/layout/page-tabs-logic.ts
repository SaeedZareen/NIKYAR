// منطق زبانه‌های صفحه‌های باز (جدا از نمایش، برای تست): سقف تعداد و بستن بقیه (بسته‌ی اصلاحی ۱۷).

export type PageTab = { key: string; path: string; title: string }

/** سقف زبانه‌ها؛ روی لپ‌تاپ ۱۳۶۶ بیشتر از این نوار را ناخوانا می‌کند. */
export const MAX_TABS = 8

/** زبانه را با عنوان صفحه می‌سازد یا به‌روز می‌کند؛ بدون تغییر، همان آرایه برمی‌گردد. */
export function upsertTab(tabs: PageTab[], key: string, path: string, title: string): PageTab[] {
  const i = tabs.findIndex((t) => t.key === key)
  if (i < 0) {
    const next = [...tabs, { key, path, title }]
    return next.length > MAX_TABS ? next.slice(next.length - MAX_TABS) : next
  }
  const t = tabs[i]
  if (t.path === path && t.title === title) return tabs
  return tabs.map((x, j) => (j === i ? { ...x, path, title } : x))
}

/** بستن همه‌ی زبانه‌ها جز جاری. */
export function closeOtherTabs(tabs: PageTab[], activeKey: string): PageTab[] {
  return tabs.filter((t) => t.key === activeKey)
}
