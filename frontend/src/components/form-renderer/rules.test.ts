import { describe, expect, it } from "vitest"
import vectors from "../../../../shared/vectors/form-rules.json"
import type { FormDefinition } from "./definition"
import { applyRules, formRuleErrors } from "./rules"
import { validateForm, type JsonSchema } from "./validate"

// همان نمونه‌هایی که موتور سرور ساخته (backend/tests/form_vectors.py)؛ قاعده‌ها در مرورگر و سرور یکسان اجرا می‌شوند.
describe("form rules parity with the server", () => {
  const definition = vectors.definition as unknown as FormDefinition
  for (const c of vectors.cases) {
    it(c.name, () => {
      const { state } = applyRules(definition, c.data)
      expect([...state.hidden].sort()).toEqual(c.hidden)
      expect([...state.required].sort()).toEqual(c.required)
      expect([...state.readonly].sort()).toEqual(c.readonly)
      expect(state.calculated).toEqual(c.calculated)
      const schema = (c.partial ? vectors.draft_schema : vectors.schema) as JsonSchema
      expect(validateForm(definition, schema, c.data, c.partial)).toEqual(c.errors)
    })
  }
})

// بسته‌ی اصلاحی ۴-ز: قاعده‌ی «خرید بزرگ ← کد بودجه الزامی» با فیلد خالی هم باید خطا بدهد.
describe("cross-field rule with an empty referenced field", () => {
  const definition = {
    sections: [
      {
        id: "s",
        fields: [
          { id: "amount", type: "amount", label: "مبلغ", required: true },
          { id: "budget_code", type: "text", label: "کد بودجه" },
        ],
      },
    ],
    rules: [
      {
        id: "big_needs_budget",
        condition: { or: [{ "<=": [{ var: "amount" }, 100_000_000] }, { "!!": { var: "budget_code" } }] },
        message: "برای خرید بالای ۱۰۰ میلیون کد بودجه الزامی است.",
        field: "budget_code",
      },
    ],
  } as unknown as FormDefinition

  it("fires when the budget code is empty", () => {
    expect(formRuleErrors(definition, { amount: 220_000_000 }, new Set())).toEqual({
      budget_code: "برای خرید بالای ۱۰۰ میلیون کد بودجه الزامی است.",
    })
  })

  it("passes with a code or a small amount", () => {
    expect(formRuleErrors(definition, { amount: 220_000_000, budget_code: "B-1" }, new Set())).toEqual({})
    expect(formRuleErrors(definition, { amount: 50_000_000 }, new Set())).toEqual({})
  })
})
