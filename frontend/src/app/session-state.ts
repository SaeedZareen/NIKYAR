import { ApiError } from "@/lib/api/client"

// حالت نشست برای نگهبان مسیرها (بسته‌ی اصلاحی ۱۷): قطع ارتباط با سرور با پایان نشست یکی نیست.
// خطای شبکه یا سرور (۵xx) پیام «ارتباط با سرور قطع است» با تلاش دوباره می‌گیرد و کاربر
// واردشده بی‌پیام به صفحه‌ی ورود پرت نمی‌شود؛ فقط پاسخ روشن «نشستی نیست» به ورود می‌رود.
export type SessionState = "loading" | "offline" | "login" | "ready"

export function sessionState(session: { isPending: boolean; data: unknown; error: unknown }): SessionState {
  if (session.isPending) return "loading"
  if (session.data) return "ready"
  if (session.error instanceof ApiError && (session.error.status === 0 || session.error.status >= 500)) return "offline"
  if (session.error) return "offline"
  return "login"
}
