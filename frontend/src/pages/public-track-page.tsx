import * as React from "react"
import { useMutation } from "@tanstack/react-query"
import { CircleSlash, Search } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Spinner } from "@/components/ui/spinner"
import { api, errorMessage, unwrap } from "@/lib/api/client"
import { toFaDigits } from "@/lib/format"
import { formatDateTime } from "@/lib/jalali"
import { formatTrackingCode } from "@/lib/public-code"
import { PublicShell, Rows } from "./public-shell"

/**
 * پیگیری عمومی درخواست (6.9): متقاضی کد ۲۰ نویسه‌ای را وارد می‌کند و فقط وضعیت کلی
 * را می‌بیند؛ نام و فیلد و مبلغ و مرحله در پاسخ سرور نیست.
 */
export default function PublicTrackPage() {
  const [code, setCode] = React.useState("")
  const track = useMutation({
    mutationFn: (value: string) => unwrap(api.POST("/api/public/track/", { body: { code: value } })),
  })
  const data = track.data
  return (
    <PublicShell title="پیگیری درخواست">
      <form
        className="flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          track.mutate(code.trim())
        }}
      >
        <label className="flex flex-col gap-1.5 text-xs font-medium" htmlFor="tracking-code">
          کد پیگیری
          <Input
            id="tracking-code"
            dir="ltr"
            autoComplete="off"
            placeholder="XXXX-XXXX-XXXX-XXXX-XXXX"
            value={code}
            onChange={(e) => setCode(formatTrackingCode(e.target.value))}
            className="text-center tracking-widest"
          />
        </label>
        <Button type="submit" disabled={track.isPending || !code.trim()}>
          {track.isPending ? <Spinner /> : <Search />}
          پیگیری
        </Button>
      </form>
      {track.error && (
        <Alert variant="destructive">
          <CircleSlash />
          <AlertDescription>{errorMessage(track.error)}</AlertDescription>
        </Alert>
      )}
      {data && !track.error && (
        <Rows
          rows={[
            { label: "درخواست", value: data.process_title },
            ...(data.number ? [{ label: "شماره", value: toFaDigits(data.number), tabular: true }] : []),
            { label: "تاریخ ثبت", value: formatDateTime(data.submitted_at), tabular: true },
            { label: "وضعیت", value: data.status_label },
            { label: "آخرین تغییر", value: formatDateTime(data.updated_at), tabular: true },
          ]}
        />
      )}
      <p className="text-2xs text-muted-foreground">کد پیگیری را فقط خودتان نگه دارید؛ هر کس آن را داشته باشد وضعیت کلی درخواست را می‌بیند.</p>
    </PublicShell>
  )
}

