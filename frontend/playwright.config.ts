import { defineConfig, devices } from "@playwright/test"

// آزمون مرورگر در سه اندازه‌ی واقعی: لپ‌تاپ اداری (۱۳۶۶×۷۶۸ با بزرگ‌نمایی ۱۲۵٪)، مانیتور بزرگ و موبایل.
// سرور جنگوی جداگانه با پایگاه داده‌ی تازه (e2e/start-backend.mjs) و بیلد تولید فرانت‌اند
// (vite preview) متصل به آن؛ نه Vite dev، که تبدیل ماژول هنگام درخواست هر صفحه را چند ثانیه
// کندتر از محصول نصب‌شده می‌کرد و بودجه‌ی زمانی آزمون‌ها را می‌خورد (تشخیص R5، بسته‌ی اصلاحی ۱۲).
const apiPort = 8100
const webPort = 5174
const baseURL = `http://localhost:${webPort}`
const ADMIN_STATE = "e2e/.auth/admin.json"

const device = {
  laptop: { viewport: { width: 1093, height: 600 }, deviceScaleFactor: 1.25 },
  desktop: { viewport: { width: 1920, height: 1080 } },
  mobile: devices["Pixel 7"],
}

// E2E_PROJECT=laptop|desktop|mobile|restore فقط همان اندازه را با پایگاه داده‌ی تازه‌ی خودش
// اجرا می‌کند؛ ماتریس CI هر اندازه را جاب جدا می‌گیرد تا داده و تنظیمات اندازه‌ی قبلی انباشته نشود.
// بدون آن، هر سه اندازه پشت سر هم روی یک پایگاه داده اجرا می‌شوند (اجرای محلی کامل).
const only = process.env.E2E_PROJECT
const sizes = Object.entries(device).filter(([name]) => !only || only === name)

export default defineConfig({
  testDir: "e2e",
  fullyParallel: true,
  // هر آزمون یک سفر کامل کاربر است (ساخت فرم/فرایند/کاربر + چند صفحه + axe)؛ بودجه‌ی پیش‌فرض
  // پلی‌رایت (۳۰ ثانیه‌ی آزمون، ۵ ثانیه‌ی expect) برایش کم بود و میانه‌ی آزمون سبز ۱۷٫۸ ثانیه بود.
  timeout: 90_000,
  expect: { timeout: 10_000 },
  // روی ماشین محلی محدود، دو مرورگر هم‌زمان با سرور جنگو ازدحام CPU می‌سازد؛ در CI رانر قوی‌تر است.
  // با E2E_WORKERS می‌شود روی ماشین قوی‌تر محلی هم موازی کرد.
  workers: process.env.E2E_WORKERS ? Number(process.env.E2E_WORKERS) : process.env.CI ? 2 : 1,
  // یک بار تلاش دوباره فقط در CI، پس از اصلاح بودجه‌ی زمانی؛ آزمون ناپایدار در گزارش JSON دیده می‌شود.
  retries: process.env.CI ? 1 : 0,
  reporter: [["list"], ["json", { outputFile: "test-results/results.json" }]],
  // حرکت کاهش‌یافته: بررسی دسترس‌پذیری وسط پویانمایی‌ها (رنگ نیمه‌شفاف) خطای کاذب نمی‌دهد.
  // سقف هر کنش جدا از سقف آزمون است تا عنصر گمشده به‌جای خوردن کل بودجه، سریع و روشن شکست بخورد.
  use: { baseURL, locale: "fa-IR", timezoneId: "Asia/Tehran", reducedMotion: "reduce", trace: "retain-on-failure", screenshot: "only-on-failure", actionTimeout: 20_000 },
  projects: [
    { name: "setup", testMatch: /auth\.setup\.ts/ },
    ...sizes.map(([name, use]) => ({
      name,
      dependencies: ["setup"],
      testIgnore: [/auth\.setup\.ts/, /restore\.spec\.ts/],
      use: { ...use, storageState: ADMIN_STATE },
    })),
    // بازیابی پشتیبان همه‌ی داده‌ها را جایگزین می‌کند؛ در اجرای کامل پس از پایان بقیه‌ی آزمون‌ها و
    // به‌تنهایی اجرا می‌شود و در ماتریس CI جاب جدا با پایگاه داده‌ی تازه‌ی خودش دارد.
    ...(!only || only === "restore"
      ? [{ name: "restore", testMatch: /restore\.spec\.ts/, dependencies: only === "restore" ? ["setup"] : Object.keys(device), use: { ...device.desktop, storageState: ADMIN_STATE } }]
      : []),
  ],
  webServer: [
    { command: "node e2e/start-backend.mjs", url: `http://127.0.0.1:${apiPort}/api/health/`, reuseExistingServer: false, timeout: 120_000 },
    {
      // بیلد همیشه تازه ساخته می‌شود تا آزمون روی کد کهنه‌ی dist نرود.
      command: `npm run build && npx vite preview --port ${webPort} --strictPort`,
      url: baseURL,
      reuseExistingServer: false,
      timeout: 300_000,
      env: { NIKYAR_API: `http://127.0.0.1:${apiPort}` },
    },
  ],
})
