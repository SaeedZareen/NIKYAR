import QRCode from "react-qr-code"

/**
 * QR اصالت روی برگه‌ی چاپ (6.9): تولید سمت مرورگر، بی فراخوانی بیرونی زیر CSP.
 * نشانی زیر QR به‌صورت متن می‌آید تا جعل دامنه با چشم دیده شود. دلیل چاپ‌نشدن
 * فقط در پیش‌نمایش دیده می‌شود، نه روی کاغذ.
 */
export function DocumentQr({ url, reason }: { url?: string; reason?: string }) {
  if (!url) {
    return reason ? <p className="text-2xs text-muted-foreground print:hidden">{reason}</p> : null
  }
  return (
    <figure className="flex items-center gap-3 break-inside-avoid">
      <div className="shrink-0 bg-white p-1.5" role="img" aria-label="کد QR اصالت سند">
        <QRCode value={url} size={88} />
      </div>
      <figcaption className="flex min-w-0 flex-col gap-1 text-2xs leading-5">
        <span className="font-semibold">اصالت سند را با این کد بررسی کنید.</span>
        <span dir="ltr" className="break-all text-start tabular-nums">
          {url}
        </span>
        <span className="text-muted-foreground">این کد ثبت شماره و تاریخ سند در سامانه را نشان می‌دهد، نه اصل بودن کاغذ را.</span>
      </figcaption>
    </figure>
  )
}
