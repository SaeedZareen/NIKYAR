import { describe, expect, it } from "vitest"
import type { FieldDef } from "./definition"
import { fieldText, type Names } from "./value-text"

const NO_NAMES: Names = { users: new Map(), units: new Map(), positions: new Map(), lookups: new Map(), records: new Map() }
const text = (props?: Record<string, unknown>): FieldDef => ({ id: "f", type: "text", label: "فیلد", props })

describe("ارقام مقدار متنی در نمایش و چاپ (بسته‌ی ۱۷)", () => {
  it("کد پرسنلی و مانده‌ی عددی با ارقام فارسی دیده می‌شوند", () => {
    expect(fieldText(text(), "00003", NO_NAMES)).toBe("۰۰۰۰۳")
    expect(fieldText(text(), "35", NO_NAMES)).toBe("۳۵")
  })
  it("متن لاتین و متن آمیخته دست نمی‌خورد (کنترل منفی)", () => {
    expect(fieldText(text({ script: "latin" }), "ABC-123", NO_NAMES)).toBe("ABC-123")
    expect(fieldText(text(), "گز-001", NO_NAMES)).toBe("گز-001")
    expect(fieldText(text(), "شرح 12 مورد", NO_NAMES)).toBe("شرح 12 مورد")
  })
})
