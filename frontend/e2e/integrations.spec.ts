import { expect, test } from "@playwright/test"
import { expectAccessible } from "./helpers"

/** اتصال بیرونی (6.10): کلید اصلی پیش‌فرض خاموش، ساخت کلید و مقصد، نمایش یک‌باره‌ی راز، سابقه‌ی فراخوانی فرایندها. */
test("روشن‌کردن اتصال، ساخت کلید و مقصد وب‌هوک", async ({ page }, info) => {
  // کلید اصلی وضعیت سراسری است؛ فقط پروژه‌ی دسکتاپ آن را تغییر می‌دهد
  test.skip(info.project.name !== "desktop")
  const id = Math.random().toString(36).slice(2, 7)
  await page.goto("/admin/integrations")
  await expect(page.getByRole("heading", { level: 1, name: "اتصال بیرونی" })).toBeVisible()
  await expectAccessible(page)

  // روشن‌کردن کلید اصلی (اگر از اجرای قبلی روشن مانده، همان می‌ماند)
  const master = page.getByRole("switch", { name: "اتصال بیرونی روشن است" })
  if ((await master.getAttribute("aria-checked")) !== "true") await master.click()
  await page.getByRole("button", { name: "ذخیره‌ی تنظیمات" }).click()
  await expect(page.getByText("تنظیمات اتصال بیرونی ذخیره شد.")).toBeVisible()

  // ساخت کلید: متن کامل فقط یک بار در پنجره می‌آید
  await page.getByRole("button", { name: "کلید تازه" }).click()
  const keyDialog = page.getByRole("dialog", { name: "کلید API تازه" })
  await keyDialog.getByLabel("نام (نرم‌افزار مقصد)").fill(`حسابداری ${id}`)
  await keyDialog.getByLabel("کاربر سامانه‌ای").click()
  await page.getByRole("option").first().click()
  await keyDialog.getByRole("button", { name: "ساخت کلید" }).click()
  const secretDialog = page.getByRole("dialog", { name: "متن کلید API" })
  await expect(secretDialog.getByLabel("متن کلید API")).toHaveValue(/^nky_/)
  await secretDialog.getByRole("button", { name: "ثبتش کردم" }).click()
  await expect(page.getByText(`حسابداری ${id}`)).toBeVisible()

  // مقصد داخلی اول هشدار و تأیید آگاهانه می‌خواهد
  await page.getByRole("button", { name: "مقصد تازه" }).click()
  const destDialog = page.getByRole("dialog", { name: "مقصد وب‌هوک تازه" })
  await destDialog.getByLabel("نام", { exact: true }).fill(`مقصد ${id}`)
  await destDialog.getByLabel("نشانی مقصد").fill("http://192.168.1.10:9000/hook")
  await destDialog.getByRole("button", { name: "ساخت مقصد" }).click()
  await expect(destDialog.getByText("مقصد داخل شبکه‌ی سازمان", { exact: true })).toBeVisible()
  await destDialog.getByLabel(/تأیید می‌کنم مقصد داخل شبکه‌ی سازمان است/).click()
  await destDialog.getByRole("button", { name: "ساخت مقصد" }).click()
  const webhookSecret = page.getByRole("dialog", { name: "راز امضای وب‌هوک" })
  await expect(webhookSecret.getByLabel("راز امضای وب‌هوک")).toHaveValue(/^whsec_/)
  await webhookSecret.getByRole("button", { name: "ثبتش کردم" }).click()
  await expect(page.getByText(`مقصد ${id}`)).toBeVisible()
  await expect(page.getByText("داخلی", { exact: true })).toBeVisible()
  // سابقه‌ی فراخوانی بیرونی فرایندها (گام دوم) هم روی همین صفحه است
  await expect(page.getByRole("heading", { name: "سابقه‌ی فراخوانی بیرونی فرایندها" })).toBeVisible()
  await expectAccessible(page)

  // برگرداندن کلید اصلی به خاموش تا آزمون‌های دیگر وضعیت سراسری تازه نبینند
  await master.click()
  await page.getByRole("button", { name: "ذخیره‌ی تنظیمات" }).click()
  await expect(page.getByText("تنظیمات اتصال بیرونی ذخیره شد.")).toBeVisible()
})
