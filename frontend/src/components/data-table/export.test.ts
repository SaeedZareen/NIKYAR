import { describe, expect, it } from "vitest"
import { csvCell, csvFileName } from "./export"

describe("csvCell", () => {
  it("متن فرمول‌مانند را بی‌اثر می‌کند", () => {
    expect(csvCell("=1+1")).toBe("'=1+1")
    expect(csvCell("@SUM(A1)")).toBe("'@SUM(A1)")
    expect(csvCell("-cmd")).toBe("'-cmd")
  })
  it("عدد منفی، متن عادی و نقل‌قول را دست نمی‌زند جز قاعده‌ی CSV", () => {
    expect(csvCell("-12.5")).toBe("-12.5")
    expect(csvCell("سارا")).toBe("سارا")
    expect(csvCell('a,"b"')).toBe('"a,""b"""')
    expect(csvCell(null)).toBe("")
  })
})

describe("csvFileName (بسته‌ی ۱۷)", () => {
  const now = new Date(2026, 11, 18, 15, 30)
  it("نام فارسی را به نام لاتین تاریخ‌دار تبدیل می‌کند تا مرورگر «download» ندهد", () => {
    expect(csvFileName("کاربران", now)).toBe("nikyar-export-20261218-1530.csv")
    expect(csvFileName("گزارش/ثبت‌ها", now)).toBe("nikyar-export-20261218-1530.csv")
    expect(csvFileName("فرم‌ها.csv", now)).toBe("nikyar-export-20261218-1530.csv")
  })
  it("بخش لاتین عنوان می‌ماند و نام خالی بی‌نام نمی‌ماند", () => {
    expect(csvFileName("گزارش laptop 123", now)).toBe("laptop-123-20261218-1530.csv")
    expect(csvFileName("  ", now)).toBe("nikyar-export-20261218-1530.csv")
    expect(csvFileName("", now)).toBe("nikyar-export-20261218-1530.csv")
  })
})
