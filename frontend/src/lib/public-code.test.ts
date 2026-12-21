import { describe, expect, it } from "vitest"
import { formatTrackingCode } from "./public-code"

describe("public tracking code input", () => {
  it("groups typed code in fours and uppercases", () => {
    expect(formatTrackingCode("abcd1234efgh5678jkmn")).toBe("ABCD-1234-EFGH-5678-JKMN")
    expect(formatTrackingCode("abcd-1234 efgh")).toBe("ABCD-1234-EFGH")
    expect(formatTrackingCode("")).toBe("")
  })

  it("drops extra characters beyond twenty", () => {
    expect(formatTrackingCode("ABCD1234EFGH5678JKMNEXTRA")).toBe("ABCD-1234-EFGH-5678-JKMN")
  })
})
