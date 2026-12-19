import { expect, test } from "@playwright/test"
import { collectErrors, expectAccessible, isMobile } from "./helpers"

test.describe("پوسته‌ی برنامه", () => {
  test("اولین Tab به «پرش به محتوا» می‌رسد و صفحه بدون خطا بالا می‌آید", async ({ page }) => {
    const errors = collectErrors(page)
    await page.goto("/")
    await expect(page.getByRole("heading", { level: 1, name: "پیشخوان" })).toBeVisible()
    await expect(page).toHaveTitle("پیشخوان · نیک‌یار")
    await page.keyboard.press("Tab")
    await expect(page.getByRole("link", { name: "پرش به محتوای اصلی" })).toBeFocused()
    expect(errors).toEqual([])
  })

  test("منوی کناری، زبانه‌های صفحه‌های باز و بستن زبانه", async ({ page }) => {
    test.skip(isMobile(page), "زبانه‌ها روی موبایل نمایش داده نمی‌شوند")
    await page.goto("/ui-kit/data-table")
    await expect(page.getByRole("heading", { level: 1, name: "جدول داده" })).toBeVisible()
    const sidebar = page.locator("[data-slot=sidebar]")
    await sidebar.getByRole("link", { name: "فرم‌ها", exact: true }).click()
    await expect(page.getByRole("heading", { level: 1, name: "فرم‌ها" })).toBeVisible()
    const tabs = page.getByRole("navigation", { name: "صفحه‌های باز" })
    await expect(tabs.getByRole("button", { name: "جدول داده", exact: true })).toBeVisible()
    await expect(tabs.getByRole("button", { name: "فرم‌ها", exact: true })).toHaveAttribute("aria-current", "page")

    await tabs.getByRole("button", { name: "جدول داده", exact: true }).click()
    await expect(page).toHaveURL(/data-table$/)
    await tabs.getByRole("button", { name: "بستن زبانه‌ی فرم‌ها" }).click()
    await expect(tabs.getByRole("button", { name: "فرم‌ها", exact: true })).toHaveCount(0)
  })

  test("جست‌وجوی سراسری با Ctrl+K به بخش موردنظر می‌برد", async ({ page }) => {
    await page.goto("/ui-kit/data-table")
    await expect(page.getByRole("heading", { level: 1, name: "جدول داده" })).toBeVisible()
    await page.keyboard.press("Control+k")
    const dialog = page.getByRole("dialog")
    await dialog.getByRole("combobox").fill("اجزای پایه")
    await page.keyboard.press("Enter")
    await expect(page.getByRole("heading", { level: 1, name: "اجزای پایه" })).toBeVisible()
  })

  test("منوی موبایل باز و با انتخاب بخش بسته می‌شود", async ({ page }) => {
    test.skip(!isMobile(page), "فقط موبایل")
    await page.goto("/ui-kit/data-table")
    await page.getByRole("button", { name: "باز و بسته کردن منو" }).click()
    const menu = page.getByRole("dialog", { name: "منو" })
    await menu.getByRole("link", { name: "فرم‌ها", exact: true }).click()
    await expect(menu).toBeHidden()
    await expect(page.getByRole("heading", { level: 1, name: "فرم‌ها" })).toBeVisible()
  })

  test("پوسته‌ی تیره انتخاب و پس از بارگذاری دوباره حفظ می‌شود", async ({ page }) => {
    await page.goto("/ui-kit/components")
    await page.getByRole("button", { name: "انتخاب پوسته" }).click()
    await page.getByRole("menuitemradio", { name: "تیره" }).click()
    await expect(page.locator("html")).toHaveClass(/dark/)
    await page.reload()
    await expect(page.locator("html")).toHaveClass(/dark/)
    await expect(page.getByRole("heading", { level: 1, name: "اجزای پایه" })).toBeVisible()
    await expectAccessible(page)
  })

  test("صفحه‌ی ناموجود پیام روشن دارد", async ({ page }) => {
    await page.goto("/no-such-page")
    await expect(page.getByRole("heading", { level: 1, name: "صفحه پیدا نشد" })).toBeVisible()
  })

  test("هیچ صفحه‌ای اسکرول افقی ندارد", async ({ page }) => {
    for (const path of ["/", "/admin/users", "/admin/roles", "/admin/org", "/admin/lookups", "/admin/audit", "/ui-kit/data-table", "/ui-kit/forms", "/ui-kit/components"]) {
      await page.goto(path)
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible()
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
      expect(overflow, path).toBeLessThanOrEqual(0)
    }
  })
})

test.describe("دسترس‌پذیری", () => {
  for (const path of [
    "/",
    "/admin/users",
    "/admin/roles",
    "/admin/org",
    "/admin/lookups?list=gender",
    "/admin/audit",
    "/ui-kit/data-table",
    "/ui-kit/data-table/1",
    "/ui-kit/forms",
    "/ui-kit/components",
  ]) {
    test(`axe ${path}`, async ({ page }) => {
      await page.goto(path)
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible()
      await expectAccessible(page)
    })
  }
})

test.describe("بسته‌ی اصلاحی ۱۷ — رابط", () => {
  test("یک main یگانه و پیشخوان تکرار منو نیست", async ({ page }) => {
    await page.goto("/")
    await expect(page.getByRole("heading", { level: 1, name: "پیشخوان" })).toBeVisible()
    await expect(page.locator("main")).toHaveCount(1)
    const quick = page.getByRole("region", { name: "دسترسی سریع" })
    const tiles = quick.getByRole("link")
    expect(await tiles.count()).toBeLessThanOrEqual(9)
    await expect(quick.getByRole("link", { name: "کارتابل" })).toBeVisible()
    await expect(quick.getByRole("link", { name: "جدول داده" })).toHaveCount(0)
    await expectAccessible(page)
  })

  test("زبانه‌ها بستن بقیه دارند", async ({ page }) => {
    test.skip(isMobile(page), "زبانه‌ها روی موبایل نمایش داده نمی‌شوند")
    await page.goto("/")
    await page.getByRole("link", { name: "فرم‌ها", exact: true }).first().click()
    await expect(page.getByRole("heading", { level: 1, name: "فرم‌ها" })).toBeVisible()
    await page.getByRole("link", { name: "اعلان‌ها", exact: true }).first().click()
    await expect(page.getByRole("heading", { level: 1, name: "اعلان‌ها" })).toBeVisible()
    const tabs = page.getByRole("navigation", { name: "صفحه‌های باز" })
    await tabs.getByRole("button", { name: "بستن بقیه‌ی زبانه‌ها" }).click()
    await expect(tabs.getByRole("button", { name: "اعلان‌ها", exact: true })).toBeVisible()
    await expect(tabs.getByRole("button", { name: "فرم‌ها", exact: true })).toHaveCount(0)
  })

  test("دکمه‌ی پیش‌فرض روی موبایل دست‌کم ۴۰px ارتفاع دارد", async ({ page }) => {
    test.skip(!isMobile(page), "فقط موبایل")
    await page.goto("/ui-kit/components")
    const button = page.getByRole("button", { name: "انصراف", exact: true }).first()
    await expect(button).toBeVisible()
    const box = await button.boundingBox()
    expect(box?.height ?? 0).toBeGreaterThanOrEqual(40)
  })

  test("قطع API پیام قطع ارتباط با تلاش دوباره می‌دهد، نه صفحه‌ی ورود", async ({ page }) => {
    await page.route("**/api/**", (route) => route.abort())
    await page.goto("/tasks")
    await expect(page.getByRole("heading", { level: 1, name: "ارتباط با سرور قطع است" })).toBeVisible()
    await expect(page.getByRole("button", { name: "تلاش دوباره" })).toBeVisible()
    await expect(page.getByRole("heading", { name: "ورود به سامانه" })).toHaveCount(0)
    await page.unroute("**/api/**")
    await page.getByRole("button", { name: "تلاش دوباره" }).click()
    await expect(page.getByRole("heading", { level: 1, name: "کارتابل" })).toBeVisible()
  })

  test("تنظیمات روی موبایل انتخابگر فشرده‌ی بخش دارد", async ({ page }) => {
    test.skip(!isMobile(page), "فقط موبایل")
    await page.goto("/admin/settings")
    const select = page.getByRole("combobox", { name: "بخش‌های تنظیمات" })
    await expect(select).toBeVisible()
    await select.selectOption({ label: "سامانه و امنیت" })
    await expect(page).toHaveURL(/section=system/)
    await expect(page.getByRole("region", { name: "سامانه و امنیت" })).toBeVisible()
  })

  test("مدیر سامانه در بخش بی‌مورد پیام «از خودتان بخواهید» نمی‌بیند", async ({ page }) => {
    await page.goto("/hr/me")
    await expect(page.getByText("از مدیر سامانه بخواهید")).toHaveCount(0)
    await expect(page.getByRole("heading", { name: /پرونده‌ی پرسنلی برای شما ثبت نشده|موردی برای نمایش نیست/ })).toBeVisible()
  })
})
