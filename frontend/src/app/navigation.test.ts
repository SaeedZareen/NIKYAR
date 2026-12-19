import { describe, expect, it } from "vitest"
import { activeUrl, quickAccess, visibleNavigation } from "./navigation"

describe("مورد فعال منو", () => {
  it("دقیق‌ترین پیوند، نه هر پیشوند", () => {
    expect(activeUrl("/forms/design")).toBe("/forms/design")
    expect(activeUrl("/forms/design/12")).toBe("/forms/design")
    expect(activeUrl("/forms")).toBe("/forms")
    expect(activeUrl("/forms/12/fill")).toBe("/forms")
    expect(activeUrl("/")).toBe("/")
    expect(activeUrl("/formsx")).toBeUndefined()
    expect(activeUrl("/admin/users")).toBe("/admin/users")
  })
})

describe("دسترسی سریع پیشخوان (بسته‌ی ۱۷)", () => {
  const admin = { is_superuser: true, forms_viewer: true, workflow_manager: true, flags: { hr_viewer: true, hr_self: true } }
  it("تکرار کامل منو نیست: حداکثر ۹ کاشی با اولویت کار روزانه و بدون کیت رابط کاربری", () => {
    const tiles = quickAccess(admin, () => true)
    expect(tiles.length).toBeLessThanOrEqual(9)
    expect(tiles[0].url).toBe("/tasks")
    expect(tiles.map((t) => t.url)).toContain("/requests/new")
    expect(tiles.some((t) => t.url.startsWith("/ui-kit"))).toBe(false)
    expect(visibleNavigation(admin, () => true).flatMap((g) => g.items).length).toBeGreaterThan(20)
  })
  it("کارمند کم‌بخش همه‌ی بخش‌هایش را می‌بیند (کنترل منفی)", () => {
    const employee = { is_superuser: false, forms_viewer: false, workflow_manager: false, flags: {} }
    const tiles = quickAccess(employee, () => false)
    expect(tiles.map((t) => t.url)).toEqual(expect.arrayContaining(["/tasks", "/requests/new", "/requests", "/forms", "/account"]))
  })
  it("واژه‌ها یکدست‌اند: گروه «پیکربندی» و کلیدواژه‌ی «داشبورد» نیست", () => {
    const groups = visibleNavigation(admin, () => true)
    expect(groups.map((g) => g.title)).not.toContain("پیکربندی")
    expect(groups.flatMap((g) => g.items).find((i) => i.url === "/")?.keywords ?? "").not.toContain("داشبورد")
  })
})
