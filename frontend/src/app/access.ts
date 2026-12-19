// مجوز لازم برای دیدن هر بخش؛ جدا از ساختار منو (navigation) تا نگهبان مسیرها
// در تکه‌ی ورود سرد، آیکون‌ها و منوی کامل را نکشد (بسته‌ی اصلاحی ۱۷).

/**
 * مجوز مورد نیاز: کد مجوز، "superuser" (فقط مدیر سامانه؛ کیت رابط کاربری)، "workflow-manager"
 * (مجوز مدیریت درخواست‌ها یا مدیر یک فرایند؛ از نشست)، "forms-viewer" (کسی که ثبت‌های دست‌کم
 * یک فرم را می‌بیند: طراح یا نقش بیننده؛ از نشست) یا `flag:<نام>` (پرچم نشستی که ماژول
 * اعلام می‌کند، مثل `flag:hr_viewer`؛ پرچم ماژول خارج از لایسنس false است).
 */
export type Access = string | "superuser" | "forms-viewer" | "workflow-manager" | `flag:${string}` | undefined

export type Viewer = { is_superuser: boolean; forms_viewer: boolean; workflow_manager: boolean; flags: Record<string, boolean> } | null

export function isAllowed(access: Access, user: Viewer, can: (permission: string) => boolean): boolean {
  if (access === undefined) return true
  if (access === "superuser") return !!user?.is_superuser
  if (access === "forms-viewer") return !!user?.forms_viewer
  if (access === "workflow-manager") return !!user?.workflow_manager
  if (access.startsWith("flag:")) return !!user?.flags[access.slice(5)]
  return can(access)
}
