import { expect, test, type Page } from "@playwright/test"
import { collectErrors, expectAccessible, confirmReview } from "./helpers"

/** افزودن از جعبه‌ابزار؛ روی صفحه‌ی باریک جعبه‌ابزار در پانل «افزودن فیلد» است. */
const narrow = (page: Page) => (page.viewportSize()?.width ?? 0) < 1280

async function addTool(page: Page, name: string) {
  if (narrow(page)) await page.getByRole("button", { name: "افزودن فیلد" }).click()
  await page.getByRole("button", { name: `افزودن «${name}»` }).click()
}

/** پانل ویژگی‌ها (روی صفحه‌ی باریک پانل کناری است و پس از کار بسته می‌شود). */
const props = (page: Page) => page.getByRole("dialog", { name: "ویژگی‌ها" }).or(page.getByRole("region", { name: "ویژگی‌ها" }))
async function closeProps(page: Page) {
  if (!narrow(page)) return
  await page.keyboard.press("Escape")
  await expect(page.getByRole("dialog", { name: "ویژگی‌ها" })).toBeHidden()
}

async function createForm(page: Page, title: string) {
  await page.goto("/forms/design")
  await page.getByRole("button", { name: "فرم جدید", exact: true }).click()
  await page.getByLabel("عنوان", { exact: true }).fill(title)
  await page.getByRole("button", { name: "ساخت و رفتن به طراح" }).click()
  await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible()
}

test.describe("طراح فرم", () => {
  test("ساخت فرم، ویژگی‌ها، خطای سرور، واگرد، انتشار و پر کردن", async ({ page }, info) => {
    test.slow()
    const errors = collectErrors(page)
    const title = `فرم طراحی ${info.project.name} ${Date.now()}`
    await createForm(page, title)

    await addTool(page, "متن یک‌خطی")
    await props(page).getByLabel("برچسب", { exact: true }).fill("موضوع درخواست")
    await props(page).getByLabel("الزامی", { exact: true }).click()
    // برچسب خالی: سرور تعریف را رد می‌کند و پیامش در پانل و کادر قرمز روی بوم می‌آید
    await props(page).getByLabel("برچسب", { exact: true }).fill("")
    await expect(props(page).getByText("برچسب فیلد الزامی است.")).toBeVisible()
    await expect(page.getByText(/ایراد در تعریف فرم هست/)).toBeVisible()
    await props(page).getByLabel("برچسب", { exact: true }).fill("موضوع درخواست")
    await closeProps(page)
    await expect(page.getByText(/ذخیره شد/)).toBeVisible()

    await addTool(page, "انتخاب یکی")
    await props(page).getByLabel("برچسب", { exact: true }).fill("اولویت")
    await props(page).getByLabel("گزینه‌ها ۱", { exact: true }).fill("عادی")
    await props(page).getByLabel("گزینه‌ها ۲", { exact: true }).fill("فوری")
    await closeProps(page)

    // واگرد افزودن بلوک
    await addTool(page, "اطلاعات تماس")
    await closeProps(page)
    await expect(page.getByRole("button", { name: /انتخاب «موبایل»/ })).toBeVisible()
    await page.getByRole("button", { name: /^واگرد/ }).click()
    await expect(page.getByRole("button", { name: /انتخاب «موبایل»/ })).toHaveCount(0)
    await page.getByRole("button", { name: /^ازنو/ }).click()
    await expect(page.getByRole("button", { name: /انتخاب «موبایل»/ })).toBeVisible()
    await expect(page.getByText(/ذخیره شد/)).toBeVisible()
    await expectAccessible(page)

    await page.getByRole("button", { name: "انتشار" }).click()
    await expect(page.getByText(new RegExp(`نسخه‌ی ۱ «${title}» منتشر شد`))).toBeVisible()
    await expect(page.getByRole("button", { name: "ویرایش فرم" })).toBeVisible()

    await page.goto("/forms")
    await page.getByRole("link", { name: title }).click()
    // صفحه‌ی پر کردن پس از انتشار، زیر بار سه پروژه‌ی هم‌زمان گاهی بیش از ۵ ثانیه طول می‌کشد
    await expect(page.getByLabel("موضوع درخواست", { exact: true })).toBeVisible({ timeout: 15_000 })
    await expect(page.getByRole("radio", { name: "فوری" })).toBeVisible()
    // تنها خطای کنسول، پاسخ ۴۰۰ ذخیره‌ی عمدی تعریف نادرست است.
    expect(errors.filter((e) => !e.includes("status of 400"))).toEqual([])
  })

  test("جابه‌جایی با صفحه‌کلید، کشیدن از جعبه‌ابزار و پیش‌نویس تازه", async ({ page }, info) => {
    test.skip(info.project.name !== "desktop", "کشیدن از جعبه‌ابزار فقط وقتی جعبه‌ابزار کنار بوم است (صفحه‌ی پهن)")
    await createForm(page, `جابه‌جایی ${Date.now()}`)
    await addTool(page, "متن یک‌خطی")
    await props(page).getByLabel("برچسب", { exact: true }).fill("اول")
    await addTool(page, "عدد")
    await props(page).getByLabel("برچسب", { exact: true }).fill("دوم")

    const order = async () => (await page.getByRole("button", { name: /^انتخاب «/ }).evaluateAll((els) => els.map((e) => e.getAttribute("aria-label"))))
    expect(await order()).toEqual(["انتخاب «اول»", "انتخاب «دوم»"])

    // صفحه‌کلید: برداشتن «دوم» با Space و بردن به جای «اول» (در بخش دوستونه، سمت راست آن)
    await page.getByRole("button", { name: /انتخاب «دوم»/ }).click()
    await page.getByRole("button", { name: /جابه‌جایی «دوم»/ }).focus()
    // هر کلید پس از اعلام صفحه‌خوان (جابه‌جایی چند لحظه پس از Space فعال می‌شود)
    const live = page.locator("[id^=DndLiveRegion]")
    await page.keyboard.press("Space")
    await expect(live).toContainText("«دوم» روی «دوم» است.")
    // کلید جهت گاهی پیش از اندازه‌گیری مقصدها می‌رسد؛ تا اعلام جای تازه تکرار می‌شود (در لبه اثری ندارد)
    await expect(async () => {
      await page.keyboard.press("ArrowRight")
      await expect(live).toContainText("«دوم» روی «اول» است.", { timeout: 1000 })
    }).toPass()
    await page.keyboard.press("Space")
    await expect.poll(order).toEqual(["انتخاب «دوم»", "انتخاب «اول»"])

    // کشیدن «متن چندخطی» از جعبه‌ابزار روی «اول»
    const tool = page.getByRole("button", { name: "افزودن «متن چندخطی»" })
    await tool.scrollIntoViewIfNeeded()
    const target = page.getByRole("button", { name: /انتخاب «اول»/ })
    const from = (await tool.boundingBox())!
    const to = (await target.boundingBox())!
    await page.mouse.move(from.x + from.width / 2, from.y + from.height / 2)
    await page.mouse.down()
    await page.mouse.move(from.x - 40, from.y, { steps: 5 })
    await page.mouse.move(to.x + to.width / 2, to.y + 5, { steps: 10 })
    await page.mouse.up()
    await expect.poll(order).toEqual(["انتخاب «دوم»", "انتخاب «متن چندخطی»", "انتخاب «اول»"])

    await expect(page.getByText(/ذخیره شد/)).toBeVisible()
    await page.getByRole("button", { name: "انتشار" }).click()
    await page.getByRole("button", { name: "ویرایش فرم" }).click()
    await expect(page.getByText(/پیش‌نویس نسخه‌ی ۲/)).toBeVisible()
  })
})

test.describe("قاعده‌های فرم", () => {
  test("نمایش و الزام شرطی، فرمول شمار روز و اعتبارسنجی بین فیلدها", async ({ page }, info) => {
    test.slow() // طراحی کامل یک فرم و پر کردنش؛ زیر بار سه اندازه‌ی هم‌زمان بیش از ۳۰ ثانیه
    const errors = collectErrors(page)
    const title = `مرخصی با قاعده ${info.project.name} ${Date.now()}`
    await createForm(page, title)
    const panel = props(page)

    await addTool(page, "انتخاب یکی")
    await panel.getByLabel("برچسب", { exact: true }).fill("نوع مرخصی")
    await panel.getByLabel("گزینه‌ها ۱", { exact: true }).fill("استحقاقی")
    await panel.getByLabel("گزینه‌ها ۲", { exact: true }).fill("استعلاجی")
    await panel.getByLabel("الزامی", { exact: true }).click()
    await closeProps(page)
    for (const label of ["از تاریخ", "تا تاریخ"]) {
      await addTool(page, "تاریخ")
      await panel.getByLabel("برچسب", { exact: true }).fill(label)
      await closeProps(page)
    }
    await addTool(page, "محاسبه‌ای")
    await panel.getByLabel("برچسب", { exact: true }).fill("شمار روز")
    const pick = async (name: string, option: string) => {
      await panel.getByRole("combobox", { name, exact: true }).click()
      await page.getByRole("option", { name: option, exact: true }).click()
    }
    await pick("عمل", "شمار روز بین دو تاریخ (هر دو سر شامل)")
    await pick("از تاریخ", "از تاریخ")
    await pick("تا تاریخ", "تا تاریخ")
    await closeProps(page)

    await addTool(page, "متن یک‌خطی")
    await panel.getByLabel("برچسب", { exact: true }).fill("شماره‌ی گواهی پزشک")
    for (const rule of ["نمایش شرطی", "الزامی شرطی"]) {
      await panel.getByLabel(rule, { exact: true }).click()
      const editor = panel.getByRole("switch", { name: rule }).locator("xpath=ancestor::*[@data-slot='field'][1]")
      await editor.getByRole("combobox", { name: "شرط ۱: فیلد" }).click()
      await page.getByRole("option", { name: "نوع مرخصی", exact: true }).click()
      await editor.getByRole("combobox", { name: "شرط ۱: مقدار" }).click()
      await page.getByRole("option", { name: "استعلاجی", exact: true }).click()
    }
    await closeProps(page)

    // اعتبارسنجی: «تا تاریخ» بیشتر یا برابر «از تاریخ»
    await page.getByRole("button", { name: /ویژگی‌های فرم/ }).click()
    await panel.getByRole("button", { name: "قاعده‌ی تازه" }).click()
    await panel.getByRole("combobox", { name: "شرط ۱: فیلد" }).click()
    await page.getByRole("option", { name: "تا تاریخ", exact: true }).click()
    await panel.getByRole("combobox", { name: "شرط ۱: عملگر" }).click()
    await page.getByRole("option", { name: "بیشتر یا برابر", exact: true }).click()
    await panel.getByRole("combobox", { name: "شرط ۱: نوع" }).click()
    await page.getByRole("option", { name: "فیلد دیگر", exact: true }).click()
    await panel.getByRole("combobox", { name: "شرط ۱: فیلد", exact: true }).nth(1).click()
    await page.getByRole("option", { name: "از تاریخ", exact: true }).click()
    await panel.getByLabel("پیام خطا", { exact: true }).fill("«تا تاریخ» باید بعد از «از تاریخ» باشد.")
    await panel.getByRole("combobox", { name: "نمایش پیام زیر" }).click()
    await page.getByRole("option", { name: "تا تاریخ", exact: true }).click()
    await closeProps(page)
    await expect(page.getByText(/ذخیره شد/)).toBeVisible()
    await expectAccessible(page)
    await page.getByRole("button", { name: "انتشار" }).click()
    await expect(page.getByRole("button", { name: "ویرایش فرم" })).toBeVisible()

    // پر کردن: گواهی فقط برای استعلاجی، شمار روز زنده، خطای بازه
    await page.goto("/forms")
    await page.getByRole("link", { name: title }).click()
    await expect(page.getByRole("textbox", { name: "شماره‌ی گواهی پزشک" })).toHaveCount(0)
    await page.getByRole("radio", { name: "استعلاجی" }).click()
    await expect(page.getByLabel("شماره‌ی گواهی پزشک", { exact: true })).toBeVisible()
    await page.getByLabel("از تاریخ", { exact: true }).fill("14050905")
    await page.getByLabel("تا تاریخ", { exact: true }).fill("14050901")
    // فرمول شمار روز زنده (هنوز بازه نادرست است)
    await expect(page.getByRole("group", { name: "شمار روز" }).getByRole("status")).toHaveText(/−۳/)
    await page.getByRole("button", { name: "ثبت نهایی" }).click()
    await expect(page.getByRole("alert").filter({ hasText: "لطفاً این موارد" })).toContainText("تکمیل «شماره‌ی گواهی پزشک» الزامی است.")
    await page.getByLabel("شماره‌ی گواهی پزشک", { exact: true }).fill("پ-۱۲۳")
    await page.getByRole("button", { name: "ثبت نهایی" }).click()
    await expect(page.getByRole("alert").filter({ hasText: "لطفاً این موارد" })).toContainText("«تا تاریخ» باید بعد از «از تاریخ» باشد.")
    await page.getByLabel("تا تاریخ", { exact: true }).fill("14050907")
    await expect(page.getByRole("group", { name: "شمار روز" }).getByRole("status")).toHaveText("۳")
    await page.getByRole("button", { name: "ثبت نهایی" }).click()
    await confirmReview(page)
    await expect(page.getByText(`فرم «${title}» ثبت شد.`)).toBeVisible()
    const data = await page.evaluate(async () => (await fetch("/api/forms/submissions/?mine=true").then((r) => r.json())).results[0].data)
    expect(Object.values(data)).toContain(3)
    expect(errors.filter((e) => !e.includes("status of 400"))).toEqual([])
  })
})

test.describe("چیدمان و شرط تودرتو", () => {
  test("ستون‌های بخش روی بوم، پهنا، ردیف تازه و گروه «یا» درون «و»", async ({ page }, info) => {
    test.skip(info.project.name === "mobile", "چیدمان چندستونه از پهنای تبلت به بالا")
    test.slow()
    const title = `چیدمان ${info.project.name} ${Date.now()}`
    await createForm(page, title)
    for (const label of ["الف", "ب", "ج"]) {
      await addTool(page, "متن یک‌خطی")
      await props(page).getByLabel("برچسب", { exact: true }).fill(label)
      await closeProps(page)
    }
    const section = page.getByRole("region", { name: "مشخصات" })
    await section.getByRole("button", { name: "۳ ستون", exact: true }).click()
    await expect(section.getByRole("button", { name: "۳ ستون", exact: true })).toHaveAttribute("aria-pressed", "true")

    await page.getByRole("button", { name: /انتخاب «الف»/ }).click()
    await closeProps(page)
    await page.getByRole("button", { name: /پهنای «الف»: ۱ ستون/ }).click()
    await expect(page.getByRole("button", { name: /پهنای «الف»: ۲ ستون/ })).toBeVisible()

    await page.getByRole("button", { name: /انتخاب «ج»/ }).click()
    await props(page).getByLabel("شروع از ردیف تازه", { exact: true }).click()
    await props(page).getByLabel("نمایش شرطی", { exact: true }).click()
    await props(page).getByRole("button", { name: "گروه شرط (یا)" }).click()
    await expect(props(page).getByRole("combobox", { name: "گروه ۲ ـ ترکیب شرط‌ها" })).toBeVisible()
    await closeProps(page)
    await expect(page.getByText(/ذخیره شد/)).toBeVisible()

    const definition = await page.evaluate(async (formTitle) => {
      const forms = (await fetch("/api/forms/?page_size=100").then((r) => r.json())).results as { id: number; title: string; draft_version: number }[]
      const form = forms.find((f) => f.title === formTitle)!
      const version = await fetch(`/api/forms/versions/${form.draft_version}/`).then((r) => r.json())
      return version.definition ?? version
    }, title)
    expect(definition).toHaveProperty("sections")
    const [section0] = definition.sections
    const byLabel = (l: string) => section0.fields.find((f: { label: string }) => f.label === l)
    expect(section0.columns).toBe(3)
    expect(byLabel("الف").span).toBe(2)
    expect(byLabel("ج").new_row).toBe(true)
    expect(byLabel("ج").visible_if.and[1]).toHaveProperty("or")
    await expectAccessible(page)
  })
})

test.describe("ویژگی‌های پیشرفته‌ی فیلد", () => {
  test("پیش‌پر و فقط‌خواندنی، الگوی دلخواه، مقدار یکتا، گزینه‌ی «سایر»، بازه‌ی تاریخ و پیش‌فرض", async ({ page }, info) => {
    test.slow()
    const errors = collectErrors(page)
    const title = `فرم پیشرفته ${info.project.name} ${Date.now()}`
    await createForm(page, title)

    await addTool(page, "متن یک‌خطی")
    await props(page).getByLabel("برچسب", { exact: true }).fill("ثبت‌کننده")
    await props(page).getByLabel("پیش‌پر از حساب کاربر", { exact: true }).click()
    await page.getByRole("option", { name: "نام کاربری" }).click()
    await props(page).getByLabel("فقط‌خواندنی", { exact: true }).click()
    await closeProps(page)

    await addTool(page, "متن یک‌خطی")
    await props(page).getByLabel("برچسب", { exact: true }).fill("کد پرسنلی")
    await props(page).getByLabel("الگوی دلخواه", { exact: true }).fill("^P-\\d{3}$")
    // بی پیام خطا، سرور الگو را نمی‌پذیرد
    await expect(props(page).getByText("برای الگو پیام خطا بنویسید.")).toBeVisible()
    await props(page).getByLabel("پیام خطای الگو", { exact: true }).fill("کد پرسنلی به شکل P-123 است.")
    await closeProps(page)

    await addTool(page, "کد ملی")
    await props(page).getByLabel("برچسب", { exact: true }).fill("کد ملی متقاضی")
    await props(page).getByLabel("مقدار یکتا", { exact: true }).click()
    await closeProps(page)

    await addTool(page, "انتخاب یکی")
    await props(page).getByLabel("برچسب", { exact: true }).fill("آشنایی")
    await props(page).getByLabel("گزینه‌ی «سایر» با کادر متن", { exact: true }).click()
    await expect(props(page).getByLabel("برچسب گزینه‌ی سایر", { exact: true })).toHaveValue("سایر")
    // پیش‌فرض با همان کنترل پرکننده
    await props(page).getByRole("radio", { name: "گزینه‌ی ۲" }).click()
    await closeProps(page)

    await addTool(page, "تاریخ")
    await props(page).getByLabel("برچسب", { exact: true }).fill("تاریخ مراجعه")
    await props(page).getByLabel("بیشترین (روز نسبت به امروز)", { exact: true }).fill("0")
    await closeProps(page)
    await expect(page.getByText(/ذخیره شد/)).toBeVisible()
    await expectAccessible(page)

    await page.getByRole("button", { name: "انتشار" }).click()
    await expect(page.getByText(new RegExp(`نسخه‌ی ۱ «${title}» منتشر شد`))).toBeVisible()

    const fill = async (nid: string) => {
      await page.goto("/forms")
      await page.getByRole("link", { name: title }).click()
      // فقط‌خواندنی متن ثابت است، نه ورودی غیرفعال (بسته‌ی اصلاحی ۱۷)
      await expect(page.getByText("admin", { exact: true })).toBeVisible()
      await expect(page.getByRole("textbox", { name: "ثبت‌کننده" })).toHaveCount(0)
      await expect(page.getByRole("radio", { name: "گزینه‌ی ۲" })).toBeChecked()
      await page.getByLabel("کد پرسنلی", { exact: true }).fill("x-1")
      await page.getByLabel("کد ملی متقاضی", { exact: true }).fill(nid)
      await page.getByRole("radio", { name: "سایر" }).click()
      await page.getByLabel("سایر (آشنایی)", { exact: true }).fill("همکار")
      await page.getByLabel("تاریخ مراجعه", { exact: true }).fill("14990101")
      await page.getByRole("button", { name: "ثبت نهایی" }).click()
      // الگو در مرورگر و بازه‌ی تاریخ (نسبت به امروز سرور) در سرور سنجیده می‌شود
      const summary = page.getByRole("alert").filter({ hasText: "لطفاً این موارد را اصلاح کنید" })
      await expect(summary).toContainText("کد پرسنلی به شکل P-123 است.")
      await page.getByLabel("کد پرسنلی", { exact: true }).fill("P-123")
      await page.getByRole("button", { name: "ثبت نهایی" }).click()
      await confirmReview(page)
      await expect(page.getByText(/«تاریخ مراجعه» نباید بعد از/).first()).toBeVisible()
      await page.getByLabel("تاریخ مراجعه", { exact: true }).fill("14000101")
      await page.getByRole("button", { name: "ثبت نهایی" }).click()
      await confirmReview(page)
    }
    await fill("0084575948")
    await expect(page.getByText(`فرم «${title}» ثبت شد.`)).toBeVisible()
    // همان کد ملی در ثبت دوم: خطای یکتایی از سرور
    await fill("0084575948")
    await expect(page.getByText("این «کد ملی متقاضی» پیش‌تر در ثبت دیگری از همین فرم آمده است.").first()).toBeVisible()
    await expectAccessible(page)
    expect(errors.filter((e) => !e.includes("status of 400"))).toEqual([])
  })
})

test.describe("گروه تکرارشونده در طراح", () => {
  test("افزودن فیلد به گروه، ایراد فیلد درون گروه، نمایش، جمع گروه در فرمول و پر کردن", async ({ page }, info) => {
    test.slow()
    const errors = collectErrors(page)
    const title = `فرم گروه ${info.project.name} ${Date.now()}`
    await createForm(page, title)

    await addTool(page, "گروه تکرارشونده")
    await props(page).getByLabel("برچسب", { exact: true }).fill("اقلام")
    await closeProps(page)
    // گروه انتخاب‌شده است: نوع تازه درون گروه می‌رود
    await addTool(page, "مبلغ (ریال)")
    await expect(props(page).getByText("درون «اقلام»")).toBeVisible()
    await props(page).getByLabel("برچسب", { exact: true }).fill("فی")
    await closeProps(page)

    // پیوست در خانه‌ی جدول جا نمی‌شود: ایراد سرور روی همان فیلد درون گروه
    await addTool(page, "پیوست")
    await expect(props(page).getByText(/در خانه‌ی جدول جا نمی‌شود/)).toBeVisible()
    await closeProps(page)
    await page.getByRole("button", { name: "حذف «پیوست»" }).click()
    await expect(page.getByText(/ذخیره شد/)).toBeVisible()

    // نمایش «کارت» و ستون‌های کارت
    await page.getByRole("button", { name: "انتخاب «اقلام»" }).click()
    await props(page).getByRole("combobox", { name: "نمایش" }).click()
    await page.getByRole("option", { name: "کارت (فرم کوچک برای هر مورد)" }).click()
    await expect(props(page).getByLabel("ستون‌های کارت", { exact: true })).toBeVisible()
    await props(page).getByLabel("نام هر مورد", { exact: true }).fill("قلم")
    await closeProps(page)
    await expect(page.getByText(/کارت · هر مورد: قلم/)).toBeVisible()

    // فیلد محاسبه‌ای در بخش: جمع تعداد × فی
    await page.getByRole("button", { name: "مشخصات", exact: true }).click()
    await closeProps(page)
    await addTool(page, "محاسبه‌ای")
    await props(page).getByLabel("برچسب", { exact: true }).fill("جمع کل")
    await props(page).getByRole("combobox", { name: "عمل", exact: true }).click()
    await page.getByRole("option", { name: "جمع یک گروه تکرارشونده" }).click()
    await props(page).getByRole("combobox", { name: "ضرب در (در هر مورد)" }).click()
    await page.getByRole("option", { name: "فی", exact: true }).click()
    await closeProps(page)
    await expect(page.getByText(/ذخیره شد/)).toBeVisible()
    await expectAccessible(page)

    await page.getByRole("button", { name: "انتشار" }).click()
    await expect(page.getByText(new RegExp(`نسخه‌ی ۱ «${title}» منتشر شد`))).toBeVisible()
    await page.goto("/forms")
    await page.getByRole("link", { name: title }).click()
    const item = page.getByRole("group", { name: "قلم ۱", exact: true })
    await item.getByLabel("شرح", { exact: true }).fill("کاغذ")
    await item.getByLabel("تعداد", { exact: true }).fill("4")
    await item.getByLabel("فی", { exact: true }).fill("250")
    await page.getByRole("button", { name: "افزودن قلم" }).click()
    await page.getByRole("group", { name: "قلم ۲", exact: true }).getByLabel("تعداد", { exact: true }).fill("1")
    await page.getByRole("group", { name: "قلم ۲", exact: true }).getByLabel("فی", { exact: true }).fill("500")
    await expect(page.getByRole("group", { name: "جمع کل" })).toContainText(/۱.?۵۰۰/)
    await page.getByRole("button", { name: "ثبت نهایی" }).click()
    await confirmReview(page)
    await expect(page.getByText(`فرم «${title}» ثبت شد.`)).toBeVisible()
    expect(errors.filter((e) => !e.includes("status of 400"))).toEqual([])
  })
})

test.describe("وب و رسانه در طراح", () => {
  test("تصویر با بارگذاری، متن راهنمای قالب‌دار و فیلد پنهان", async ({ page }, info) => {
    test.slow()
    const errors = collectErrors(page)
    await createForm(page, `فرم رسانه ${info.project.name} ${Date.now()}`)

    // تصویر بی‌فایل ایراد دارد؛ با بارگذاری درست می‌شود
    await addTool(page, "تصویر")
    await expect(props(page).getByText("تکمیل «تصویر» الزامی است.")).toBeVisible()
    const png = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64")
    await props(page).locator('input[type=file][accept*=".png"]').first().setInputFiles({ name: "chart.png", mimeType: "image/png", buffer: png })
    await expect(props(page).getByText("chart.png")).toBeVisible()
    await props(page).getByLabel("متن جایگزین (برای صفحه‌خوان)", { exact: true }).fill("نمودار")
    await closeProps(page)
    await expect(page.getByRole("img", { name: "نمودار" })).toBeVisible()

    // متن راهنما با ویرایشگر قالب‌دار
    await addTool(page, "متن راهنما")
    const editor = props(page).getByRole("textbox", { name: "متن" })
    await editor.click()
    await page.keyboard.press("ControlOrMeta+a")
    await editor.pressSequentially("مدارک را آماده کنید")
    await props(page).getByRole("button", { name: "فهرست نقطه‌ای" }).click()
    await closeProps(page)
    await expect(page.locator("[inert] li", { hasText: "مدارک را آماده کنید" })).toBeVisible()

    await addTool(page, "فیلد پنهان")
    await props(page).getByLabel("برچسب", { exact: true }).fill("منبع")
    await props(page).getByLabel("پارامتر نشانی صفحه", { exact: true }).fill("src")
    await closeProps(page)
    await expect(page.getByText("فیلد پنهان «منبع»")).toBeVisible()
    await expect(page.getByText(/ذخیره شد/)).toBeVisible()
    await expectAccessible(page)
    expect(errors.filter((e) => !e.includes("status of 400"))).toEqual([])
  })
})

test.describe("الگو، پیش‌نمایش، نسخه‌ها، خروجی و ورود فرم", () => {
  test("فرم از الگو، پیش‌نمایش با آزمایش ثبت، مقایسه‌ی نسخه‌ها، خروجی و ورود همان فرم", async ({ page }) => {
    test.slow()
    const errors = collectErrors(page)
    await page.goto("/forms/design")
    await page.getByRole("button", { name: "فرم جدید از الگو" }).click()
    await page.getByRole("button", { name: "ساخت فرم از الگوی «صورت‌جلسه»" }).click()
    await expect(page.getByRole("heading", { level: 1, name: "صورت‌جلسه" })).toBeVisible()
    await expect(page.getByRole("button", { name: /انتخاب «مصوبات»/ })).toBeVisible()

    // پیش‌نمایش در قاب: قاعده‌ها و اعتبارسنجی، بی ذخیره
    await page.getByRole("button", { name: "پیش‌نمایش" }).click()
    const frame = page.frameLocator("iframe")
    await frame.getByRole("button", { name: "آزمایش ثبت" }).click()
    await expect(frame.getByRole("alert").filter({ hasText: "لطفاً این موارد" })).toContainText("تکمیل «موضوع جلسه» الزامی است.")
    await frame.getByLabel("موضوع جلسه", { exact: true }).fill("بودجه‌ی ۱۴۰۶")
    await frame.getByRole("button", { name: "آزمایش ثبت" }).click()
    await expect(frame.getByText("همه‌ی فیلدها درست‌اند")).toBeVisible()
    await page.getByRole("button", { name: "موبایل" }).click()
    await expect(page.locator("iframe")).toHaveClass(/w-\[390px\]/)
    await page.keyboard.press("Escape")

    await page.getByRole("button", { name: "انتشار" }).click()
    await expect(page.getByText(/نسخه‌ی ۱ «صورت‌جلسه» منتشر شد/)).toBeVisible()
    await page.getByRole("button", { name: "ویرایش فرم" }).click()
    await expect(page.getByText(/پیش‌نویس نسخه‌ی ۲/)).toBeVisible()
    await page.getByRole("button", { name: /انتخاب «محل جلسه»/ }).click()
    await props(page).getByLabel("برچسب", { exact: true }).fill("مکان")
    await closeProps(page)
    await expect(page.getByText(/ذخیره شد/)).toBeVisible()

    await page.getByRole("button", { name: "نسخه‌ها" }).click()
    const versions = page.getByRole("dialog", { name: "نسخه‌های فرم" })
    await expect(versions.getByRole("list", { name: "نسخه‌ها" }).getByRole("listitem")).toHaveCount(2)
    await expect(versions.getByText("برچسب: «محل جلسه» ← «مکان»")).toBeVisible()
    const download = page.waitForEvent("download")
    await versions.getByRole("link", { name: "خروجی نسخه‌ی ۲" }).click()
    const file = await (await download).path()
    await page.keyboard.press("Escape")

    // ورود همان فایل: فرم تازه با همان تعریف
    await page.goto("/forms/design")
    await page.getByRole("button", { name: "ورود فرم" }).click()
    const dialog = page.getByRole("dialog", { name: "ورود فرم" })
    await dialog.locator("input[type=file]").setInputFiles({ name: "minutes.nikyar-form.json", mimeType: "application/json", buffer: await import("node:fs").then((fs) => fs.readFileSync(file)) })
    await dialog.getByRole("button", { name: "ورود فرم" }).click()
    await expect(page.getByRole("heading", { level: 1, name: "صورت‌جلسه" })).toBeVisible()
    await expect(page.getByRole("button", { name: /انتخاب «مکان»/ })).toBeVisible()
    await expect(page.getByText(/پیش‌نویس نسخه‌ی ۱/)).toBeVisible()
    await expectAccessible(page)
    expect(errors).toEqual([])
  })
})

test.describe("تنظیمات پیشرفته‌ی فرم در طراح", () => {
  test("ویژگی‌های فرم (نشانه‌ی الزامی، متن دکمه، پیام پس از ثبت) و بخش‌های تازه‌ی تنظیمات", async ({ page }, info) => {
    test.slow()
    const errors = collectErrors(page)
    const title = `فرم تنظیمات ${info.project.name} ${Date.now()}`
    await createForm(page, title)
    await addTool(page, "متن یک‌خطی")
    await props(page).getByLabel("الزامی", { exact: true }).click()
    await closeProps(page)

    await page.getByRole("button", { name: /ویژگی‌های فرم/ }).click()
    await props(page).getByRole("combobox", { name: "نشانه‌ی فیلد الزامی" }).click()
    await page.getByRole("option", { name: "نوشته‌ی «(الزامی)»" }).click()
    await props(page).getByLabel("متن دکمه‌ی ثبت", { exact: true }).fill("ارسال درخواست")
    await props(page).getByRole("textbox", { name: "پیام پس از ثبت" }).click()
    await page.keyboard.type("درخواست شما رسید.")
    await closeProps(page)
    await expect(page.getByText("(الزامی)").first()).toBeVisible()
    await expect(page.getByText(/ذخیره شد/)).toBeVisible()

    // تنظیمات: پذیرش، پس از ثبت، حریم
    await page.getByRole("button", { name: "تنظیمات", exact: true }).click()
    const sheet = page.getByRole("dialog", { name: `تنظیمات «${title}»` })
    await sheet.getByLabel("ظرفیت کل", { exact: true }).fill("5")
    await sheet.getByLabel("ویرایش پس از ثبت (ساعت)", { exact: true }).fill("3")
    await sheet.getByRole("combobox", { name: "پس از ثبت" }).click()
    await page.getByRole("option", { name: "رفتن به نشانی" }).click()
    await sheet.getByRole("button", { name: "ذخیره" }).click()
    await expect(sheet.getByText("نشانی پس از ثبت را وارد کنید.").first()).toBeVisible()
    await sheet.getByLabel("نشانی پس از ثبت", { exact: true }).fill("https://nikyar.ir/thanks")
    await sheet.getByLabel("اعلان تأیید به ثبت‌کننده", { exact: true }).click()
    // نشانگر روی دکمه‌ی «ذخیره» (حالت hover) نماند
    await page.mouse.move(0, 0)
    await expectAccessible(page)
    await sheet.getByRole("button", { name: "ذخیره" }).click()
    await expect(page.getByText(`تنظیمات «${title}» ذخیره شد.`)).toBeVisible()

    await page.getByRole("button", { name: "تنظیمات", exact: true }).click()
    await expect(page.getByRole("dialog", { name: `تنظیمات «${title}»` }).getByLabel("ظرفیت کل", { exact: true })).toHaveValue("5")
    expect(errors.filter((e) => !e.includes("status of 400"))).toEqual([])
  })
})

