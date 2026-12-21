import { useQuery } from "@tanstack/react-query"
import { api, unwrap } from "@/lib/api/client"

export type DocumentKind = "request" | "submission" | "letter"

/** نشانی QR اصالت سند برای برگه‌ی چاپ؛ خالی با دلیل وقتی اصالت خاموش یا نشانی HTTPS نیست. */
export function useDocumentQr(kind: DocumentKind, id: string | number) {
  return useQuery({
    queryKey: ["public", "document", kind, String(id)],
    queryFn: () => unwrap(api.GET("/api/public/document/{kind}/{subject_id}/", { params: { path: { kind, subject_id: Number(id) } } })),
    staleTime: Infinity,
  })
}

