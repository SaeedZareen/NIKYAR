import { describe, expect, it } from "vitest"
import { formatFileSize, formatMoney, formatNumber, toEnDigits, toFaDigits } from "@/lib/format"
import { formatDate, parseJalali, toJalaliString } from "@/lib/jalali"
import {
  isValidCardNumber,
  isValidEmail,
  isValidIban,
  isValidLegalNationalId,
  isValidMobile,
  isValidNationalId,
  isValidPhone,
  isValidPostalCode,
  normalizeMobile,
  schemas,
} from "@/lib/validators"
import vectors from "../../../shared/vectors/ir-identifiers.json"

describe("format", () => {
  it("converts digits both ways", () => {
    expect(toFaDigits("1405/08/14")).toBe("۱۴۰۵/۰۸/۱۴")
    expect(toEnDigits("۰۹۱۲٣٤٥")).toBe("0912345")
  })
  it("formats numbers and money in Persian", () => {
    expect(formatNumber(12450000)).toBe("۱۲٬۴۵۰٬۰۰۰")
    expect(formatMoney(1500)).toBe("۱٬۵۰۰ تومان")
    expect(formatNumber(null)).toBe("—")
    expect(formatFileSize(850)).toBe("۸۵۰ بایت")
    expect(formatFileSize(2.5 * 1024 * 1024)).toBe("۲٫۵ مگابایت")
    expect(formatFileSize(12 * 1024)).toBe("۱۲ کیلوبایت")
  })
  it("round-trips Jalali API dates", () => {
    const d = parseJalali("1405/08/14")
    expect(d).toBeInstanceOf(Date)
    expect(toJalaliString(d)).toBe("1405/08/14")
    expect(parseJalali("1405/13/40")).toBeUndefined()
    expect(formatDate("1405/08/14")).toBe("۱۴۰۵/۰۸/۱۴")
    expect(formatDate("1405/08/14", "long")).toBe("۱۴ آبان ۱۴۰۵")
  })
})

describe("validators", () => {
  it("legal national id and phone", () => {
    expect(isValidLegalNationalId("10100387221")).toBe(true)
    expect(isValidLegalNationalId("۱۰۱۰۰۳۸۷۲۲۱")).toBe(true)
    expect(isValidLegalNationalId("10100387222")).toBe(false)
    expect(isValidLegalNationalId("10100000001")).toBe(false)
    expect(isValidPhone("021-88000000")).toBe(true)
    expect(isValidPhone("88000000")).toBe(false)
  })
  it("national id", () => {
    expect(isValidNationalId("0084575948")).toBe(true)
    expect(isValidNationalId("۰۰۸۴۵۷۵۹۴۸")).toBe(true)
    expect(isValidNationalId("0084575949")).toBe(false)
    expect(isValidNationalId("1111111111")).toBe(false)
  })
  it("mobile", () => {
    expect(isValidMobile("09121234567")).toBe(true)
    expect(normalizeMobile("+98 912 123 4567")).toBe("09121234567")
    expect(isValidMobile("0912123456")).toBe(false)
  })
  it("postal code, card, iban", () => {
    expect(isValidPostalCode("1234567890")).toBe(true)
    expect(isValidCardNumber("6037-9975-9942-1781")).toBe(false)
    expect(isValidCardNumber("6219861034529007")).toBe(true)
    expect(isValidIban("IR062960000000100324200001")).toBe(true)
    expect(isValidIban("IR062960000000100324200002")).toBe(false)
  })
  it("jalali date schema accepts empty or real dates", () => {
    expect(schemas.jalaliDate.safeParse("").success).toBe(true)
    expect(schemas.jalaliDate.safeParse("1405/08/14").success).toBe(true)
    expect(schemas.jalaliDate.safeParse("1405/13/40").success).toBe(false)
    expect(schemas.jalaliDate.safeParse("1405/08").success).toBe(false)
    // اسفند کبیسه (۱۴۰۳) ۳۰ روزه و سال عادی (۱۴۰۴) ۲۹ روزه است
    expect(schemas.jalaliDate.safeParse("1403/12/30").success).toBe(true)
    expect(schemas.jalaliDate.safeParse("1404/12/30").success).toBe(false)
  })
  it("schemas normalize and report Persian messages", () => {
    expect(schemas.mobile.parse("۰۹۱۲ ۱۲۳ ۴۵۶۷")).toBe("09121234567")
    const r = schemas.nationalId.safeParse("123")
    expect(r.success).toBe(false)
    expect(r.error?.issues[0].message).toContain("کد ملی")
  })
})

describe("shared identifier vectors (same file as the server tests)", () => {
  const checks: Record<string, (value: string) => boolean> = {
    national_code: isValidNationalId,
    legal_national_id: isValidLegalNationalId,
    mobile: isValidMobile,
    phone: isValidPhone,
    postal_code: isValidPostalCode,
    card_number: isValidCardNumber,
    iban: isValidIban,
    email: isValidEmail,
  }
  for (const [kind, check] of Object.entries(checks)) {
    const { valid, invalid } = vectors[kind as keyof typeof checks & keyof typeof vectors] as { valid: string[]; invalid: string[] }
    it(kind, () => {
      for (const value of valid) expect(check(value), value).toBe(true)
      for (const value of invalid) expect(check(value), value).toBe(false)
    })
  }
})
