import * as React from "react"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Copy, KeyRound, Plus, RefreshCw, Send, Trash2, TriangleAlert } from "lucide-react"
import { toast } from "sonner"
import { PageHeader } from "@/components/layout/page-header"
import { Section } from "@/components/layout/section"
import { StatusBadge } from "@/components/status-badge"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Checkbox } from "@/components/ui/checkbox"
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { ApiError, api, errorMessage, unwrap, type Schemas } from "@/lib/api/client"
import { formatNumber } from "@/lib/format"
import { formatDateTime } from "@/lib/jalali"

type Config = Schemas["IntegrationConfig"]
type ApiKeyRow = Schemas["ApiKey"]
type Destination = Schemas["WebhookDestination"]
type Delivery = Schemas["WebhookDelivery"]
type ExternalCall = Schemas["ExternalCall"]
type Options = Schemas["IntegrationOptions"]

const KEY = ["integrations"]
const DELIVERY_STATUS = {
  queued: { label: "در صف ارسال", tone: "neutral" },
  delivered: { label: "رسیده", tone: "success" },
  failed: { label: "ناموفق", tone: "destructive" },
} as const

function useInvalidate() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ queryKey: KEY })
}

/** نمایش یک‌باره‌ی متن کلید یا راز امضا؛ پس از بستن دیگر هیچ‌جا دیده نمی‌شود. */
function SecretDialog({ title, value, onClose }: { title: string; value: string; onClose: () => void }) {
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>این متن فقط همین یک بار نشان داده می‌شود و در سامانه نگه داشته نمی‌شود؛ همین حالا در نرم‌افزار مقصد ثبتش کنید.</DialogDescription>
        </DialogHeader>
        <div className="flex items-center gap-2">
          <Input readOnly dir="ltr" value={value} aria-label={title} className="text-start font-mono" onFocus={(e) => e.target.select()} />
          <Button variant="outline" onClick={() => navigator.clipboard?.writeText(value).then(() => toast.success("کپی شد."))} aria-label="کپی کردن">
            <Copy /> کپی
          </Button>
        </div>
        <DialogFooter>
          <Button onClick={onClose}>ثبتش کردم</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function ConfigSection({ config }: { config: Config }) {
  const invalidate = useInvalidate()
  const [form, setForm] = React.useState(config)
  const save = useMutation({
    mutationFn: () => unwrap(api.PUT("/api/integrations/config/", { body: form })),
    onSuccess: () => {
      invalidate()
      toast.success("تنظیمات اتصال بیرونی ذخیره شد.")
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  return (
    <Section
      title="کلید اصلی اتصال بیرونی"
      description="تا این کلید خاموش است هیچ مسیر بیرونی (/api/v1/) و هیچ وب‌هوکی کار نمی‌کند، حتی با کلید و مقصد ساخته‌شده‌ی قبلی. ساخت کلید و مقصد هم فقط پس از روشن‌کردن ممکن است."
      meta={config.enabled ? "روشن است" : "خاموش است"}
    >
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="flex items-center gap-2">
          <Switch id="integrations-enabled" checked={form.enabled} onCheckedChange={(v) => setForm({ ...form, enabled: v })} />
          <Label htmlFor="integrations-enabled">اتصال بیرونی روشن است</Label>
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="integrations-rate">سقف نرخ هر کلید در دقیقه</Label>
          <Input
            id="integrations-rate"
            dir="ltr"
            inputMode="numeric"
            className="text-start tabular-nums"
            value={form.rate_per_minute}
            onChange={(e) => setForm({ ...form, rate_per_minute: Number(e.target.value.replace(/[^0-9]/g, "")) || 0 })}
          />
        </div>
        <div className="grid gap-1.5">
          <Label htmlFor="integrations-attempts">سقف تلاش ارسال وب‌هوک</Label>
          <Input
            id="integrations-attempts"
            dir="ltr"
            inputMode="numeric"
            className="text-start tabular-nums"
            value={form.webhook_max_attempts}
            onChange={(e) => setForm({ ...form, webhook_max_attempts: Number(e.target.value.replace(/[^0-9]/g, "")) || 0 })}
          />
          <p className="text-2xs text-muted-foreground">تلاش دوباره با فاصله‌ی افزایشی ۱، ۵، ۱۵ و ۶۰ دقیقه؛ پس از سقف، ارسال ناموفق و به مدیران اتصال اعلان می‌رود.</p>
        </div>
      </div>
      <div className="mt-4">
        <Button onClick={() => save.mutate()} disabled={save.isPending}>
          ذخیره‌ی تنظیمات
        </Button>
      </div>
    </Section>
  )
}

function KeyCreateDialog({ options, onClose, onCreated }: { options: Options; onClose: () => void; onCreated: (key: string) => void }) {
  const invalidate = useInvalidate()
  const [name, setName] = React.useState("")
  const [user, setUser] = React.useState("")
  const [scopes, setScopes] = React.useState<string[]>(["read"])
  const [allProcesses, setAllProcesses] = React.useState(false)
  const [processes, setProcesses] = React.useState<number[]>([])
  const [expireDays, setExpireDays] = React.useState("")
  const create = useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/integrations/keys/", {
          body: {
            name,
            user: Number(user),
            scopes: scopes as ("read" | "start" | "submit_form")[],
            all_processes: allProcesses,
            processes,
            expires_at: expireDays ? new Date(Date.now() + Number(expireDays) * 86400000).toISOString() : null,
          },
        })
      ),
    onSuccess: (created) => {
      invalidate()
      onCreated(created.key)
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const toggle = (list: string[], value: string, set: (v: string[]) => void) => set(list.includes(value) ? list.filter((v) => v !== value) : [...list, value])
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>کلید API تازه</DialogTitle>
          <DialogDescription>کلید به یک کاربر سامانه‌ای وصل است و درخواست‌های بیرونی به نام همان کاربر ثبت می‌شوند؛ مجوز فرایند همان کاربر هم سنجیده می‌شود.</DialogDescription>
        </DialogHeader>
        <div className="grid gap-4">
          <div className="grid gap-1.5">
            <Label htmlFor="key-name">نام (نرم‌افزار مقصد)</Label>
            <Input id="key-name" value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="key-user">کاربر سامانه‌ای</Label>
            <Select value={user} onValueChange={setUser}>
              <SelectTrigger id="key-user">
                <SelectValue placeholder="کاربر را انتخاب کنید" />
              </SelectTrigger>
              <SelectContent>
                {options.users.map((u) => (
                  <SelectItem key={u.id} value={String(u.id)}>
                    {u.name} ({u.username})
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <fieldset className="grid gap-2">
            <legend className="text-xs font-medium">دامنه‌ی دسترسی</legend>
            {options.scopes.map((s) => (
              <label key={s.code} className="flex items-center gap-2 text-xs">
                <Checkbox checked={scopes.includes(s.code)} onCheckedChange={() => toggle(scopes, s.code, setScopes)} />
                {s.label}
              </label>
            ))}
          </fieldset>
          <div className="flex items-center gap-2">
            <Switch id="key-all-processes" checked={allProcesses} onCheckedChange={setAllProcesses} />
            <Label htmlFor="key-all-processes">همه‌ی فرایندهای منتشرشده</Label>
          </div>
          {!allProcesses && (
            <fieldset className="grid gap-2">
              <legend className="text-xs font-medium">فرایندهای مجاز</legend>
              {options.processes.length === 0 && <p className="text-2xs text-muted-foreground">فرایند منتشرشده‌ای نیست.</p>}
              {options.processes.map((p) => (
                <label key={p.id} className="flex items-center gap-2 text-xs">
                  <Checkbox
                    checked={processes.includes(p.id)}
                    onCheckedChange={() => setProcesses(processes.includes(p.id) ? processes.filter((v) => v !== p.id) : [...processes, p.id])}
                  />
                  {p.title}{" "}
                  <span dir="ltr" className="text-2xs text-muted-foreground">
                    ({p.code})
                  </span>
                </label>
              ))}
            </fieldset>
          )}
          <div className="grid gap-1.5">
            <Label htmlFor="key-expire">انقضا پس از (روز) — خالی یعنی بی‌انقضا</Label>
            <Input
              id="key-expire"
              dir="ltr"
              inputMode="numeric"
              className="text-start tabular-nums"
              value={expireDays}
              onChange={(e) => setExpireDays(e.target.value.replace(/[^0-9]/g, ""))}
            />
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            انصراف
          </Button>
          <Button onClick={() => create.mutate()} disabled={!name || !user || scopes.length === 0 || create.isPending}>
            ساخت کلید
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function KeysSection({ keys, options, enabled }: { keys: ApiKeyRow[]; options: Options; enabled: boolean }) {
  const [now] = React.useState(() => Date.now())
  const invalidate = useInvalidate()
  const [adding, setAdding] = React.useState(false)
  const [shownKey, setShownKey] = React.useState<string | null>(null)
  const scopeLabel = (code: string) => options.scopes.find((s) => s.code === code)?.label ?? code
  const revoke = useMutation({
    mutationFn: (id: number) => unwrap(api.POST("/api/integrations/keys/{id}/revoke/", { params: { path: { id } } })),
    onSuccess: () => {
      invalidate()
      toast.success("کلید باطل شد و همان لحظه از کار افتاد.")
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const rotate = useMutation({
    mutationFn: (id: number) => unwrap(api.POST("/api/integrations/keys/{id}/rotate/", { params: { path: { id } } })),
    onSuccess: (created) => {
      invalidate()
      setShownKey(created.key)
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  return (
    <Section
      title="کلیدهای API"
      description="متن کامل کلید فقط هنگام ساخت و چرخش نشان داده می‌شود و در سامانه فقط هش آن می‌ماند. چرخش کلید تازه را کنار قبلی می‌سازد؛ پس از جابه‌جایی در نرم‌افزار مقصد، قبلی را باطل کنید."
      actions={
        <Button onClick={() => setAdding(true)} disabled={!enabled}>
          <Plus /> کلید تازه
        </Button>
      }
    >
      {!enabled && <p className="mb-3 text-2xs text-muted-foreground">برای ساخت کلید اول اتصال بیرونی را روشن کنید.</p>}
      {keys.length === 0 ? (
        <p className="text-xs text-muted-foreground">کلیدی ساخته نشده است.</p>
      ) : (
        <ul className="divide-y">
          {keys.map((k) => (
            <li key={k.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
              <span className="text-xs font-medium">{k.name}</span>
              <span dir="ltr" className="text-2xs text-muted-foreground">
                {k.prefix}…
              </span>
              {k.revoked_at ? (
                <StatusBadge tone="destructive">باطل‌شده</StatusBadge>
              ) : k.expires_at && new Date(k.expires_at).getTime() < now ? (
                <StatusBadge tone="warning">منقضی</StatusBadge>
              ) : (
                <StatusBadge tone="success">فعال</StatusBadge>
              )}
              <span className="text-2xs text-muted-foreground">
                کاربر سامانه‌ای: {k.user_name} · {k.scopes.map(scopeLabel).join("، ")} · {k.all_processes ? "همه‌ی فرایندها" : k.process_titles.join("، ") || "بدون فرایند"}
              </span>
              <span className="text-2xs text-muted-foreground">
                استفاده: {formatNumber(k.use_count)} بار{k.last_used_at ? ` · آخرین ${formatDateTime(k.last_used_at)}` : ""}
                {k.expires_at ? ` · انقضا ${formatDateTime(k.expires_at)}` : ""}
              </span>
              {!k.revoked_at && (
                <span className="ms-auto flex gap-1.5">
                  <Button variant="outline" size="sm" onClick={() => rotate.mutate(k.id)} disabled={!enabled || rotate.isPending}>
                    <RefreshCw /> چرخش
                  </Button>
                  <Button variant="outline" size="sm" onClick={() => revoke.mutate(k.id)} disabled={revoke.isPending}>
                    ابطال
                  </Button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {adding && (
        <KeyCreateDialog
          options={options}
          onClose={() => setAdding(false)}
          onCreated={(key) => {
            setAdding(false)
            setShownKey(key)
          }}
        />
      )}
      {shownKey && <SecretDialog title="متن کلید API" value={shownKey} onClose={() => setShownKey(null)} />}
    </Section>
  )
}

function DestinationDialog({ options, initial, onClose, onSecret }: { options: Options; initial?: Destination; onClose: () => void; onSecret: (secret: string) => void }) {
  const invalidate = useInvalidate()
  const [name, setName] = React.useState(initial?.name ?? "")
  const [url, setUrl] = React.useState(initial?.url ?? "")
  const [events, setEvents] = React.useState<string[]>(initial?.events ?? ["request.created", "request.finished"])
  const [includeData, setIncludeData] = React.useState(initial?.include_data ?? false)
  const [isActive, setIsActive] = React.useState(initial?.is_active ?? true)
  const [confirmInternal, setConfirmInternal] = React.useState(initial?.is_internal ?? false)
  const [needConfirm, setNeedConfirm] = React.useState(false)
  const save = useMutation({
    mutationFn: async () => {
      const body = {
        name,
        url,
        events: events as ("request.created" | "request.stage_changed" | "request.finished" | "form.submitted")[],
        include_data: includeData,
        is_active: isActive,
        confirm_internal: confirmInternal,
      }
      if (initial) {
        await unwrap(api.PATCH("/api/integrations/destinations/{id}/", { params: { path: { id: initial.id } }, body }))
        return null
      }
      return unwrap(api.POST("/api/integrations/destinations/", { body }))
    },
    onSuccess: (created) => {
      invalidate()
      if (created) onSecret(created.secret)
      else onClose()
    },
    onError: (e) => {
      if (e instanceof ApiError && e.code === "internal_destination_confirmation_required") setNeedConfirm(true)
      toast.error(errorMessage(e))
    },
  })
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{initial ? "ویرایش مقصد وب‌هوک" : "مقصد وب‌هوک تازه"}</DialogTitle>
          <DialogDescription>
            نیک‌یار رویدادها را با امضای HMAC به این نشانی می‌فرستد. ترتیب رسیدن تضمین نمی‌شود و ارسال دست‌کم یک بار است؛ گیرنده با شناسه‌ی یکتای رویداد تکرار را حذف کند.
          </DialogDescription>
        </DialogHeader>
        <div className="grid gap-4">
          <div className="grid gap-1.5">
            <Label htmlFor="dest-name">نام</Label>
            <Input id="dest-name" value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="dest-url">نشانی مقصد</Label>
            <Input id="dest-url" dir="ltr" className="text-start" value={url} onChange={(e) => setUrl(e.target.value)} />
            <p className="text-2xs text-muted-foreground">
              فقط http یا https و بدون نام کاربری در نشانی. نشانی خود سرور نیک‌یار و فراداده‌ی ابری همیشه بسته است و پاسخ تغییرمسیر دنبال نمی‌شود.
            </p>
          </div>
          {(needConfirm || confirmInternal) && (
            <Alert>
              <TriangleAlert />
              <AlertTitle>مقصد داخل شبکه‌ی سازمان</AlertTitle>
              <AlertDescription>
                این نشانی داخل شبکه‌ی سازمان است و نیک‌یار به آن درخواست می‌فرستد. مطمئن شوید این همان نرم‌افزار مقصد است، نه نشانی دیگری در شبکه‌ی داخلی.
              </AlertDescription>
            </Alert>
          )}
          <label className="flex items-center gap-2 text-xs">
            <Checkbox checked={confirmInternal} onCheckedChange={(v) => setConfirmInternal(v === true)} />
            تأیید می‌کنم مقصد داخل شبکه‌ی سازمان است و ارسال به آن را می‌خواهم.
          </label>
          <fieldset className="grid gap-2">
            <legend className="text-xs font-medium">رویدادها</legend>
            {options.events.map((ev) => (
              <label key={ev.code} className="flex items-center gap-2 text-xs">
                <Checkbox
                  checked={events.includes(ev.code)}
                  onCheckedChange={() => setEvents(events.includes(ev.code) ? events.filter((v) => v !== ev.code) : [...events, ev.code])}
                />
                {ev.label}
              </label>
            ))}
          </fieldset>
          <div className="flex items-center gap-2">
            <Switch id="dest-data" checked={includeData} onCheckedChange={setIncludeData} />
            <Label htmlFor="dest-data">همراه داده‌ی فرم</Label>
          </div>
          {includeData && (
            <Alert>
              <TriangleAlert />
              <AlertTitle>داده‌ی فرم بیرون می‌رود</AlertTitle>
              <AlertDescription>
                با این گزینه همه‌ی داده‌ی فرم (مبلغ، اطلاعات شخصی و مانند آن) در پیام وب‌هوک به این مقصد فرستاده می‌شود. پیش‌فرض خاموش است و فقط شماره و وضعیت می‌رود.
              </AlertDescription>
            </Alert>
          )}
          <div className="flex items-center gap-2">
            <Switch id="dest-active" checked={isActive} onCheckedChange={setIsActive} />
            <Label htmlFor="dest-active">فعال</Label>
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>
            انصراف
          </Button>
          <Button onClick={() => save.mutate()} disabled={!name || !url || events.length === 0 || save.isPending}>
            {initial ? "ذخیره" : "ساخت مقصد"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

function DestinationsSection({ destinations, options, enabled }: { destinations: Destination[]; options: Options; enabled: boolean }) {
  const invalidate = useInvalidate()
  const [adding, setAdding] = React.useState(false)
  const [editing, setEditing] = React.useState<Destination | null>(null)
  const [shownSecret, setShownSecret] = React.useState<string | null>(null)
  const eventLabel = (code: string) => options.events.find((e) => e.code === code)?.label ?? code
  const rotate = useMutation({
    mutationFn: (id: number) => unwrap(api.POST("/api/integrations/destinations/{id}/rotate-secret/", { params: { path: { id } } })),
    onSuccess: (created) => {
      invalidate()
      setShownSecret(created.secret)
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const remove = useMutation({
    mutationFn: (id: number) => unwrap(api.DELETE("/api/integrations/destinations/{id}/", { params: { path: { id } } })),
    onSuccess: () => {
      invalidate()
      toast.success("مقصد حذف شد.")
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  return (
    <Section
      title="مقصدهای وب‌هوک"
      description="راز امضا فقط هنگام ساخت و چرخش نشان داده می‌شود. داده‌ی فرم پیش‌فرض در پیام وب‌هوک نیست و برای هر مقصد جدا روشن می‌شود. اقدام «فراخوانی بیرونی» طراح فرایند هم از همین مقصدها انتخاب می‌کند و فقط فیلدهای نگاشت‌شده در همان اقدام را می‌فرستد."
      actions={
        <Button onClick={() => setAdding(true)} disabled={!enabled}>
          <Plus /> مقصد تازه
        </Button>
      }
    >
      {!enabled && <p className="mb-3 text-2xs text-muted-foreground">برای ساخت مقصد اول اتصال بیرونی را روشن کنید.</p>}
      {destinations.length === 0 ? (
        <p className="text-xs text-muted-foreground">مقصدی ساخته نشده است.</p>
      ) : (
        <ul className="divide-y">
          {destinations.map((d) => (
            <li key={d.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
              <span className="text-xs font-medium">{d.name}</span>
              <span dir="ltr" className="text-2xs text-muted-foreground">
                {d.url}
              </span>
              {d.is_active ? <StatusBadge tone="success">فعال</StatusBadge> : <StatusBadge tone="neutral">غیرفعال</StatusBadge>}
              {d.is_internal && <StatusBadge tone="warning">داخلی</StatusBadge>}
              {d.include_data && <StatusBadge tone="warning">همراه داده</StatusBadge>}
              <span className="text-2xs text-muted-foreground">{d.events.map(eventLabel).join("، ")}</span>
              <span className="ms-auto flex gap-1.5">
                <Button variant="outline" size="sm" onClick={() => setEditing(d)}>
                  ویرایش
                </Button>
                <Button variant="outline" size="sm" onClick={() => rotate.mutate(d.id)} disabled={rotate.isPending}>
                  <KeyRound /> چرخش راز
                </Button>
                <Button variant="outline" size="sm" onClick={() => remove.mutate(d.id)} disabled={remove.isPending} aria-label={`حذف مقصد ${d.name}`}>
                  <Trash2 /> حذف
                </Button>
              </span>
            </li>
          ))}
        </ul>
      )}
      {adding && (
        <DestinationDialog
          options={options}
          onClose={() => setAdding(false)}
          onSecret={(secret) => {
            setAdding(false)
            setShownSecret(secret)
          }}
        />
      )}
      {editing && <DestinationDialog options={options} initial={editing} onClose={() => setEditing(null)} onSecret={() => setEditing(null)} />}
      {shownSecret && <SecretDialog title="راز امضای وب‌هوک" value={shownSecret} onClose={() => setShownSecret(null)} />}
    </Section>
  )
}

function DeliveriesSection({ deliveries, options }: { deliveries: Delivery[]; options: Options }) {
  const invalidate = useInvalidate()
  const [filter, setFilter] = React.useState("all")
  const eventLabel = (code: string) => options.events.find((e) => e.code === code)?.label ?? code
  const resend = useMutation({
    mutationFn: (id: number) => unwrap(api.POST("/api/integrations/deliveries/{id}/resend/", { params: { path: { id } } })),
    onSuccess: () => {
      invalidate()
      toast.success("ارسال دوباره در صف نشست.")
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const rows = deliveries.filter((d) => filter === "all" || d.status === filter)
  return (
    <Section
      title="سابقه‌ی ارسال وب‌هوک"
      description="هر ارسال با وضعیت، کد پاسخ و شمار تلاش. ارسال ناموفق را پس از درست‌شدن مقصد دستی دوباره بفرستید؛ شناسه‌ی رویداد همان قبلی می‌ماند."
      actions={
        <Select value={filter} onValueChange={setFilter}>
          <SelectTrigger aria-label="فیلتر وضعیت ارسال" className="w-36">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">همه</SelectItem>
            <SelectItem value="queued">در صف ارسال</SelectItem>
            <SelectItem value="delivered">رسیده</SelectItem>
            <SelectItem value="failed">ناموفق</SelectItem>
          </SelectContent>
        </Select>
      }
    >
      {rows.length === 0 ? (
        <p className="text-xs text-muted-foreground">ارسالی ثبت نشده است.</p>
      ) : (
        <ul className="divide-y">
          {rows.map((d) => (
            <li key={d.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
              <span className="text-xs font-medium">{eventLabel(d.event_type)}</span>
              <span className="text-2xs text-muted-foreground">به {d.destination_name}</span>
              <StatusBadge tone={DELIVERY_STATUS[d.status].tone}>{DELIVERY_STATUS[d.status].label}</StatusBadge>
              <span className="text-2xs text-muted-foreground">
                {formatDateTime(d.created_at)} · تلاش {formatNumber(d.attempts)}
                {d.last_status_code ? ` · پاسخ ${formatNumber(d.last_status_code)}` : ""}
                {d.next_attempt_at && d.status === "queued" ? ` · تلاش بعدی ${formatDateTime(d.next_attempt_at)}` : ""}
              </span>
              {d.last_error && <span className="text-2xs text-destructive">{d.last_error}</span>}
              {d.status !== "queued" && (
                <span className="ms-auto">
                  <Button variant="outline" size="sm" onClick={() => resend.mutate(d.id)} disabled={resend.isPending}>
                    <Send /> ارسال دوباره
                  </Button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </Section>
  )
}

function CallsSection({ calls }: { calls: ExternalCall[] }) {
  const invalidate = useInvalidate()
  const [filter, setFilter] = React.useState("all")
  const resend = useMutation({
    mutationFn: (id: number) => unwrap(api.POST("/api/integrations/calls/{id}/resend/", { params: { path: { id } } })),
    onSuccess: () => {
      invalidate()
      toast.success("ارسال دوباره در صف نشست.")
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const rows = calls.filter((c) => filter === "all" || c.status === filter)
  return (
    <Section
      title="سابقه‌ی فراخوانی بیرونی فرایندها"
      description="اقدام «فراخوانی بیرونی» طراح فرایند در پس‌زمینه اجرا می‌شود و درخواست منتظرش نمی‌ماند. فراخوانی ناموفق را پس از درست‌شدن مقصد دستی دوباره بفرستید؛ شناسه‌ی فراخوانی همان قبلی می‌ماند."
      actions={
        <Select value={filter} onValueChange={setFilter}>
          <SelectTrigger aria-label="فیلتر وضعیت فراخوانی" className="w-36">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">همه</SelectItem>
            <SelectItem value="queued">در صف ارسال</SelectItem>
            <SelectItem value="delivered">رسیده</SelectItem>
            <SelectItem value="failed">ناموفق</SelectItem>
          </SelectContent>
        </Select>
      }
    >
      {rows.length === 0 ? (
        <p className="text-xs text-muted-foreground">فراخوانی‌ای ثبت نشده است.</p>
      ) : (
        <ul className="divide-y">
          {rows.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5">
              <span className="text-xs font-medium">{c.title || "فراخوانی بیرونی"}</span>
              <span className="text-2xs text-muted-foreground">
                {c.process_title}
                {c.request_number ? ` · ${c.request_number}` : ""} · به {c.destination_name}
              </span>
              <StatusBadge tone={DELIVERY_STATUS[c.status].tone}>{DELIVERY_STATUS[c.status].label}</StatusBadge>
              <span className="text-2xs text-muted-foreground">
                {formatDateTime(c.created_at)} · تلاش {formatNumber(c.attempts)}
                {c.last_status_code ? ` · پاسخ ${formatNumber(c.last_status_code)}` : ""}
                {c.next_attempt_at && c.status === "queued" ? ` · تلاش بعدی ${formatDateTime(c.next_attempt_at)}` : ""}
              </span>
              {c.last_error && <span className="text-2xs text-destructive">{c.last_error}</span>}
              {c.status !== "queued" && (
                <span className="ms-auto">
                  <Button variant="outline" size="sm" onClick={() => resend.mutate(c.id)} disabled={resend.isPending}>
                    <Send /> ارسال دوباره
                  </Button>
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
    </Section>
  )
}

export default function IntegrationsPage() {
  const config = useQuery({ queryKey: [...KEY, "config"], queryFn: () => unwrap(api.GET("/api/integrations/config/")) })
  const options = useQuery({ queryKey: [...KEY, "options"], queryFn: () => unwrap(api.GET("/api/integrations/options/")) })
  const keys = useQuery({ queryKey: [...KEY, "keys"], queryFn: () => unwrap(api.GET("/api/integrations/keys/")) })
  const destinations = useQuery({ queryKey: [...KEY, "destinations"], queryFn: () => unwrap(api.GET("/api/integrations/destinations/")) })
  const deliveries = useQuery({
    queryKey: [...KEY, "deliveries"],
    queryFn: () => unwrap(api.GET("/api/integrations/deliveries/")),
    refetchInterval: (q) => (q.state.data?.some((d) => d.status === "queued") ? 5000 : false),
  })
  const calls = useQuery({
    queryKey: [...KEY, "calls"],
    queryFn: () => unwrap(api.GET("/api/integrations/calls/")),
    refetchInterval: (q) => (q.state.data?.some((c) => c.status === "queued") ? 5000 : false),
  })
  const loading = config.isPending || options.isPending || keys.isPending || destinations.isPending || deliveries.isPending || calls.isPending
  const error = config.error ?? options.error ?? keys.error ?? destinations.error ?? deliveries.error ?? calls.error
  return (
    <>
      <PageHeader
        title="اتصال بیرونی"
        description="کلید API، وب‌هوک و فراخوانی بیرونی فرایندها برای نرم‌افزارهای دیگر سازمان؛ پیش‌فرض خاموش است و تا روشن‌کردن هیچ مسیر بیرونی باز نیست."
        breadcrumbs={[{ label: "مدیریت سامانه" }]}
      />
      {loading ? (
        <p className="text-xs text-muted-foreground">در حال بارگذاری…</p>
      ) : error || !config.data || !options.data ? (
        <Alert variant="destructive">
          <AlertTitle>بارگذاری نشد</AlertTitle>
          <AlertDescription>{errorMessage(error)}</AlertDescription>
        </Alert>
      ) : (
        <div className="grid gap-4">
          <ConfigSection key={JSON.stringify(config.data)} config={config.data} />
          <KeysSection keys={keys.data ?? []} options={options.data} enabled={config.data.enabled} />
          <DestinationsSection destinations={destinations.data ?? []} options={options.data} enabled={config.data.enabled} />
          <DeliveriesSection deliveries={deliveries.data ?? []} options={options.data} />
          <CallsSection calls={calls.data ?? []} />
        </div>
      )}
    </>
  )
}
