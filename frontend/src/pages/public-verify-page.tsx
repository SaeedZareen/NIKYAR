import { useParams } from "react-router"
import { useQuery } from "@tanstack/react-query"
import { CircleCheck, CircleSlash } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Spinner } from "@/components/ui/spinner"
import { api, errorMessage, unwrap } from "@/lib/api/client"
import { toFaDigits } from "@/lib/format"
import { formatDate } from "@/lib/jalali"
import { PublicShell, Rows } from "./public-shell"

/**
 * اصالت سند چاپی (6.9): مقصد QR روی کاغذ. فقط نوع و شماره و تاریخ و وضعیت اعتبار،
 * با محدودیت صادقانه‌ی QR روی خود صفحه.
 */
export default function PublicVerifyPage() {
  const { token = "" } = useParams()
  const verify = useQuery({
    queryKey: ["public", "verify", token],
    queryFn: () => unwrap(api.GET("/api/public/verify/{token}/", { params: { path: { token } } })),
    retry: false,
  })
  const data = verify.data
  return (
    <PublicShell title="اصالت سند">
      {verify.isPending ? (
        <Spinner />
      ) : verify.error || !data ? (
        <Alert variant="destructive">
          <CircleSlash />
          <AlertDescription>{errorMessage(verify.error)}</AlertDescription>
        </Alert>
      ) : (
        <>
          <Alert variant={data.validity === "valid" ? "default" : "destructive"}>
            {data.validity === "valid" ? <CircleCheck className="text-success" /> : <CircleSlash />}
            <AlertDescription>{data.validity === "valid" ? "این سند در سامانه‌ی سازمان ثبت شده و معتبر است." : "این سند باطل شده است."}</AlertDescription>
          </Alert>
          <Rows
            rows={[
              { label: "نوع سند", value: data.document_type },
              ...(data.number ? [{ label: "شماره", value: toFaDigits(data.number), tabular: true }] : []),
              { label: "تاریخ صدور", value: data.issued_on ? formatDate(data.issued_on) : "—", tabular: true },
              { label: "وضعیت اعتبار", value: data.validity_label },
            ]}
          />
          <p className="text-2xs leading-5 text-muted-foreground">{data.limitation}</p>
        </>
      )}
    </PublicShell>
  )
}
