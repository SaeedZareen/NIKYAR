import { describe, expect, it } from "vitest"
import { ApiError } from "@/lib/api/client"
import { sessionState } from "./session-state"

describe("حالت نشست (بسته‌ی ۱۷: قطع ارتباط پیام دارد، پرت به ورود نه)", () => {
  it("خطای شبکه یا سرور: پیام قطع ارتباط با تلاش دوباره، نه صفحه‌ی ورود", () => {
    expect(sessionState({ isPending: false, data: undefined, error: new ApiError(0, "قطع", "network") })).toBe("offline")
    expect(sessionState({ isPending: false, data: undefined, error: new ApiError(503, "تعمیرات", "maintenance") })).toBe("offline")
  })
  it("بی نشست و بی خطا: ورود (کنترل منفی پایان واقعی نشست)", () => {
    expect(sessionState({ isPending: false, data: null, error: null })).toBe("login")
  })
  it("در حال بررسی و واردشده", () => {
    expect(sessionState({ isPending: true, data: undefined, error: null })).toBe("loading")
    expect(sessionState({ isPending: false, data: { username: "admin" }, error: null })).toBe("ready")
  })
})
