// اعتبارسنجی داده‌ی فرم در مرورگر با همان JSON Schema سرور (پیش‌نویس 2020-12).
// پیام‌ها از x-messages همان طرح خوانده می‌شوند؛ پس متن خطاها فقط در سرور نوشته شده است.
// اعتبارسنج مفسری است و در زمان اجرا تابع نمی‌سازد (eval ندارد) تا زیر CSP تولید
// (script-src 'self' بدون unsafe-eval) هم کار کند؛ کامپایل زمان‌اجرای طرح آنجا بی‌صدا می‌مرد.
import type { FieldErrors, Resolver } from "react-hook-form"
import { toFaDigits } from "@/lib/format"
import { parseJalali } from "@/lib/jalali"
import {
  isValidCardNumber,
  isValidEmail,
  isValidIban,
  isValidLegalNationalId,
  isValidMobile,
  isValidNationalId,
  isValidPhone,
  isValidPostalCode,
} from "@/lib/validators"
import { screenKey, toPayload, type FormDefinition, type FormValues } from "./definition"
import { applyRules, formRuleErrors } from "./rules"

export type JsonSchema = Record<string, unknown>

type SchemaNode = {
  type?: string | string[]
  format?: string
  pattern?: string
  minLength?: number
  maxLength?: number
  minimum?: number
  maximum?: number
  minItems?: number
  maxItems?: number
  uniqueItems?: boolean
  enum?: unknown[]
  const?: unknown
  anyOf?: SchemaNode[]
  allOf?: SchemaNode[]
  oneOf?: SchemaNode[]
  not?: SchemaNode
  properties?: Record<string, SchemaNode>
  required?: string[]
  additionalProperties?: boolean | SchemaNode
  items?: SchemaNode
  "x-nikyar-type"?: string
  "x-messages"?: Record<string, string>
  /** نام هر مورد گروه تکرارشونده («ردیف»، «فرد»…) برای پیام خانه‌ها */
  "x-item-label"?: string
}

const isJalaliDate = (v: string) => /^\d{4}\/\d{2}\/\d{2}$/.test(v) && parseJalali(v) !== undefined

// سرور فقط شکل یکسان‌شده (رقم لاتین) را می‌پذیرد؛ پس اینجا هم شکل دیگر نادرست است.
const canonical = (check: (v: string) => boolean) => (value: string) => /^\d+$/.test(value) && check(value)
const FORMATS: Record<string, (value: string) => boolean> = {
  "jalali-date": isJalaliDate,
  "jalali-datetime": (v) => v.length === 16 && v[10] === " " && isJalaliDate(v.slice(0, 10)) && /^([01]\d|2[0-3]):[0-5]\d$/.test(v.slice(11)),
  uuid: (v) => /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(v),
  email: isValidEmail,
  "ir-national-code": canonical(isValidNationalId),
  "ir-legal-national-id": canonical(isValidLegalNationalId),
  "ir-mobile": (v) => /^09\d{9}$/.test(v) && isValidMobile(v),
  "ir-phone": canonical(isValidPhone),
  "ir-postal-code": canonical(isValidPostalCode),
  "ir-iban": (v) => /^IR\d{24}$/.test(v) && isValidIban(v),
  "ir-card-number": canonical(isValidCardNumber),
}

type SchemaError = { path: string[]; keyword: string }

const isObject = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v)

function typeMatches(type: string, value: unknown): boolean {
  switch (type) {
    case "string":
      return typeof value === "string"
    case "number":
      return typeof value === "number" && Number.isFinite(value)
    case "integer":
      return typeof value === "number" && Number.isInteger(value)
    case "boolean":
      return typeof value === "boolean"
    case "array":
      return Array.isArray(value)
    case "object":
      return isObject(value)
    case "null":
      return value === null
    default:
      return true
  }
}

const deepEqual = (a: unknown, b: unknown): boolean => JSON.stringify(a) === JSON.stringify(b)

/**
 * خطاهای یک مقدار در برابر یک گره‌ی طرح؛ همان کلیدواژه‌هایی که موتور سرور تولید می‌کند
 * (type، format، pattern، طول، بازه، شمار و یکتایی موردها، enum/const، anyOf و شیء/فهرست).
 * کلیدواژه فقط روی نوع خودش اعمال می‌شود، مثل JSON Schema و اعتبارسنج سرور.
 */
function collect(node: SchemaNode, value: unknown, path: string[], errors: SchemaError[]): void {
  if (node.type !== undefined) {
    const types = Array.isArray(node.type) ? node.type : [node.type]
    if (!types.some((t) => typeMatches(t, value))) errors.push({ path, keyword: "type" })
  }
  if ("const" in node && !deepEqual(value, node.const)) errors.push({ path, keyword: "const" })
  if (node.enum !== undefined && !node.enum.some((option) => deepEqual(value, option))) errors.push({ path, keyword: "enum" })

  if (typeof value === "string") {
    const length = [...value].length
    if (node.minLength !== undefined && length < node.minLength) errors.push({ path, keyword: "minLength" })
    if (node.maxLength !== undefined && length > node.maxLength) errors.push({ path, keyword: "maxLength" })
    if (node.pattern !== undefined) {
      let matches = false
      try {
        matches = new RegExp(node.pattern).test(value)
      } catch {
        matches = false
      }
      if (!matches) errors.push({ path, keyword: "pattern" })
    }
    const format = node.format !== undefined ? FORMATS[node.format] : undefined
    if (format && !format(value)) errors.push({ path, keyword: "format" })
  }

  if (typeof value === "number") {
    if (node.minimum !== undefined && value < node.minimum) errors.push({ path, keyword: "minimum" })
    if (node.maximum !== undefined && value > node.maximum) errors.push({ path, keyword: "maximum" })
  }

  if (Array.isArray(value)) {
    if (node.minItems !== undefined && value.length < node.minItems) errors.push({ path, keyword: "minItems" })
    if (node.maxItems !== undefined && value.length > node.maxItems) errors.push({ path, keyword: "maxItems" })
    if (node.uniqueItems && new Set(value.map((item) => JSON.stringify(item))).size !== value.length)
      errors.push({ path, keyword: "uniqueItems" })
    if (node.items) value.forEach((item, i) => collect(node.items as SchemaNode, item, [...path, String(i)], errors))
  }

  if (isObject(value)) {
    for (const name of node.required ?? [])
      if (!(name in value)) errors.push({ path: [...path, name], keyword: "required" })
    for (const [name, child] of Object.entries(node.properties ?? {}))
      if (name in value) collect(child, value[name], [...path, name], errors)
    if (node.additionalProperties === false) {
      const known = new Set(Object.keys(node.properties ?? {}))
      for (const name of Object.keys(value)) if (!known.has(name)) errors.push({ path, keyword: "additionalProperties" })
    } else if (isObject(node.additionalProperties)) {
      const known = new Set(Object.keys(node.properties ?? {}))
      for (const [name, item] of Object.entries(value))
        if (!known.has(name)) collect(node.additionalProperties as SchemaNode, item, [...path, name], errors)
    }
  }

  if (node.anyOf && !node.anyOf.some((sub) => passes(sub, value))) errors.push({ path, keyword: "anyOf" })
  if (node.oneOf && node.oneOf.filter((sub) => passes(sub, value)).length !== 1) errors.push({ path, keyword: "oneOf" })
  if (node.allOf) for (const sub of node.allOf) collect(sub, value, path, errors)
  if (node.not && passes(node.not, value)) errors.push({ path, keyword: "not" })
}

function passes(node: SchemaNode, value: unknown): boolean {
  const errors: SchemaError[] = []
  collect(node, value, [], errors)
  return errors.length === 0
}

function message(node: SchemaNode, keyword: string): string {
  const messages = node["x-messages"] ?? {}
  return messages[keyword] ?? messages.invalid ?? "مقدار معتبر نیست."
}

/**
 * خطاهای داده با کلید شناسه‌ی فیلد (یا «جدول.ردیف.ستون» برای خانه‌های جدول)؛ برای هر کلید فقط نخستین پیام.
 * هم‌ارز engine.validate_data سرور برای بررسی‌هایی که در مرورگر ممکن است.
 */
export function validate(schema: JsonSchema, payload: Record<string, unknown>): Record<string, string> {
  const found: SchemaError[] = []
  collect(schema as SchemaNode, payload, [], found)
  const root = schema as SchemaNode
  const errors: Record<string, string> = {}
  for (const err of found) {
    const [id, row, column] = err.path
    const node = root.properties?.[id]
    if (!node) continue
    let key = id
    let text = message(node, err.keyword)
    const columnNode = column !== undefined ? node.items?.properties?.[column] : undefined
    if (node["x-nikyar-type"] === "table" && columnNode) {
      key = `${id}.${row}.${column}`
      text = `${node["x-item-label"] || "ردیف"} ${toFaDigits(Number(row) + 1)}: ${message(columnNode, err.keyword)}`
    }
    errors[key] ??= text
  }
  return errors
}
/** نوع‌هایی که مقدارشان را سرور می‌گذارد (امضا، ثبت‌کننده، محاسبه‌ای). */
const SERVER_TYPES = new Set(["signature", "submitter", "calculated"])

/**
 * سنجش کامل مثل engine.validate_data سرور: قاعده‌ها (پنهان، الزامی شرطی، محاسبه)، طرح JSON، الزامی‌های شرطی و
 * سپس قاعده‌های بین فیلدها. کلید «__form__» پیام کلی است.
 */
export function validateForm(definition: FormDefinition, schema: JsonSchema, payload: Record<string, unknown>, partial: boolean): Record<string, string> {
  const { values, state } = applyRules(definition, payload)
  const errors = validate(schema, values)
  const root = schema as SchemaNode
  if (!partial)
    for (const f of definition.sections.flatMap((s) => s.fields)) {
      if (SERVER_TYPES.has(f.type) || state.hidden.has(f.id) || f.id in values) continue
      const node = root.properties?.[f.id]
      if ((f.required || state.required.has(f.id)) && node) errors[f.id] ??= message(node, "required")
    }
  if (!partial && Object.keys(errors).length === 0) Object.assign(errors, formRuleErrors(definition, values, state.hidden))
  return errors
}

/** حل‌کننده‌ی react-hook-form: داده‌ی ارسالی را مثل سرور می‌سنجد و خطاها را روی فیلدها می‌نشاند. */
export function formResolver(definition: FormDefinition, schema: JsonSchema): Resolver<FormValues> {
  return async (values) => {
    const { __form__: general, ...errors } = validateForm(definition, schema, toPayload(definition, values), false)
    if (general) errors["root.server"] = general
    if (Object.keys(errors).length === 0) return { values, errors: {} }
    const nested: Record<string, unknown> = {}
    for (const [key, message] of Object.entries(errors)) {
      const parts = screenKey(definition, values, key).split(".")
      let node = nested
      for (const part of parts.slice(0, -1)) node = (node[part] ??= {}) as Record<string, unknown>
      // خطای کل گروه کنار خطای خانه‌هایش می‌نشیند (هر دو در یک شیء)
      const last = parts[parts.length - 1]
      node[last] = { ...(node[last] as object | undefined), type: "validate", message }
    }
    return { values: {}, errors: nested as FieldErrors<FormValues> }
  }
}
