import { describe, expect, it } from "vitest"
import { allowedSummary } from "./files"

type Types = Parameters<typeof allowedSummary>[0]
const types = (labels: string[]): Types =>
  labels.map((label, i) => ({ extension: `x${i}`, label, allowed: true, is_image: false })) as unknown as Types

describe("خلاصه‌ی قالب‌های پیوست (بسته‌ی ۱۷)", () => {
  it("فهرست بلند در موبایل سه خط شلوغ نمی‌شود: چند قالب و شمار بقیه", () => {
    const summary = allowedSummary(types(["PDF", "تصویر JPG", "تصویر PNG", "Word", "Excel", "ZIP", "صدا MP3"]))
    expect(summary).toContain("PDF")
    expect(summary).toContain("۳ نوع دیگر")
    expect(summary).not.toContain("ZIP")
  })
  it("فهرست کوتاه کامل می‌آید (کنترل منفی)", () => {
    expect(allowedSummary(types(["PDF", "تصویر JPG"]))).toBe("PDF، تصویر JPG")
  })
})

