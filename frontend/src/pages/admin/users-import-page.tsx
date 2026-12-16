import * as React from "react"
import { useNavigate } from "react-router"
import { useMutation, useQueryClient } from "@tanstack/react-query"
import { Download, Eye, Upload } from "lucide-react"
import { toast } from "sonner"
import { columnHelper, DataTable, useDataTable, useTableView, type DataTableColumn } from "@/components/data-table"
import { FilePicker } from "@/components/files/file-picker"
import { FormGrid } from "@/components/form/form-grid"
import { PageHeader } from "@/components/layout/page-header"
import { Section } from "@/components/layout/section"
import { StatusBadge } from "@/components/status-badge"
import { Button } from "@/components/ui/button"
import { Field, FieldLabel } from "@/components/ui/field"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { api, errorMessage, unwrap, type Schemas } from "@/lib/api/client"
import { toFaDigits } from "@/lib/format"

type Inspect = Schemas["UserImportInspectResult"]
type Result = Schemas["UserImportResult"]
type Row = Schemas["UserImportRow"]
const IGNORE = "__ignore__"

/** فرم چندبخشی ورود: فایل، نگاشت ستون‌ها و commit (پیش‌نمایش یا ثبت). */
function multipart(file: File, mapping?: Record<string, string>, commit?: boolean) {
  return () => {
    const data = new FormData()
    data.append("file", file)
    if (mapping) data.append("mapping", JSON.stringify(mapping))
    if (commit !== undefined) data.append("commit", String(commit))
    return data
  }
}

/**
 * «ورود حساب‌ها از اکسل» (روز اول سازمان): هر ردیف یک حساب با سمت، نقش و گذرواژه‌ی موقت می‌سازد و با
 * کد پرسنلی/کد ملی/موبایل به پرونده‌ی پرسنلی وصل می‌شود. پیش‌نمایش خطای هر ردیف و ردیف‌های ردشده
 * به‌علت سقف لایسنس را پیش از ثبت نشان می‌دهد؛ حساب موجود به‌روز نمی‌شود.
 */
export default function UsersImportPage() {
  const qc = useQueryClient()
  const navigate = useNavigate()
  const [file, setFile] = React.useState<File | null>(null)
  const [inspect, setInspect] = React.useState<Inspect | null>(null)
  const [mapping, setMapping] = React.useState<Record<string, string>>({})
  const [result, setResult] = React.useState<Result | null>(null)

  const read = useMutation({
    mutationFn: (f: File) => unwrap(api.POST("/api/auth/users/import/inspect/", { body: { file: "" }, bodySerializer: multipart(f) })),
    onSuccess: (data) => {
      setInspect(data)
      setMapping(data.suggested)
      setResult(null)
    },
    onError: (e) => {
      setInspect(null)
      toast.error(errorMessage(e))
    },
  })
  const run = useMutation({
    mutationFn: (commit: boolean) =>
      unwrap(api.POST("/api/auth/users/import/", { body: { file: "", mapping: {}, commit }, bodySerializer: multipart(file as File, mapping, commit) })),
    onSuccess: (data, commit) => {
      if (!commit) return setResult(data)
      qc.invalidateQueries({ queryKey: ["users"] })
      toast.success(`${toFaDigits(data.counts.create)} حساب کاربری ساخته شد.`)
      navigate("/admin/users")
    },
    onError: (e) => toast.error(errorMessage(e)),
  })
  const choose = (f: File | null) => {
    setFile(f)
    setResult(null)
    if (f) read.mutate(f)
    else setInspect(null)
  }
  const setColumn = (header: string, key: string) => {
    setResult(null)
    setMapping((m) => {
      const next = { ...m }
      if (key === IGNORE) delete next[header]
      else next[header] = key
      return next
    })
  }

  return (
    <>
      <PageHeader
        title="ورود حساب‌ها از اکسل"
        description="هر ردیف یک حساب کاربری با سمت سازمانی، نقش و گذرواژه‌ی موقت (تغییر اجباری در ورود اول) می‌سازد و با کد پرسنلی، کد ملی یا موبایل به پرونده‌ی پرسنلی وصل می‌شود. نام کاربری یا موبایل موجود رد می‌شود و حساب موجود به‌روز نمی‌شود. پیش‌نمایش، خطای هر ردیف و ردیف‌های ردشده به‌علت سقف لایسنس را پیش از ثبت نشان می‌دهد."
        breadcrumbs={[{ label: "کاربران", to: "/admin/users" }]}
        actions={
          <Button asChild variant="outline">
            <a href="/api/auth/users/import/template/" download>
              <Download /> فایل نمونه
            </a>
          </Button>
        }
      />
      <Section title="فایل" description="فایل اکسل (xlsx) یا CSV با یک ردیف سرستون؛ حداکثر ۲۰۰۰ ردیف. فایل نمونه سرستون‌ها و برگه‌ی راهنمای سمت‌ها و نقش‌های سازمان را دارد.">
        <FilePicker id="users-import-file" value={file} onChange={choose} accept=".xlsx,.csv" label="انتخاب فایل اکسل" />
      </Section>
      {inspect && (
        <Section
          title="نگاشت ستون‌ها"
          description="برای هر ستون فایل، فیلد حساب را انتخاب کنید؛ ستون‌هایی که عنوانشان با عنوان فیلد یکی است خودکار نگاشت شده‌اند. «نام»، «نام خانوادگی» و «گذرواژه‌ی موقت» و دست‌کم یکی از «نام کاربری» یا «موبایل» لازم‌اند."
          meta={`${toFaDigits(inspect.row_count)} ردیف`}
          actions={
            <Button onClick={() => run.mutate(false)} disabled={run.isPending}>
              <Eye /> پیش‌نمایش
            </Button>
          }
        >
          <FormGrid columns={3}>
            {inspect.headers.map((header, i) => (
              <Field key={`${header}-${i}`}>
                <FieldLabel htmlFor={`map-${i}`}>{header}</FieldLabel>
                <Select value={mapping[header] ?? IGNORE} onValueChange={(v) => setColumn(header, v)}>
                  <SelectTrigger id={`map-${i}`} className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value={IGNORE}>نادیده گرفته شود</SelectItem>
                    {inspect.columns.map((c) => (
                      <SelectItem key={c.key} value={c.key}>
                        {c.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </Field>
            ))}
          </FormGrid>
        </Section>
      )}
      {result && <Preview result={result} onCommit={() => run.mutate(true)} busy={run.isPending} />}
    </>
  )
}

const col = columnHelper<Row>()

function Preview({ result, onCommit, busy }: { result: Result; onCommit: () => void; busy: boolean }) {
  const columns = React.useMemo<DataTableColumn<Row>[]>(
    () => [
      col.accessor("row", { header: "ردیف", meta: { label: "ردیف" }, cell: (c) => <span className="tabular-nums">{toFaDigits(c.getValue())}</span> }),
      col.accessor("name", { header: "نام", meta: { label: "نام", primary: true }, cell: (c) => c.getValue() || "—" }),
      col.accessor("username", { header: "نام کاربری", meta: { label: "نام کاربری" }, cell: (c) => <bdi dir="ltr">{c.getValue() || "—"}</bdi> }),
      col.accessor("action", {
        header: "نتیجه",
        meta: { label: "نتیجه" },
        cell: (c) =>
          c.getValue() === "create" ? <StatusBadge tone="success">حساب تازه</StatusBadge> : <StatusBadge tone="destructive">خطا</StatusBadge>,
      }),
      col.accessor("link_note", {
        header: "اتصال به پرونده",
        enableSorting: false,
        meta: { label: "اتصال به پرونده", wrap: true },
        cell: (c) => <span className="text-muted-foreground">{c.getValue() || "—"}</span>,
      }),
      col.accessor(
        (r) =>
          Object.entries(r.errors ?? {})
            .map(([k, v]) => `${k}: ${v}`)
            .join("؛ "),
        {
          id: "errors",
          header: "خطاها",
          enableSorting: false,
          meta: { label: "خطاها", wrap: true },
          cell: (c) => <span className="text-destructive">{c.getValue()}</span>,
        }
      ),
    ],
    []
  )
  const view = useTableView("users-import-preview", { defaultSort: "row" })
  const table = useDataTable({ view, columns, data: result.rows, getRowId: (r) => String(r.row) })
  const { create, error, over_capacity } = result.counts
  const { max_users, active_users, capacity_left } = result.license
  return (
    <Section
      title="پیش‌نمایش"
      description={`سقف کاربران فعال لایسنس ${toFaDigits(max_users)} نفر است؛ ${toFaDigits(active_users)} کاربر فعال و ${toFaDigits(capacity_left)} جای خالی هست.${over_capacity ? ` ${toFaDigits(over_capacity)} ردیف به‌علت پر بودن سقف رد می‌شوند و ثبت نمی‌شوند.` : ""}`}
      meta={`${toFaDigits(create)} حساب تازه، ${toFaDigits(error)} خطا`}
      actions={
        <Button onClick={onCommit} disabled={busy || create === 0}>
          <Upload /> ثبت {toFaDigits(create)} حساب درست
        </Button>
      }
    >
      <DataTable table={table} view={view} caption="پیش‌نمایش ورود حساب‌ها" compact exportFileName="پیش‌نمایش ورود حساب‌ها" empty={{ title: "ردیفی در فایل نیست" }} />
    </Section>
  )
}
