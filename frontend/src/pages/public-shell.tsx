import * as React from "react"
import { useBranding } from "@/app/branding"
import { BrandMark } from "@/components/layout/brand-mark"

/** صفحه‌ی عمومی نمایه نشود (سرآیند هم از سرور می‌آید؛ متا برای اطمینان دوم). */
function useNoIndex() {
  React.useEffect(() => {
    const meta = document.createElement("meta")
    meta.name = "robots"
    meta.content = "noindex, nofollow"
    document.head.appendChild(meta)
    return () => meta.remove()
  }, [])
}

export function PublicShell({ title, children }: { title: string; children: React.ReactNode }) {
  const orgName = useBranding().name
  useNoIndex()
  return (
    <main className="flex min-h-svh items-center justify-center bg-background p-6">
      <div className="flex w-full max-w-sm flex-col gap-4">
        <div className="flex flex-col items-start">
          <BrandMark className="mb-3 size-12 rounded-lg text-xl" />
          {orgName && <p className="mb-1 text-sm font-semibold text-primary">{orgName}</p>}
          <h1 className="text-lg font-bold">{title}</h1>
        </div>
        {children}
      </div>
    </main>
  )
}

export function Rows({ rows }: { rows: { label: string; value: string; tabular?: boolean }[] }) {
  return (
    <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1.5 rounded-lg border bg-card p-3 text-xs">
      {rows.map((row) => (
        <React.Fragment key={row.label}>
          <dt className="text-muted-foreground">{row.label}</dt>
          <dd className={row.tabular ? "font-medium tabular-nums" : "font-medium"}>{row.value}</dd>
        </React.Fragment>
      ))}
    </dl>
  )
}

