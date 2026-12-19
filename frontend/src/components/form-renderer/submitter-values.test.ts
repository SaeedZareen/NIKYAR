import { describe, expect, it } from "vitest"
import { submitterDisplayValues } from "./submitter-values"

// بسته‌ی ۱۳: در کارتابل مدیر، «مشخصات کارمند» باید مقدار ذخیره‌شده‌ی درخواست‌دهنده باشد،
// نه مشخصات کاربر جاری (مدیر)؛ فقط هنگام پر کردن فرم (هنوز مقداری ذخیره نشده) کاربر جاری دیده می‌شود.
describe("submitterDisplayValues", () => {
  const items = ["name", "unit", "position"]
  const manager = { name: "محمد حسینی", unit: "امور مالی", position: "مدیر مالی" }
  const stored = { name: "زهرا موسوی", unit: "منابع انسانی", position: "کارشناس" }

  it("shows the stored requester, not the current user, when a value was saved", () => {
    expect(submitterDisplayValues(items, stored, manager)).toEqual(stored)
  })

  it("never fills a missing stored item from the current user", () => {
    expect(submitterDisplayValues(items, { name: "زهرا موسوی" }, manager)).toEqual({
      name: "زهرا موسوی",
      unit: undefined,
      position: undefined,
    })
  })

  it("shows the current user while filling (nothing stored yet)", () => {
    expect(submitterDisplayValues(items, undefined, manager)).toEqual(manager)
    expect(submitterDisplayValues(items, {}, manager)).toEqual(manager)
  })
})
