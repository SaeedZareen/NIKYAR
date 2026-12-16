import { defineConfig } from "@playwright/test"

// تست دود بیلد تولید: serve.py + frontend/dist + CSP واقعی، همان نمونه‌ی نصب‌شده‌ی مشتری.
// جدا از e2e معمول است که روی Vite dev (بدون CSP) اجرا می‌شود و همین نقطه‌ی کور
// باعث شد ثبت و تأیید در تولید بی‌صدا بمیرد و دیده نشود (بسته‌ی اصلاحی ۱).
const port = 8200
const baseURL = `http://127.0.0.1:${port}`

export default defineConfig({
  testDir: "e2e-production",
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  timeout: 120_000,
  use: { baseURL, locale: "fa-IR", timezoneId: "Asia/Tehran", reducedMotion: "reduce", trace: "retain-on-failure" },
  projects: [{ name: "production", use: { viewport: { width: 1366, height: 768 } } }],
  webServer: {
    command: "node e2e-production/start-production.mjs",
    url: `${baseURL}/api/health/`,
    reuseExistingServer: false,
    timeout: 120_000,
  },
})
