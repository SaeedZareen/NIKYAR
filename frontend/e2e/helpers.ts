import AxeBuilder from "@axe-core/playwright"
import { expect, type Page } from "@playwright/test"

/** خطاهای کنسول و صفحه را جمع می‌کند تا در پایان هر آزمون بررسی شود. */
export function collectErrors(page: Page) {
  const errors: string[] = []
  page.on("pageerror", (e) => errors.push(e.message))
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()))
  return errors
}

/** بررسی دسترس‌پذیری با axe؛ هیچ خطای متوسط، جدی یا بحرانی مجاز نیست. */
export async function expectAccessible(page: Page) {
  // حالت عادی صفحه سنجیده می‌شود: نشانگر از روی دکمه‌ی تازه‌زده‌شده کنار می‌رود (رنگ hover) و اعلان‌های گذرا
  // که در حال محو شدن‌اند (شفافیت نیمه) کنار گذاشته می‌شوند.
  await page.mouse.move(0, 0)
  // از بالای صفحه: پس از پیمایش، نوار بالای ثابت روی دکمه‌های سربرگ صفحه می‌افتد و axe آن‌ها را «کوچک» می‌شمارد.
  await page.evaluate(() => window.scrollTo(0, 0))
  const result = await new AxeBuilder({ page }).exclude("[data-sonner-toaster]").withTags(["wcag2a", "wcag2aa", "wcag22aa", "best-practice"]).analyze()
  // بسته‌ی اصلاحی ۱۷: نقض moderate هم رد است (دو main تودرتو و landmarkها با همین دیده شدند).
  const serious = result.violations.filter((v) => v.impact === "serious" || v.impact === "critical" || v.impact === "moderate")
  expect(
    serious.map(
      (v) =>
        `${v.id}: ${v.nodes
          .map((n) => n.target.join(" "))
          .slice(0, 3)
          .join(" | ")}`,
    ),
  ).toEqual([])
}

export const isMobile = (page: Page) => (page.viewportSize()?.width ?? 0) < 768

/**
 * تعیین گذرواژه‌ی تازه در نخستین ورود: گذرواژه‌ای که راهبر برای کاربر دیگری می‌گذارد همیشه موقت است
 * (بسته‌ی اصلاحی ۳) و کاربر پیش از هر کار باید گذرواژه‌ی خودش را بگذارد، مثل مشتری واقعی.
 * گذرواژه‌ی تازه برگردانده می‌شود تا آزمون در ورودهای بعدی همان را به کار ببرد.
 */
export async function setOwnPassword(page: Page, temporaryPassword: string) {
  const ownPassword = `${temporaryPassword}-2`
  await expect(page.getByRole("heading", { level: 1, name: "تعیین گذرواژه‌ی تازه" })).toBeVisible()
  await page.getByLabel("گذرواژه‌ی فعلی", { exact: true }).fill(temporaryPassword)
  await page.getByLabel("گذرواژه‌ی جدید", { exact: true }).fill(ownPassword)
  await page.getByLabel("تکرار گذرواژه‌ی جدید", { exact: true }).fill(ownPassword)
  await page.getByRole("button", { name: "ذخیره‌ی تغییرات" }).click()
  return ownPassword
}

/** ورود کاربر تازه‌ساخته با گذرواژه‌ی موقت راهبر و تعیین گذرواژه‌ی خودش؛ در پایان روی پیشخوان است. */
export async function loginWithTemporaryPassword(page: Page, username: string, temporaryPassword: string) {
  await page.goto("/login")
  await page.getByLabel("نام کاربری", { exact: true }).fill(username)
  await page.getByLabel("گذرواژه", { exact: true }).fill(temporaryPassword)
  await page.getByRole("button", { name: "ورود" }).click()
  const ownPassword = await setOwnPassword(page, temporaryPassword)
  await expect(page.getByRole("heading", { level: 1, name: "پیشخوان" })).toBeVisible()
  return ownPassword
}

/** پنجره‌ی «مرور و تأیید نهایی» پیش از ثبت فرم‌ساز: تأیید و ارسال. */
export async function confirmReview(page: Page) {
  await page
    .getByRole("dialog", { name: "مرور و تأیید نهایی" })
    .getByRole("button", { name: /^تأیید و (ثبت|ذخیره)$/ })
    .click()
}
