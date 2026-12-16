import { describe, expect, it } from "vitest"
import { calculatedValue, type FieldDef } from "./definition"

const total = { id: "total", type: "calculated", label: "جمع کل" } as FieldDef

describe("calculatedValue (print total, fix package 7)", () => {
  it("falls back to the server-stored value when there are no live rules (print page)", () => {
    expect(calculatedValue(total, { total: 220_000_000 })).toBe(220_000_000)
  })
  it("prefers the live rule result while filling the form", () => {
    expect(calculatedValue(total, { total: 1 }, { total: 2 })).toBe(2)
  })
  it("is empty when neither live nor stored value exists", () => {
    expect(calculatedValue(total, {})).toBeUndefined()
    expect(calculatedValue(total, { total: "220" })).toBeUndefined()
  })
})
