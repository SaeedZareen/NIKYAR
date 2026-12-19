import { lazy, StrictMode, Suspense } from "react"
import { createRoot } from "react-dom/client"
import { RouterProvider } from "react-router/dom"
import { QueryClientProvider } from "@tanstack/react-query"
import { ThemeProvider } from "@/components/theme-provider"
import { DirectionProvider } from "@/components/ui/direction"
import { queryClient } from "@/app/query-client"
import { router } from "@/app/router"
import { trackActivity } from "@/lib/activity"
import { registerPwa } from "@/lib/pwa"
import "./index.css"

// اعلان‌ها پس از ورود لازم‌اند؛ در تکه‌ی ورود سرد نیستند (بسته‌ی اصلاحی ۱۷).
const Toaster = lazy(() => import("@/components/ui/sonner").then((m) => ({ default: m.Toaster })))

trackActivity()
registerPwa()

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <DirectionProvider dir="rtl">
      <ThemeProvider>
        <QueryClientProvider client={queryClient}>
          <RouterProvider router={router} />
          <Suspense fallback={null}>
            <Toaster position="bottom-left" richColors closeButton dir="rtl" />
          </Suspense>
        </QueryClientProvider>
      </ThemeProvider>
    </DirectionProvider>
  </StrictMode>
)
