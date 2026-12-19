import { describe, expect, it } from "vitest"
import { closeOtherTabs, MAX_TABS, upsertTab, type PageTab } from "./page-tabs-logic"

const tab = (n: number): PageTab => ({ key: `/p${n}`, path: `/p${n}`, title: `صفحه‌ی ${n}` })

describe("زبانه‌های صفحه‌های باز (بسته‌ی ۱۷)", () => {
  it("سقف دارد و قدیمی‌ترین زبانه کنار می‌رود", () => {
    let tabs: PageTab[] = []
    for (let n = 1; n <= MAX_TABS + 3; n++) tabs = upsertTab(tabs, `/p${n}`, `/p${n}`, `صفحه‌ی ${n}`)
    expect(tabs).toHaveLength(MAX_TABS)
    expect(MAX_TABS).toBeLessThanOrEqual(8)
    expect(tabs[0].key).toBe(`/p${4}`)
    expect(tabs.at(-1)?.key).toBe(`/p${MAX_TABS + 3}`)
  })
  it("بستن بقیه فقط زبانه‌ی جاری را نگه می‌دارد", () => {
    expect(closeOtherTabs([tab(1), tab(2), tab(3)], "/p2")).toEqual([tab(2)])
  })
  it("به‌روزرسانی همان زبانه تکراری نمی‌سازد (کنترل منفی)", () => {
    const tabs = upsertTab([tab(1)], "/p1", "/p1?q=x", "عنوان تازه")
    expect(tabs).toEqual([{ key: "/p1", path: "/p1?q=x", title: "عنوان تازه" }])
  })
})
