import { describe, expect, it } from "vitest"
import vectors from "../../../../shared/vectors/form-validation.json"
import { toPayload, type FormDefinition } from "./definition"
import { validate, type JsonSchema } from "./validate"

// همان نمونه‌هایی که آزمون سرور با موتور واقعی می‌سازد (backend/tests/form_vectors.py)؛ مرورگر و سرور باید یک خطا بدهند.
describe("form validation parity with the server", () => {
  const definition = vectors.definition as FormDefinition
  for (const c of vectors.cases) {
    it(c.name, () => {
      const payload = toPayload(definition, c.data as Record<string, unknown>)
      const schema = (c.partial ? vectors.draft_schema : vectors.schema) as JsonSchema
      expect(validate(schema, payload)).toEqual(c.errors)
      if (c.cleaned) expect(payload).toEqual(c.cleaned)
    })
  }
})

// بسته‌ی اصلاحی ۱: اعتبارسنج نباید در زمان اجرا تابع بسازد؛ زیر CSP تولید
// (script-src 'self' بدون unsafe-eval) کامپایل طرح بی‌صدا می‌مرد و ثبت و تأیید از کار می‌افتاد.
describe("validator under production CSP (no eval)", () => {
  const schema = {
    type: "object",
    properties: {
      subject: {
        type: "string",
        minLength: 3,
        "x-messages": { required: "تکمیل «موضوع» الزامی است.", invalid: "مقدار «موضوع» معتبر نیست.", minLength: "«موضوع» دست‌کم ۳ نویسه باشد." },
      },
      kind: {
        anyOf: [
          { type: "string", enum: ["a", "b"] },
          { type: "object", properties: { other: { type: "string", minLength: 1, maxLength: 200 } }, required: ["other"], additionalProperties: false },
        ],
        "x-messages": { required: "تکمیل «نوع» الزامی است.", invalid: "مقدار «نوع» معتبر نیست." },
      },
      agree: { type: "boolean", const: true, "x-messages": { required: "تکمیل «پذیرش» الزامی است.", invalid: "پذیرش لازم است." } },
    },
    required: ["subject", "kind", "agree"],
    additionalProperties: false,
  } as unknown as JsonSchema

  it("با بسته بودن سازنده‌ی Function هم همان خطاهای فارسی را می‌دهد", () => {
    const original = globalThis.Function
    // شبیه‌سازی CSP: هر ساخت تابع در زمان اجرا EvalError می‌دهد.
    globalThis.Function = (() => {
      throw new EvalError("unsafe-eval is not an allowed source of script")
    }) as unknown as FunctionConstructor
    try {
      expect(validate(schema, {})).toEqual({
        subject: "تکمیل «موضوع» الزامی است.",
        kind: "تکمیل «نوع» الزامی است.",
        agree: "تکمیل «پذیرش» الزامی است.",
      })
      expect(validate(schema, { subject: "اب", kind: "z", agree: false })).toEqual({
        subject: "«موضوع» دست‌کم ۳ نویسه باشد.",
        kind: "مقدار «نوع» معتبر نیست.",
        agree: "پذیرش لازم است.",
      })
      expect(validate(schema, { subject: "خرید صندلی", kind: { other: "سایر" }, agree: true })).toEqual({})
    } finally {
      globalThis.Function = original
    }
  })
})
