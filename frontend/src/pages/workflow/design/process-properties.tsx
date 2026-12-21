import * as React from "react"
import { useQuery } from "@tanstack/react-query"
import { Plus, Trash2 } from "lucide-react"
import { useRoleOptions } from "@/app/forms"
import { isDisplay, itemsOf, type FieldDef, type FormDefinition } from "@/components/form-renderer/definition"
import { usePositionNames, useUnitOptions, useUserNames } from "@/components/form-renderer/org-options"
import { InfoTip } from "@/components/info-tip"
import { SearchPicker } from "@/components/search-picker"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Field, FieldError, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { Textarea } from "@/components/ui/textarea"
import { UserPicker } from "@/components/user-picker"
import { ConditionEditor } from "@/pages/forms/design/rule-editors"
import { decisionsBefore, DEFAULT_DECISIONS, infoOf, setCondition, setDefault, setName, setProps, setWait, userTasks } from "./bpmn-props"
import { api, unwrap, type Schemas } from "@/lib/api/client"
import { onlyDigits } from "@/lib/format"
import { conditionPython } from "./condition-python"

type Any = any // eslint-disable-line @typescript-eslint/no-explicit-any
type Decision = { value: string; label: string; comment?: "required" | "optional" }
type Rule = { type: string; [key: string]: unknown }
type ActionType = Schemas["ActionType"]
/** پارامتر ویرایشگر عمومی اقدام ماژول (core.kernel.registry.WorkflowAction.params). */
type ActionParam = { name: string; label: string; type: "choice" | "field"; options?: Record<string, string>; field_types?: string[]; required?: boolean; when?: Record<string, string[]> }

const ASSIGNEES: Record<string, string> = {
  requester: "خود درخواست‌دهنده",
  requester_manager: "مدیر مستقیم درخواست‌دهنده",
  actor_manager: "مدیر مستقیم انجام‌دهنده‌ی یک مرحله‌ی قبلی",
  unit_manager: "مدیر یک واحد",
  position: "صاحب یک سمت",
  role: "دارندگان یک نقش",
  role_slot: "نقش تعیین‌شده در تنظیمات",
  user: "کاربر مشخص",
  field: "کاربر انتخاب‌شده در فرم",
}
const ACCESS = { hidden: "پنهان", readonly: "فقط‌خواندنی", edit: "قابل ویرایش", required: "الزامی" } as const
const TYPE_TITLES: Record<string, string> = {
  "bpmn:StartEvent": "رویداد شروع",
  "bpmn:EndEvent": "رویداد پایان",
  "bpmn:UserTask": "کار کاربری",
  "bpmn:ServiceTask": "اقدام خودکار",
  "bpmn:ExclusiveGateway": "دروازه‌ی شرطی",
  "bpmn:ParallelGateway": "دروازه‌ی موازی",
  "bpmn:SequenceFlow": "مسیر",
  "bpmn:IntermediateCatchEvent": "مرحله‌ی زمان‌بندی",
}
/** فیلدهای ساده‌ای که «تنظیم مقدار فیلد» می‌پذیرد (هم‌سو با SETTABLE در core/workflow/actions.py). */
const SETTABLE = new Set(["text", "textarea", "number", "amount", "date", "boolean", "choice", "lookup", "hidden"])

type Props = {
  modeler: Any
  id: string | null
  definition: FormDefinition
  actions: ActionType[]
  problem?: string
}

/** پانل ویژگی‌های عنصر انتخاب‌شده‌ی بوم؛ هر تغییر یک فرمان bpmn-js است (واگرد و ذخیره‌ی خودکار). */
export function ElementProperties({ modeler, id, definition, actions, problem }: Props) {
  const element = id ? modeler.get("elementRegistry").get(id) : null
  if (!element || element.type === "bpmn:Process" || element.type === "label") {
    return <p className="text-xs text-muted-foreground">روی یک مرحله، دروازه یا مسیر بزنید تا ویژگی‌هایش این‌جا بیاید.</p>
  }
  const info = infoOf(element)
  const write = (patch: Record<string, unknown>) => setProps(modeler, element, patch)
  const fields = definition.sections.flatMap((s) => s.fields).filter((f) => !isDisplay(f))
  return (
    <div className="flex flex-col gap-3" key={info.id}>
      <p className="text-xs font-semibold">{TYPE_TITLES[info.type] ?? "عنصر"}</p>
      {problem && (
        <p role="alert" className="rounded-md border border-destructive/40 bg-destructive/5 p-2 text-xs text-destructive">
          {problem}
        </p>
      )}
      <Row id={`${info.id}-name`} label="عنوان">
        <CommitInput id={`${info.id}-name`} value={info.name} onCommit={(v) => setName(modeler, element, v.trim())} />
      </Row>
      {info.type === "bpmn:UserTask" && (
        <>
          <Row id={`${info.id}-assignee`} label="گیرنده" help="چه کسی این مرحله را انجام می‌دهد؛ از ساختار سازمانی حساب می‌شود. اگر به کسی نرسد، کار به مدیران فرایند می‌رسد.">
            <AssigneeEditor id={`${info.id}-assignee`} value={info.props.assignee as Rule | undefined} onChange={(assignee) => write({ assignee })} fields={fields} tasks={userTasks(modeler).filter((t) => t.id !== info.id)} />
          </Row>
          <Row
            id={`${info.id}-completion`}
            label="تصمیم با"
            help="وقتی کار به چند نفر می‌رسد (مثلاً دارندگان یک نقش): «یکی کافی است» یعنی نخستین تصمیم هر کدام کافی است و کار برداشتنی است؛ «همه‌ی گیرنده‌ها» یعنی هر کدام نظر می‌دهد و کار وقتی تأیید می‌شود که همه تصمیم نخست را بزنند. یک تصمیم دیگر (مثلاً «رد») همان‌جا کار را تمام می‌کند."
          >
            <Pick
              id={`${info.id}-completion`}
              value={(info.props.completion as string) ?? "any"}
              onChange={(v) => write({ completion: v === "any" ? undefined : v })}
              options={{ any: "یکی از گیرنده‌ها کافی است", all: "همه‌ی گیرنده‌ها" }}
            />
          </Row>
          <DecisionsEditor id={`${info.id}-decisions`} value={(info.props.decisions as Decision[] | undefined) ?? [...DEFAULT_DECISIONS]} onChange={(decisions) => write({ decisions })} />
          <Field orientation="horizontal">
            <Switch id={`${info.id}-skip`} checked={info.props.skip_same === true} onCheckedChange={(on) => write({ skip_same: on || undefined })} />
            <FieldLabel htmlFor={`${info.id}-skip`}>اگر گیرنده همان انجام‌دهنده‌ی مرحله‌ی قبل است، خودکار تأیید شود</FieldLabel>
          </Field>
          <DeadlineEditor
            id={`${info.id}-deadline`}
            value={info.props.deadline as Deadline | undefined}
            decisions={(info.props.decisions as Decision[] | undefined) ?? [...DEFAULT_DECISIONS]}
            onChange={(deadline) => write({ deadline })}
            fields={fields}
            tasks={userTasks(modeler).filter((t) => t.id !== info.id)}
          />
          <Row
            id={`${info.id}-message`}
            label="متن اعلان این مرحله"
            help="خالی: متن پیش‌فرض «کار تازه در کارتابل». جای‌گذارها: {step} عنوان مرحله، {process} نام فرایند، {number} شماره، {requester} درخواست‌دهنده و {شناسه‌ی فیلد} (مثلاً {amount}) مقدار آن فیلد. کانال‌ها (پیامک، ایمیل) همان کانال‌های «کار تازه» است."
          >
            <CommitInput id={`${info.id}-message`} multiline value={String(info.props.message ?? "")} onCommit={(v) => write({ message: v.trim() || undefined })} />
          </Row>
          <AccessEditor id={`${info.id}-access`} fields={fields} value={(info.props.fields as Record<string, string> | undefined) ?? {}} onChange={(access) => write({ fields: Object.keys(access).length ? access : undefined })} />
        </>
      )}
      {info.type === "bpmn:ServiceTask" && (
        <ActionEditor id={`${info.id}-action`} actions={actions} fields={fields} tasks={userTasks(modeler)} value={info.props.action as Rule | undefined} onChange={(action) => write({ action })} />
      )}
      {info.type === "bpmn:IntermediateCatchEvent" && (
        <WaitEditor id={`${info.id}-wait`} value={info.props.wait as Wait | undefined} onChange={(wait) => setWait(modeler, element, wait)} fields={fields} />
      )}
      {info.type === "bpmn:EndEvent" && (
        <Row id={`${info.id}-outcome`} label="نتیجه‌ی درخواست">
          <Pick id={`${info.id}-outcome`} value={(info.props.outcome as string) ?? "completed"} onChange={(v) => write({ outcome: v === "completed" ? undefined : v })} options={{ completed: "انجام شد", rejected: "رد شد" }} />
        </Row>
      )}
      {info.type === "bpmn:ExclusiveGateway" && <p className="text-2xs text-muted-foreground">شرط هر مسیر خروجی را روی خود مسیر بگذارید و یکی را «مسیر پیش‌فرض» کنید تا درخواست هیچ‌وقت گیر نکند.</p>}
      {info.type === "bpmn:SequenceFlow" && <FlowEditor modeler={modeler} element={element} info={info} definition={definition} />}
    </div>
  )
}

function Row({ id, label, help, error, children }: { id: string; label: string; help?: string; error?: string; children: React.ReactNode }) {
  return (
    <Field data-invalid={!!error}>
      <div className="flex items-center gap-1">
        <FieldLabel htmlFor={id}>{label}</FieldLabel>
        {help && <InfoTip label={`راهنمای ${label}`}>{help}</InfoTip>}
      </div>
      {children}
      {error && <FieldError id={`${id}-error`}>{error}</FieldError>}
    </Field>
  )
}

/** متن با ذخیره هنگام ترک فیلد یا Enter (یک قدم واگرد برای هر ویرایش). */
function CommitInput({ id, value, onCommit, dir, multiline, ...aria }: { id: string; value: string; onCommit: (v: string) => void; dir?: "ltr"; multiline?: boolean; "aria-label"?: string }) {
  const [draft, setDraft] = React.useState(value)
  const [editing, setEditing] = React.useState(false)
  if (!editing && draft !== value) setDraft(value)
  const commit = () => {
    setEditing(false)
    if (draft !== value) onCommit(draft)
  }
  const common = { id, value: draft, dir, onFocus: () => setEditing(true), onBlur: commit, ...aria }
  return multiline ? (
    <Textarea {...common} rows={3} onChange={(e) => setDraft(e.target.value)} />
  ) : (
    <Input {...common} onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => e.key === "Enter" && (e.currentTarget as HTMLInputElement).blur()} />
  )
}

function Pick({ id, value, onChange, options, placeholder, ...aria }: { id: string; value: string; onChange: (v: string) => void; options: Record<string, string>; placeholder?: string; "aria-label"?: string }) {
  return (
    <Select value={value} onValueChange={onChange}>
      <SelectTrigger id={id} className="w-full" {...aria}>
        <SelectValue placeholder={placeholder ?? "انتخاب کنید"} />
      </SelectTrigger>
      <SelectContent>
        {Object.entries(options).map(([v, label]) => (
          <SelectItem key={v} value={v}>
            {label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

function AssigneeEditor({ id, value, onChange, fields, tasks }: { id: string; value?: Rule; onChange: (r: Rule) => void; fields: FieldDef[]; tasks: { id: string; name: string }[] }) {
  const units = useUnitOptions()
  const positions = usePositionNames() ?? []
  const roles = useRoleOptions()
  const slots = useQuery({ queryKey: ["workflow", "role-slots"], queryFn: () => unwrap(api.GET("/api/workflow/processes/role-slots/")), staleTime: Infinity }).data ?? []
  const userId = value?.type === "user" ? Number(value.user) : 0
  const userName = useUserNames(userId ? [userId] : []).data?.[0]?.full_name ?? ""
  const kind = value?.type ?? ""
  const set = (patch: Record<string, unknown>) => onChange({ type: kind, ...patch })
  return (
    <div className="flex flex-col gap-2">
      <Pick id={id} value={kind} onChange={(type) => onChange({ type })} options={ASSIGNEES} placeholder="گیرنده را انتخاب کنید" />
      {kind === "actor_manager" && (
        <SearchPicker aria-label="مرحله‌ی قبلی" options={tasks.map((t) => ({ value: t.id, label: t.name }))} value={String(value?.element ?? "")} onChange={(v) => set({ element: v })} placeholder="کدام مرحله" />
      )}
      {kind === "unit_manager" && <SearchPicker aria-label="واحد" options={units} value={String(value?.unit ?? "")} onChange={(v) => set({ unit: Number(v) })} placeholder="انتخاب واحد" />}
      {kind === "position" && (
        <SearchPicker aria-label="سمت" options={positions.map((p) => ({ value: String(p.id), label: p.title }))} value={String(value?.position ?? "")} onChange={(v) => set({ position: Number(v) })} placeholder="انتخاب سمت" />
      )}
      {kind === "role_slot" && (
        <Pick
          id={`${id}-slot`}
          aria-label="نقش تنظیمات"
          value={String(value?.slot ?? "")}
          onChange={(slot) => set({ slot, same_unit: value?.same_unit === true })}
          options={Object.fromEntries(slots.map((s) => [s.code, s.title]))}
          placeholder="کدام نقش تنظیمات"
        />
      )}
      {(kind === "role" || kind === "role_slot") && (
        <>
          {kind === "role" && (
            <SearchPicker aria-label="نقش" options={roles} value={String(value?.role ?? "")} onChange={(v) => set({ role: Number(v), same_unit: value?.same_unit === true })} placeholder="انتخاب نقش" />
          )}
          <Field orientation="horizontal">
            <Checkbox
              id={`${id}-unit`}
              checked={value?.same_unit === true}
              onCheckedChange={(on) => set(kind === "role" ? { role: value?.role, same_unit: on === true } : { slot: value?.slot, same_unit: on === true })}
            />
            <FieldLabel htmlFor={`${id}-unit`}>فقط در واحد درخواست‌دهنده و زیرواحدهایش</FieldLabel>
          </Field>
        </>
      )}
      {kind === "user" && <UserPicker aria-label="کاربر" value={userId ? { id: userId, name: userName } : null} onChange={(u) => u && set({ user: u.id })} />}
      {kind === "field" && (
        <SearchPicker
          aria-label="فیلد کاربر"
          options={fields.filter((f) => f.type === "user").map((f) => ({ value: f.id, label: f.label ?? f.id }))}
          value={String(value?.field ?? "")}
          onChange={(v) => set({ field: v })}
          placeholder="فیلد «کاربر» فرم"
          emptyText="فرم اصلی فیلد «کاربر» ندارد."
        />
      )}
    </div>
  )
}

/** فیلدهایی که نگاشت نمی‌شوند (هم‌سو با UNMAPPABLE در core/workflow/actions.py). */
const UNMAPPABLE = new Set(["attachment", "voice", "signature", "signature_pad", "table", "submitter", "calculated"])
const TEXTUAL = new Set(["text", "textarea"])
const compatible = (target: string, source: string) => target === source || (TEXTUAL.has(target) && TEXTUAL.has(source))

/** «ثبت در فرم دیگر»: فرم مقصد، ثبت تازه یا به‌روزرسانی، نگاشت هر فیلد مقصد به فیلدی از فرم اصلی، و فیلد ارجاع. */
function SaveSubmissionEditor({ id, fields, value, onChange }: { id: string; fields: FieldDef[]; value?: Rule; onChange: (r: Rule) => void }) {
  const forms = useQuery({ queryKey: ["workflow", "target-forms"], queryFn: () => unwrap(api.GET("/api/workflow/processes/target-forms/")), staleTime: 60_000 }).data ?? []
  const target = forms.find((f) => f.code === value?.form)
  const mode = (value?.mode as string) ?? "create"
  const map = (value?.map as Record<string, string> | undefined) ?? {}
  const set = (patch: Record<string, unknown>) => onChange({ ...value, type: "save_submission", ...patch })
  const references = fields.filter((f) => f.type === "record" && f.props?.source === `form:${value?.form}`)
  return (
    <>
      <Row id={`${id}-form`} label="فرم مقصد">
        <SearchPicker id={`${id}-form`} options={forms.map((f) => ({ value: f.code, label: f.title }))} value={String(value?.form ?? "")} onChange={(v) => set({ form: v, map: {}, record_field: undefined })} placeholder="انتخاب فرم" />
      </Row>
      <Row id={`${id}-mode`} label="کار">
        <Pick id={`${id}-mode`} value={mode} onChange={(v) => set({ mode: v })} options={{ create: "ثبت تازه به نام درخواست‌دهنده", update: "به‌روزرسانی ثبتی که در درخواست انتخاب شده" }} />
      </Row>
      <Row
        id={`${id}-record`}
        label={mode === "update" ? "ثبت مقصد (فیلد ارجاع)" : "نگه‌داشتن ثبت تازه در (اختیاری)"}
        help="فیلد «ارجاع به ثبت یا درخواست» فرم اصلی که به همین فرم مقصد اشاره می‌کند."
      >
        <Pick
          id={`${id}-record`}
          value={String(value?.record_field ?? "")}
          onChange={(v) => set({ record_field: v || undefined })}
          options={Object.fromEntries(references.map((f) => [f.id, f.label ?? f.id]))}
          placeholder={references.length ? "انتخاب فیلد" : "فرم اصلی فیلد ارجاع به این فرم ندارد"}
        />
      </Row>
      {target && (
        <div className="flex flex-col gap-2">
          <p className="text-xs font-medium">نگاشت فیلدها</p>
          {target.fields
            .filter((t) => !UNMAPPABLE.has(t.type))
            .map((t) => {
              const sources = fields.filter((f) => compatible(t.type, f.type))
              return (
                <Row key={t.id} id={`${id}-map-${t.id}`} label={`${t.label}${t.required ? " (الزامی)" : ""}`}>
                  <Pick
                    id={`${id}-map-${t.id}`}
                    value={map[t.id] ?? "__none"}
                    onChange={(v) => {
                      const next = { ...map }
                      if (v === "__none") delete next[t.id]
                      else next[t.id] = v
                      set({ map: next })
                    }}
                    options={{ __none: "—", ...Object.fromEntries(sources.map((f) => [f.id, f.label ?? f.id])) }}
                  />
                </Row>
              )
            })}
        </div>
      )}
    </>
  )
}

/**
 * «فراخوانی بیرونی» (6.10 گام دوم): مقصد از مقصدهای تعریف‌شده‌ی سازمان در «اتصال بیرونی»
 * (نشانی آزاد نیست)، نگاشت فیلدهای فرم به بدنه، و خواندن پاسخ برای پر کردن یک فیلد ساده.
 * اجرا در پس‌زمینه با تلاش دوباره است و درخواست منتظر پاسخ نمی‌ماند.
 */
function ExternalCallEditor({ id, fields, value, onChange }: { id: string; fields: FieldDef[]; value?: Rule; onChange: (r: Rule) => void }) {
  const destinations =
    useQuery({ queryKey: ["workflow", "external-destinations"], queryFn: () => unwrap(api.GET("/api/workflow/processes/external-destinations/")), staleTime: 60_000 }).data ?? []
  const map = (value?.map as Record<string, string> | undefined) ?? {}
  const set = (patch: Record<string, unknown>) => onChange({ ...value, type: "external_call", ...patch })
  const mappable = fields.filter((f) => !UNMAPPABLE.has(f.type))
  const settable = fields.filter((f) => SETTABLE.has(f.type))
  const entries = Object.entries(map)
  const addRow = () => {
    let n = entries.length + 1
    while (`field${n}` in map) n += 1
    set({ map: { ...map, [`field${n}`]: mappable[0]?.id ?? "" } })
  }
  return (
    <>
      <p className="text-2xs text-muted-foreground">
        وقتی درخواست به این اقدام برسد، نیک‌یار در پس‌زمینه و با امضای همان مقصد به نرم‌افزار بیرونی خبر می‌دهد و درخواست جلو می‌رود؛ منتظر پاسخ نمی‌ماند و مقصد خاموش تأیید مرحله‌ی قبل را گیر نمی‌اندازد. نتیجه روی خود درخواست و در «اتصال بیرونی» دیده می‌شود.
      </p>
      <Row id={`${id}-destination`} label="مقصد" help="مقصدها در «نگه‌داری سامانه › اتصال بیرونی» ساخته می‌شوند؛ نشانی آزاد در هر فرایند نیست. مقصد غیرفعال هنگام انتشار گرفته می‌شود.">
        <SearchPicker
          id={`${id}-destination`}
          options={destinations.map((d) => ({ value: String(d.id), label: d.is_active ? d.name : `${d.name} (غیرفعال)` }))}
          value={String(value?.destination ?? "")}
          onChange={(v) => set({ destination: Number(v) })}
          placeholder="انتخاب مقصد"
          emptyText="مقصدی ساخته نشده است؛ اول در «اتصال بیرونی» مقصد بسازید."
        />
      </Row>
      <fieldset className="flex flex-col gap-2">
        <legend className="mb-1 text-xs font-medium">نگاشت فیلدها به بدنه‌ی فراخوانی</legend>
        <p className="text-2xs text-muted-foreground">فقط همین فیلدها بیرون می‌روند. کلید بدنه لاتین است (مثل total) و فیلد فرم مقدارش را می‌دهد.</p>
        {entries.map(([key, source], i) => (
          <div key={i} className="flex items-end gap-1.5">
            <div className="w-28 shrink-0">
              <CommitInput
                id={`${id}-map-key-${i}`}
                aria-label={`کلید بدنه‌ی ${i + 1}`}
                dir="ltr"
                value={key}
                onCommit={(next) => {
                  const renamed = next.trim()
                  if (!renamed || renamed === key) return
                  const copy = { ...map }
                  delete copy[key]
                  copy[renamed] = source
                  set({ map: copy })
                }}
              />
            </div>
            <div className="min-w-0 flex-1">
              <Pick
                id={`${id}-map-source-${i}`}
                aria-label={`فیلد فرم برای ${key}`}
                value={source}
                onChange={(v) => set({ map: { ...map, [key]: v } })}
                options={Object.fromEntries(mappable.map((f) => [f.id, f.label ?? f.id]))}
              />
            </div>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label={`حذف نگاشت ${key}`}
              onClick={() => {
                const copy = { ...map }
                delete copy[key]
                set({ map: copy })
              }}
            >
              <Trash2 />
            </Button>
          </div>
        ))}
        <Button type="button" variant="outline" size="sm" className="self-start" disabled={mappable.length === 0} onClick={addRow}>
          <Plus /> افزودن فیلد به بدنه
        </Button>
      </fieldset>
      <Row id={`${id}-response-field`} label="پر کردن فیلد از پاسخ (اختیاری)" help="اگر نرم‌افزار مقصد در پاسخ JSON مقداری برگرداند، همان مقدار این فیلد ساده را پر می‌کند. پاسخ ناخوانا یا ناهم‌نوع، فراخوانی را ناموفق می‌کند و فیلد دست نمی‌خورد.">
        <Pick
          id={`${id}-response-field`}
          value={String(value?.response_field ?? "__none")}
          onChange={(v) => set({ response_field: v === "__none" ? undefined : v, response_path: v === "__none" ? undefined : value?.response_path })}
          options={{ __none: "—", ...Object.fromEntries(settable.map((f) => [f.id, f.label ?? f.id])) }}
        />
      </Row>
      {!!value?.response_field && (
        <Row id={`${id}-response-path`} label="مسیر مقدار در پاسخ" help="مثل data.code؛ خالی یعنی خود پاسخ یک مقدار ساده است.">
          <CommitInput id={`${id}-response-path`} dir="ltr" value={String(value?.response_path ?? "")} onCommit={(v) => set({ response_path: v.trim() || undefined })} />
        </Row>
      )}
    </>
  )
}

type Wait = { value?: number; unit?: "days" | "hours"; field?: string }

/** زمان انتظار: چند روز یا ساعت کاری، یا تا تاریخی که در فرم آمده. */
function WaitEditor({ id, value, onChange, fields }: { id: string; value?: Wait; onChange: (w: Wait) => void; fields: FieldDef[] }) {
  const mode = value?.field !== undefined ? "field" : "duration"
  const dates = fields.filter((f) => f.type === "date")
  return (
    <div className="flex flex-col gap-2">
      <Row id={`${id}-mode`} label="صبر تا" help="درخواست تا این زمان منتظر می‌ماند و سپس خودکار به مرحله‌ی بعد می‌رود. روز و ساعت کاری با «تقویم کاری» شمرده می‌شود؛ تاریخ فرم یعنی آغاز همان روز (تاریخ گذشته یعنی بی انتظار).">
        <Pick
          id={`${id}-mode`}
          value={value ? mode : ""}
          onChange={(m) => onChange(m === "field" ? { field: dates[0]?.id ?? "" } : { value: 1, unit: "days" })}
          options={{ duration: "گذشتن چند روز یا ساعت کاری", field: "تاریخی از فرم" }}
        />
      </Row>
      {value && mode === "duration" && (
        <div className="grid grid-cols-2 gap-2">
          <Row id={`${id}-value`} label="مقدار">
            <Input
              id={`${id}-value`}
              inputMode="numeric"
              dir="ltr"
              className="text-start tabular-nums"
              value={String(value.value ?? "")}
              onChange={(e) => onChange({ ...value, value: Number(onlyDigits(e.target.value)) || 1 })}
            />
          </Row>
          <Row id={`${id}-unit`} label="واحد">
            <Pick id={`${id}-unit`} value={value.unit ?? "days"} onChange={(unit) => onChange({ ...value, unit: unit as Wait["unit"] })} options={{ days: "روز کاری", hours: "ساعت کاری" }} />
          </Row>
        </div>
      )}
      {value && mode === "field" && (
        <Row id={`${id}-field`} label="فیلد تاریخ">
          <Pick id={`${id}-field`} value={value.field ?? ""} onChange={(field) => onChange({ field })} options={Object.fromEntries(dates.map((f) => [f.id, f.label ?? f.id]))} placeholder="فرم فیلد تاریخ ندارد" />
        </Row>
      )}
    </div>
  )
}

type Deadline = { value: number; unit: "days" | "hours"; remind?: number; escalate?: string; decision?: string; assignee?: Rule }

const ESCALATIONS = { none: "فقط اعلان به گیرنده‌ها", manager: "اعلان به مدیر گیرنده‌ها هم", reassign: "ارجاع به گیرنده‌ی دیگر", decide: "تصمیم خودکار" }

/** مهلت مرحله به روز یا ساعت کاری (تقویم کاری سازمان)، یادآوری پیش از مهلت و کار پس از پایان مهلت. */
function DeadlineEditor({
  id,
  value,
  decisions,
  onChange,
  fields,
  tasks,
}: {
  id: string
  value?: Deadline
  decisions: Decision[]
  onChange: (d: Deadline | undefined) => void
  fields: FieldDef[]
  tasks: { id: string; name: string }[]
}) {
  const number = (v: string) => (v === "" ? undefined : Number(onlyDigits(v)) || undefined)
  const escalate = value?.escalate ?? "none"
  return (
    <div className="flex flex-col gap-2 rounded-md border p-2">
      <Field orientation="horizontal">
        <Switch id={`${id}-on`} checked={!!value} onCheckedChange={(on) => onChange(on ? { value: 2, unit: "days" } : undefined)} />
        <FieldLabel htmlFor={`${id}-on`}>مهلت انجام</FieldLabel>
        <InfoTip label="راهنمای مهلت انجام">مهلت از زمان رسیدن کار با روزها و ساعت‌های کاری «تقویم کاری» شمرده می‌شود (تعطیلات حساب نمی‌شود). کارهای دیرکرده در کارتابل نشانه می‌گیرند.</InfoTip>
      </Field>
      {value && (
        <>
          <div className="grid grid-cols-2 gap-2">
            <Row id={`${id}-value`} label="مقدار">
              <Input id={`${id}-value`} inputMode="numeric" dir="ltr" className="text-start tabular-nums" value={String(value.value ?? "")} onChange={(e) => onChange({ ...value, value: number(e.target.value) ?? 1 })} />
            </Row>
            <Row id={`${id}-unit`} label="واحد">
              <Pick id={`${id}-unit`} value={value.unit} onChange={(unit) => onChange({ ...value, unit: unit as Deadline["unit"] })} options={{ days: "روز کاری", hours: "ساعت کاری" }} />
            </Row>
          </div>
          <Row id={`${id}-remind`} label="یادآوری (ساعت پیش از پایان مهلت)" help="خالی یعنی بی یادآوری.">
            <Input
              id={`${id}-remind`}
              inputMode="numeric"
              dir="ltr"
              className="text-start tabular-nums"
              value={value.remind ? String(value.remind) : ""}
              onChange={(e) => onChange({ ...value, remind: number(e.target.value) })}
            />
          </Row>
          <Row id={`${id}-escalate`} label="پس از پایان مهلت" help="همیشه به گیرنده‌ها اعلان می‌شود و در تاریخچه می‌آید؛ به‌علاوه‌ی کاری که این‌جا انتخاب می‌شود.">
            <Pick
              id={`${id}-escalate`}
              value={escalate}
              onChange={(v) => onChange({ value: value.value, unit: value.unit, remind: value.remind, escalate: v === "none" ? undefined : v })}
              options={ESCALATIONS}
            />
          </Row>
          {escalate === "reassign" && (
            <Row id={`${id}-assignee`} label="گیرنده‌ی تازه">
              <AssigneeEditor id={`${id}-assignee`} value={value.assignee} onChange={(assignee) => onChange({ ...value, assignee })} fields={fields} tasks={tasks} />
            </Row>
          )}
          {escalate === "decide" && (
            <Row id={`${id}-decision`} label="تصمیم خودکار">
              <Pick id={`${id}-decision`} value={value.decision ?? ""} onChange={(decision) => onChange({ ...value, decision })} options={Object.fromEntries(decisions.map((d) => [d.value, d.label]))} />
            </Row>
          )}
        </>
      )}
    </div>
  )
}

function DecisionsEditor({ id, value, onChange }: { id: string; value: Decision[]; onChange: (d: Decision[]) => void }) {
  const update = (i: number, patch: Partial<Decision>) => onChange(value.map((d, j) => (j === i ? { ...d, ...patch } : d)))
  return (
    <fieldset className="flex flex-col gap-2">
      <legend className="mb-1 flex items-center gap-1 text-xs font-medium">
        دکمه‌های تصمیم
        <InfoTip label="راهنمای دکمه‌های تصمیم">هر دکمه یک تصمیم است؛ «کد» لاتین آن در شرط مسیرهای بعد به کار می‌رود (مثلاً approve). برای «رد» یا «بازگشت برای اصلاح» یادداشت را الزامی کنید.</InfoTip>
      </legend>
      {value.map((d, i) => (
        <div key={i} className="flex flex-col gap-1.5 rounded-md border p-2">
          <div className="flex gap-1.5">
            <CommitInput id={`${id}-${i}-label`} aria-label={`عنوان تصمیم ${i + 1}`} value={d.label} onCommit={(label) => update(i, { label })} />
            <div className="w-28 shrink-0">
              <CommitInput id={`${id}-${i}-value`} aria-label={`کد تصمیم ${i + 1}`} dir="ltr" value={d.value} onCommit={(v) => update(i, { value: v.trim().toLowerCase() })} />
            </div>
            <Button type="button" variant="ghost" size="icon" aria-label={`حذف تصمیم ${i + 1}`} disabled={value.length === 1} onClick={() => onChange(value.filter((_, j) => j !== i))}>
              <Trash2 />
            </Button>
          </div>
          <Field orientation="horizontal">
            <Checkbox id={`${id}-${i}-comment`} checked={d.comment === "required"} onCheckedChange={(on) => update(i, { comment: on === true ? "required" : undefined })} />
            <FieldLabel htmlFor={`${id}-${i}-comment`}>یادداشت الزامی</FieldLabel>
          </Field>
        </div>
      ))}
      <Button type="button" variant="outline" size="sm" className="self-start" onClick={() => onChange([...value, { value: `choice${value.length + 1}`, label: "تصمیم تازه" }])}>
        <Plus /> افزودن تصمیم
      </Button>
    </fieldset>
  )
}

function AccessEditor({ id, fields, value, onChange }: { id: string; fields: FieldDef[]; value: Record<string, string>; onChange: (v: Record<string, string>) => void }) {
  return (
    <fieldset className="flex flex-col gap-1.5">
      <legend className="mb-1 flex items-center gap-1 text-xs font-medium">
        فیلدهای فرم در این مرحله
        <InfoTip label="راهنمای فیلدهای فرم در این مرحله">گیرنده‌ی این مرحله هر فیلد را پنهان، فقط‌خواندنی، قابل ویرایش یا الزامی می‌بیند. پیش‌فرض فقط‌خواندنی است.</InfoTip>
      </legend>
      {fields.length === 0 && <p className="text-2xs text-muted-foreground">فرم اصلی فیلدی ندارد.</p>}
      {fields.map((f) => (
        <div key={f.id} className="grid grid-cols-[minmax(0,1fr)_8.5rem] items-center gap-2">
          <Label htmlFor={`${id}-${f.id}`} className="truncate text-xs font-normal" title={f.label}>
            {f.label || f.id}
            {itemsOf(f).length > 0 && <span className="text-2xs text-muted-foreground"> (گروه)</span>}
          </Label>
          <Pick
            id={`${id}-${f.id}`}
            value={value[f.id] ?? "readonly"}
            options={ACCESS}
            onChange={(v) => {
              const next = { ...value }
              if (v === "readonly") delete next[f.id]
              else next[f.id] = v
              onChange(next)
            }}
          />
        </div>
      ))}
    </fieldset>
  )
}

function ActionEditor({ id, actions, fields, tasks, value, onChange }: { id: string; actions: ActionType[]; fields: FieldDef[]; tasks: { id: string; name: string }[]; value?: Rule; onChange: (r: Rule) => void }) {
  const kind = value?.type ?? ""
  const settable = fields.filter((f) => SETTABLE.has(f.type))
  const target = settable.find((f) => f.id === value?.field)
  return (
    <div className="flex flex-col gap-3">
      <Row id={id} label="اقدام">
        <Pick id={id} value={kind} onChange={(type) => onChange({ type })} options={Object.fromEntries(actions.map((a) => [a.code, a.title]))} placeholder="نوع اقدام را انتخاب کنید" />
      </Row>
      {kind === "set_field" && (
        <>
          <Row id={`${id}-field`} label="فیلد">
            <SearchPicker id={`${id}-field`} options={settable.map((f) => ({ value: f.id, label: f.label ?? f.id }))} value={String(value?.field ?? "")} onChange={(v) => onChange({ type: kind, field: v })} placeholder="انتخاب فیلد" />
          </Row>
          {target && (
            <Row id={`${id}-value`} label="مقدار">
              <ValueInput id={`${id}-value`} field={target} value={value?.value} onChange={(v) => onChange({ type: kind, field: target.id, value: v })} />
            </Row>
          )}
        </>
      )}
      {kind === "save_submission" && <SaveSubmissionEditor id={id} fields={fields} value={value} onChange={onChange} />}
      {kind === "external_call" && <ExternalCallEditor id={id} fields={fields} value={value} onChange={onChange} />}
      {(actions.find((a) => a.code === kind)?.params.length ?? 0) > 0 && (
        <ParamsEditor id={id} params={actions.find((a) => a.code === kind)!.params as ActionParam[]} fields={fields} value={value} onChange={onChange} />
      )}
      {kind === "notify" && (
        <>
          <Row id={`${id}-to`} label="گیرنده‌ی اعلان">
            <AssigneeEditor id={`${id}-to`} value={value?.to as Rule | undefined} onChange={(to) => onChange({ ...value, type: kind, to })} fields={fields} tasks={tasks} />
          </Row>
          <Row id={`${id}-text`} label="متن اعلان" help="{number} شماره‌ی درخواست، {process} نام فرایند و {شناسه‌ی فیلد} (مثلاً {amount}) مقدار آن فیلد فرم را جای‌گذاری می‌کند. با پیامک یا ایمیل هم بنا به انتخاب هر کاربر می‌رسد.">
            <CommitInput id={`${id}-text`} multiline value={String(value?.text ?? "")} onCommit={(text) => onChange({ ...value, type: kind, text })} />
          </Row>
        </>
      )}
    </div>
  )
}

/**
 * ویرایشگر عمومی اقدام‌های ماژول از روی پارامترهای اعلام‌شده (مثل «ثبت در پرونده‌ی پرسنلی»): گزینه‌ها در ریشه‌ی تنظیمات،
 * فیلدهای فرم در `fields`؛ پارامتری که `when` دارد فقط وقتی پارامتر دیگر آن مقدار را دارد نشان داده می‌شود.
 */
function ParamsEditor({ id, params, fields, value, onChange }: { id: string; params: ActionParam[]; fields: FieldDef[]; value?: Rule; onChange: (r: Rule) => void }) {
  const mapped = (value?.fields as Record<string, string> | undefined) ?? {}
  const visible = params.filter((p) => !p.when || Object.entries(p.when).every(([k, vs]) => vs.includes(String(value?.[k] ?? ""))))
  return (
    <>
      {visible.map((p) => (
        <Row key={p.name} id={`${id}-${p.name}`} label={p.label}>
          {p.type === "choice" ? (
            <Pick id={`${id}-${p.name}`} value={String(value?.[p.name] ?? "")} onChange={(v) => onChange({ ...value, type: value?.type ?? "", [p.name]: v })} options={p.options ?? {}} />
          ) : (
            <SearchPicker
              id={`${id}-${p.name}`}
              options={[
                ...(p.required ? [] : [{ value: "", label: "بدون" }]),
                ...fields.filter((f) => p.field_types?.includes(f.type)).map((f) => ({ value: f.id, label: f.label ?? f.id })),
              ]}
              value={mapped[p.name] ?? ""}
              onChange={(v) => {
                const next = { ...mapped, [p.name]: String(v) }
                if (!v) delete next[p.name]
                onChange({ ...value, type: value?.type ?? "", fields: next })
              }}
              placeholder="فیلد فرم"
              emptyText="فرم اصلی فیلد مناسب ندارد."
            />
          )}
        </Row>
      ))}
    </>
  )
}

/** مقدار ثابت «تنظیم مقدار فیلد» به شکل درست نوع فیلد. */
function ValueInput({ id, field, value, onChange }: { id: string; field: FieldDef; value: unknown; onChange: (v: unknown) => void }) {
  if (field.type === "boolean") return <Pick id={id} value={value === true ? "true" : value === false ? "false" : ""} onChange={(v) => onChange(v === "true")} options={{ true: "بله", false: "خیر" }} />
  if (field.type === "choice") {
    const options = (field.props?.options ?? []) as { value: string; label: string }[]
    return <Pick id={id} value={String(value ?? "")} onChange={onChange} options={Object.fromEntries(options.map((o) => [o.value, o.label]))} />
  }
  const numeric = field.type === "number" || field.type === "amount"
  return <CommitInput id={id} dir={numeric ? "ltr" : undefined} value={value === undefined ? "" : String(value)} onCommit={(v) => onChange(numeric ? Number(v) : v)} />
}

function FlowEditor({ modeler, element, info, definition }: { modeler: Any; element: Any; info: ReturnType<typeof infoOf>; definition: FormDefinition }) {
  if (info.sourceType !== "bpmn:ExclusiveGateway") return <p className="text-2xs text-muted-foreground">شرط فقط روی مسیرهای خروجی «دروازه‌ی شرطی» گذاشته می‌شود.</p>
  const decisions = decisionsBefore(modeler, info.sourceId!)
  // «تصمیم مرحله‌ی قبل» مثل یک فیلد انتخابی در سازنده‌ی شرط
  const withDecision: FormDefinition = {
    ...definition,
    sections: [{ id: "__decision", fields: [{ id: "decision", type: "choice", label: "تصمیم مرحله‌ی قبل", props: { options: decisions } }] }, ...definition.sections],
  }
  const logic = info.props.condition
  const advanced = !logic && !!info.condition
  return (
    <div className="flex flex-col gap-3">
      <Field orientation="horizontal">
        <Switch id={`${info.id}-default`} checked={!!info.isDefault} onCheckedChange={(on) => setDefault(modeler, element, on)} />
        <FieldLabel htmlFor={`${info.id}-default`}>مسیر پیش‌فرض (وقتی شرط هیچ مسیر دیگری برقرار نیست)</FieldLabel>
      </Field>
      {!info.isDefault && (
        <>
          <p className="text-xs font-medium">شرط این مسیر</p>
          <ConditionEditor
            id={`${info.id}-condition`}
            definition={withDecision}
            value={logic ?? (advanced ? { advanced: true } : { "==": [{ var: "decision" }, decisions[0]?.value ?? ""] })}
            onChange={(next) => setCondition(modeler, element, conditionPython(next), next)}
          />
          <Row id={`${info.id}-expression`} label="عبارت شرط" help="همان شرط به زبان موتور (پایتون ساده): مقایسه، and، or، not، نام فیلدها و days_between، today، len. نوشتن مستقیم آن اختیاری است.">
            <CommitInput id={`${info.id}-expression`} dir="ltr" value={info.condition ?? ""} onCommit={(python) => setCondition(modeler, element, python.trim() || null, undefined)} />
          </Row>
        </>
      )}
    </div>
  )
}
