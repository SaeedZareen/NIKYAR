import { readFileSync } from "node:fs"
import { tmpdir } from "node:os"
import path from "node:path"
import { expect, test, type Page } from "@playwright/test"

// تست دود بیلد تولید (بسته‌ی اصلاحی ۱): روی نمونه‌ی نصب‌شده با CSP واقعی،
// ثبت درخواست تازه و تأیید مدیر در کارتابل سرتاسری از رابط کاربری انجام می‌شود
// و هیچ خطای CSP/eval در کنسول نیست. روی Vite dev این مسیر همیشه سالم به نظر می‌رسید.

async function call(page: Page, method: string, url: string, body?: unknown) {
  return page.evaluate(
    async ({ method, url, body }) => {
      const token = decodeURIComponent(document.cookie.match(/csrftoken=([^;]+)/)?.[1] ?? "")
      const r = await fetch(url, { method, headers: { "Content-Type": "application/json", "X-CSRFToken": token }, body: body ? JSON.stringify(body) : undefined })
      return r.json()
    },
    { method, url, body }
  )
}

const unique = (prefix: string) => `${prefix}_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`
const PASSWORD = "First-Pass-123"

const prop = (name: string, value: unknown) => `<spiffworkflow:property name="${name}" value='${JSON.stringify(value)}'/>`

function bpmn(bossId: number) {
  const decisions = [
    { value: "ok", label: "تأیید" },
    { value: "no", label: "رد", comment: "required" },
  ]
  const props = { assignee: { type: "user", user: bossId }, decisions }
  return (
    '<?xml version="1.0" encoding="UTF-8"?><bpmn:definitions xmlns:bpmn="http://www.omg.org/spec/BPMN/20100524/MODEL" xmlns:spiffworkflow="http://spiffworkflow.org/bpmn/schema/1.0/core" id="d" targetNamespace="http://bpmn.io/schema/bpmn"><bpmn:process id="smoke" isExecutable="true">' +
    '<bpmn:startEvent id="start"><bpmn:outgoing>f0</bpmn:outgoing></bpmn:startEvent>' +
    `<bpmn:userTask id="boss_ok" name="تأیید مدیر"><bpmn:extensionElements><spiffworkflow:properties>${Object.entries(props)
      .map(([k, v]) => prop(k, v))
      .join("")}</spiffworkflow:properties></bpmn:extensionElements><bpmn:incoming>f0</bpmn:incoming><bpmn:outgoing>f1</bpmn:outgoing></bpmn:userTask>` +
    '<bpmn:endEvent id="end"><bpmn:incoming>f1</bpmn:incoming></bpmn:endEvent>' +
    '<bpmn:sequenceFlow id="f0" sourceRef="start" targetRef="boss_ok"/>' +
    '<bpmn:sequenceFlow id="f1" sourceRef="boss_ok" targetRef="end"/>' +
    "</bpmn:process></bpmn:definitions>"
  )
}

test("ثبت درخواست و تأیید مدیر روی بیلد تولید با CSP واقعی", async ({ page, browser }) => {
  const errors: string[] = []
  const watch = (p: Page) => {
    p.on("pageerror", (e) => errors.push(e.message))
    p.on("console", (m) => m.type() === "error" && errors.push(m.text()))
  }
  watch(page)

  // CSP تولید هست و unsafe-eval ندارد؛ اگر روزی کسی آن را اضافه کند همین‌جا قرمز می‌شود.
  const home = await page.goto("/login")
  const csp = home?.headers()["content-security-policy"] ?? ""
  expect(csp).toContain("script-src 'self'")
  expect(csp).not.toContain("unsafe-eval")

  // راه‌اندازی نخستین با نسخه‌ی نمایشی، مثل مشتری تازه‌نصب‌کرده.
  await expect(page).toHaveURL(/\/setup$/)
  const code = readFileSync(path.join(tmpdir(), "nikyar-e2e-production", "setup_code"), "utf-8").trim()
  await page.getByLabel("کد راه‌اندازی", { exact: true }).fill(code.toLowerCase())
  await page.getByRole("radio", { name: "نسخه‌ی نمایشی" }).click()
  await page.getByRole("button", { name: "ساخت نسخه‌ی نمایشی" }).click()
  await expect(page).toHaveURL(/\/login$/, { timeout: 30_000 })
  await page.getByLabel("نام کاربری", { exact: true }).fill("admin")
  await page.getByLabel("گذرواژه", { exact: true }).fill("nikyar123")
  await page.getByRole("button", { name: "ورود" }).click()
  await expect(page.getByRole("heading", { level: 1, name: "پیشخوان" })).toBeVisible()

  // مدیر و فرایند یک‌مرحله‌ای با فرم دارای فیلد الزامی (چیدمان از API؛ مسیر مشتری در UI سنجیده می‌شود).
  const bossName = unique("boss")
  const boss = await call(page, "POST", "/api/auth/users/", {
    username: bossName,
    first_name: "بهرام",
    last_name: "مدیری",
    gender: "male",
    must_change_password: false,
    password: PASSWORD,
  })
  const form = await call(page, "POST", "/api/forms/", { code: unique("smoke").replace(/_/g, "-"), title: "فرم دود تولید", fill_by_everyone: true })
  const fields = [{ id: "subject", type: "text", label: "موضوع", required: true }]
  await call(page, "PATCH", `/api/forms/versions/${form.draft_version}/`, { definition: { sections: [{ id: "s", fields }] } })
  await call(page, "POST", `/api/forms/versions/${form.draft_version}/publish/`)
  const title = `درخواست دود تولید ${Date.now()}`
  const process = await call(page, "POST", "/api/workflow/processes/", { code: unique("smoke").replace(/_/g, "-"), title, form: form.id, start_by_everyone: true, public_tracking: true })
  await call(page, "PATCH", `/api/workflow/versions/${process.draft_version}/`, { bpmn: bpmn(boss.id) })
  await call(page, "POST", `/api/workflow/versions/${process.draft_version}/publish/`)

  // ثبت درخواست از UI: اول با فیلد الزامی خالی، خطای فارسی فیلدبه‌فیلد باید دیده شود.
  await page.goto("/requests/new")
  await page.getByRole("link", { name: title }).click()
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible()
  await page.getByRole("button", { name: "ثبت نهایی" }).click()
  await expect(page.getByText("تکمیل «موضوع» الزامی است.", { exact: true })).toBeVisible()

  // ثبت معتبر: پنجره‌ی مرور و تأیید نهایی و پیام موفقیت.
  await page.getByLabel("موضوع", { exact: true }).fill("میز اداری")
  await page.getByRole("button", { name: "ثبت نهایی" }).click()
  await page.getByRole("dialog", { name: "مرور و تأیید نهایی" }).getByRole("button", { name: /^تأیید و (ثبت|ذخیره)$/ }).click()
  await expect(page.getByRole("status").filter({ hasText: "ثبت شد" })).toBeVisible()
  // کد پیگیری عمومی در صفحه‌ی تأیید (6.9)
  const confirmation = await page.getByRole("status").filter({ hasText: "ثبت شد" }).innerText()
  const trackingCode = confirmation.match(/[0-9A-Z]{4}(?:-[0-9A-Z]{4}){4}/)?.[0]
  expect(trackingCode).toBeTruthy()

  // تأیید مدیر در کارتابل از UI.
  const bossContext = await browser.newContext({ storageState: { cookies: [], origins: [] }, viewport: { width: 1366, height: 768 } })
  const bossPage = await bossContext.newPage()
  watch(bossPage)
  await bossPage.goto("/login")
  await bossPage.getByLabel("نام کاربری", { exact: true }).fill(bossName)
  await bossPage.getByLabel("گذرواژه", { exact: true }).fill(PASSWORD)
  await bossPage.getByRole("button", { name: "ورود" }).click()
  // گذرواژه‌ای که مدیر سامانه برای دیگری می‌گذارد همیشه موقت است (بسته‌ی اصلاحی ۳)؛
  // مدیر در نخستین ورود گذرواژه‌ی تازه می‌گذارد، مثل مشتری واقعی.
  await expect(bossPage.getByRole("heading", { level: 1, name: "تعیین گذرواژه‌ی تازه" })).toBeVisible()
  await bossPage.getByLabel("گذرواژه‌ی فعلی", { exact: true }).fill(PASSWORD)
  await bossPage.getByLabel("گذرواژه‌ی جدید", { exact: true }).fill(`${PASSWORD}-2`)
  await bossPage.getByLabel("تکرار گذرواژه‌ی جدید", { exact: true }).fill(`${PASSWORD}-2`)
  await bossPage.getByRole("button", { name: "ذخیره‌ی تغییرات" }).click()
  await expect(bossPage.getByRole("heading", { level: 1, name: "پیشخوان" })).toBeVisible({ timeout: 30_000 })
  await bossPage.goto("/tasks")
  await expect(bossPage.getByRole("heading", { level: 1, name: "کارتابل" })).toBeVisible()
  await bossPage.getByRole("tabpanel").getByText(title).first().click()
  await expect(bossPage.getByRole("heading", { level: 1, name: "تأیید مدیر" })).toBeVisible()
  await bossPage.getByRole("button", { name: "تأیید", exact: true }).click()
  await bossPage.getByRole("alertdialog").getByRole("button", { name: "ثبت «تأیید»" }).click()
  await expect(bossPage.getByText("«تأیید» برای «تأیید مدیر» ثبت شد.")).toBeVisible()
  await bossContext.close()

  // صفحه‌های عمومی 6.9 زیر همان CSP: پیگیری بی ورود، QR روی چاپ و اصالت سند.
  const system = await call(page, "GET", "/api/settings/system/")
  await call(page, "PUT", "/api/settings/system/", { ...system, public_doc_request: true })
  const messaging = await call(page, "GET", "/api/settings/messaging/")
  await call(page, "PUT", "/api/settings/messaging/", { ...messaging, site_url: "https://nikyar.example.ir" })
  const mine = await call(page, "GET", "/api/workflow/requests/")
  const requestId = (mine.results ?? mine).find((r: { process_title: string }) => r.process_title === title).id
  const qr = await call(page, "GET", `/api/public/document/request/${requestId}/`)
  expect(qr.url).toContain("https://nikyar.example.ir/verify/")
  await page.goto(`/print/requests/${requestId}`)
  await expect(page.getByRole("img", { name: "کد QR اصالت سند" })).toBeVisible()
  await expect(page.getByText(qr.url)).toBeVisible()

  const publicContext = await browser.newContext({ storageState: { cookies: [], origins: [] }, viewport: { width: 390, height: 844 } })
  const publicPage = await publicContext.newPage()
  watch(publicPage)
  await publicPage.goto("/track")
  await expect(publicPage.getByRole("heading", { level: 1, name: "پیگیری درخواست" })).toBeVisible()
  await publicPage.getByLabel("کد پیگیری").fill(trackingCode!)
  await publicPage.getByRole("button", { name: "پیگیری" }).click()
  await expect(publicPage.getByText("پایان‌یافته")).toBeVisible()
  await expect(publicPage.getByText("میز اداری")).toHaveCount(0)
  await publicPage.goto(`/verify/${qr.url.split("/verify/")[1]}`)
  await expect(publicPage.getByRole("heading", { level: 1, name: "اصالت سند" })).toBeVisible()
  await expect(publicPage.getByText("معتبر", { exact: true })).toBeVisible()
  await expect(publicPage.getByText(/اصل بودن کاغذ/)).toBeVisible()
  await publicContext.close()

  // هیچ خطای eval/CSP در کنسول هیچ‌کدام از دو کاربر نیست.
  expect(errors.filter((e) => /eval|Content Security Policy|unsafe-eval/i.test(e))).toEqual([])
})
