// نشست کاربر: کاربر فعلی، مجوزها، ورود و خروج. نگهبان مسیرها کاربر واردنشده را به صفحه‌ی ورود می‌برد.
import * as React from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Navigate, Outlet, useLocation } from "react-router"
import { api, errorMessage, unwrap, type Schemas } from "@/lib/api/client"
import { Skeleton } from "@/components/ui/skeleton"
import { sessionState } from "./session-state"

// تنبل: پوسته و فرم گذرواژه در تکه‌ی ورود سرد صفحه‌ی ورود نیستند (بسته‌ی اصلاحی ۱۷).
const IdleGuard = React.lazy(() => import("@/components/layout/idle-guard").then((m) => ({ default: m.IdleGuard })))
const PasswordRequiredPage = React.lazy(() => import("@/pages/password-required-page"))

export type Me = Schemas["Me"]
/** گذرواژه درست بود و رمز دوم پیامکی لازم است (پاسخ ۲۰۲ ورود). */
export type Challenge = Schemas["Challenge"]
export const SESSION_KEY = ["session"] as const

/** کاربر واردشده؛ null یعنی نشستی وجود ندارد (سرور ۲۰۴ برمی‌گرداند). */
async function fetchMe(): Promise<Me | null> {
  return (await unwrap(api.GET("/api/auth/session/"))) ?? null
}

export function useSession() {
  return useQuery({ queryKey: SESSION_KEY, queryFn: fetchMe, staleTime: 5 * 60_000, retry: false })
}

/** کاربر واردشده (فقط داخل مسیرهای محافظت‌شده) و بررسی مجوز. */
export function useAuth() {
  const { data } = useSession()
  const user = data ?? null
  return {
    user,
    can: (permission: string) => !!user && (user.is_superuser || user.permissions.includes(permission)),
  }
}

export function useLogin() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: Schemas["LoginRequest"]) => unwrap(api.POST("/api/auth/session/", { body })) as Promise<Me | Challenge>,
    onSuccess: (result) => {
      if ("username" in result) qc.setQueryData(SESSION_KEY, result)
    },
  })
}

/** رمز دوم: کد پیامکی و ورود. */
export function useLoginCode() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: (body: Schemas["CodeVerifyRequest"]) => unwrap(api.POST("/api/auth/session/code/", { body })),
    onSuccess: (me) => qc.setQueryData(SESSION_KEY, me),
  })
}

export function useLogout() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: () => unwrap(api.DELETE("/api/auth/session/")),
    onSettled: () => {
      qc.clear()
      qc.setQueryData(SESSION_KEY, null)
    },
  })
}

/** نگهبان مسیرهای داخلی: تا روشن شدن نشست اسکلت صفحه، بی نشست هدایت به ورود، و قطع ارتباط پیام جدا دارد. */
export function RequireAuth() {
  const session = useSession()
  const location = useLocation()
  const state = sessionState(session)
  if (state === "loading") {
    return (
      <div role="status" aria-label="در حال بارگذاری" className="flex h-svh flex-col">
        <Skeleton className="h-11 w-full rounded-none" />
        <div className="flex flex-1 gap-4 p-4">
          <Skeleton className="hidden h-full w-60 md:block" />
          <Skeleton className="h-64 flex-1" />
        </div>
      </div>
    )
  }
  // قطع API با پایان نشست یکی نیست: کاربر واردشده بی‌پیام به ورود پرت نمی‌شود (بسته‌ی اصلاحی ۱۷).
  if (state === "offline") {
    return (
      <main className="flex min-h-svh items-center justify-center bg-background p-4">
        <div className="flex w-full max-w-md flex-col items-start gap-3 rounded-lg border bg-card p-5">
          <h1 className="text-base font-bold">ارتباط با سرور قطع است</h1>
          <p className="text-xs text-muted-foreground">
            {errorMessage(session.error)} نشست شما تمام نشده است؛ پس از برگشت ارتباط، با «تلاش دوباره» همان‌جا ادامه می‌دهید.
          </p>
          <button
            type="button"
            onClick={() => void session.refetch()}
            disabled={session.isFetching}
            className="inline-flex h-10 items-center rounded-md bg-primary px-4 text-xs font-medium text-primary-foreground outline-none hover:bg-primary/80 focus-visible:ring-2 focus-visible:ring-ring/40 disabled:opacity-50 md:h-7"
          >
            تلاش دوباره
          </button>
        </div>
      </main>
    )
  }
  if (state === "login" || !session.data) {
    const next = location.pathname + location.search
    return <Navigate to={next === "/" ? "/login" : `/login?next=${encodeURIComponent(next)}`} replace />
  }
  if (session.data.must_change_password)
    return (
      <React.Suspense fallback={null}>
        <PasswordRequiredPage />
      </React.Suspense>
    )
  return (
    <>
      <React.Suspense fallback={null}>
        <IdleGuard minutes={session.data.idle_minutes} />
      </React.Suspense>
      <Outlet />
    </>
  )
}
