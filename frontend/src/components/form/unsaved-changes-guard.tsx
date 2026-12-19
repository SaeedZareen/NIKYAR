import * as React from "react"
import { useBlocker } from "react-router"
import { ConfirmDialog } from "@/components/confirm-dialog"

/**
 * هشدار خروج با تغییرهای ذخیره‌نشده: رفتن به صفحه یا بخش دیگر (منو، زبانه، دکمه‌ی بازگشت)
 * پنجره‌ی تأیید باز می‌کند؛ بستن یا بازخوانی مرورگر هم هشدار مرورگر را نشان می‌دهد.
 */
export function UnsavedChangesGuard({ when }: { when: boolean | { current: boolean } }) {
  // ref هم پذیرفته است تا ثبت موفق تصمیم، پیمایش خودش را سد نکند (یادداشت تصمیم، بسته‌ی ۱۷).
  const isWhen = () => (typeof when === "boolean" ? when : when.current)
  const blocker = useBlocker(
    ({ currentLocation, nextLocation }) => isWhen() && (currentLocation.pathname !== nextLocation.pathname || currentLocation.search !== nextLocation.search)
  )

  React.useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (isWhen()) e.preventDefault()
    }
    window.addEventListener("beforeunload", warn)
    return () => window.removeEventListener("beforeunload", warn)
    // eslint-disable-next-line react-hooks/exhaustive-deps -- isWhen مقدار روز را از ref/props می‌خواند
  }, [when])

  return (
    <ConfirmDialog
      open={blocker.state === "blocked"}
      onOpenChange={(open) => !open && blocker.reset?.()}
      title="تغییرها ذخیره نشده‌اند"
      description="اگر خارج شوید، تغییرهایی که ذخیره نکرده‌اید از دست می‌رود."
      confirmLabel="خروج بدون ذخیره"
      destructive
      onConfirm={async () => blocker.proceed?.()}
    />
  )
}
