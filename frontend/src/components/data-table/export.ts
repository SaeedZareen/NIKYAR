import type { Row, RowData } from "@tanstack/react-table"
import type { DataTableFeatures, DataTableInstance } from "./use-data-table"

/** خانه‌ی CSV؛ متنی که با = + @ یا - (جز عدد منفی) آغاز شود با ' پیشوند می‌گیرد تا اکسل آن را فرمول اجرا نکند. */
export function csvCell(value: unknown): string {
  const raw = value == null ? "" : String(value)
  const s = /^[=+@\t\r]|^-(?!\d+([.,]\d+)?$)/.test(raw) ? `'${raw}` : raw
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s
}

/**
 * نام فایل خروجی (بسته‌ی اصلاحی ۱۷): کرومیوم نام فارسی پیوند دانلود را گم می‌کند و «download» می‌دهد،
 * پس نام لاتین است: بخش لاتین عنوان اگر باشد، وگرنه nikyar-export، با تاریخ و ساعت تا خروجی‌ها قاطی نشوند.
 */
export function csvFileName(fileName: string, now = new Date()): string {
  const slug = fileName
    .replace(/\.csv$/i, "")
    .replace(/[^A-Za-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 60)
  const pad = (n: number) => String(n).padStart(2, "0")
  const stamp = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}-${pad(now.getHours())}${pad(now.getMinutes())}`
  return `${slug || "nikyar-export"}-${stamp}.csv`
}

/**
 * خروجی CSV با BOM (اکسل فارسی را درست باز می‌کند).
 * ردیف‌های انتخاب‌شده اگر باشند، وگرنه همه‌ی ردیف‌های فیلترشده و مرتب‌شده.
 */
export function exportTableToCsv<TData extends RowData>(table: DataTableInstance<TData>, fileName: string) {
  // فقط ستون‌های داده (ستون‌های نمایشی مثل انتخاب و عملیات مقداری ندارند).
  const columns = table.getVisibleLeafColumns().filter((c) => c.accessorFn)
  const selected = table.getSelectedRowModel().rows
  const rows: Row<DataTableFeatures, TData>[] = selected.length ? selected : table.getPrePaginatedRowModel().rows
  const lines = [
    columns.map((c) => csvCell(c.columnDef.meta?.label ?? c.id)).join(","),
    ...rows.map((row) =>
      columns
        .map((c) => {
          const exportValue = c.columnDef.meta?.exportValue
          return csvCell(exportValue ? exportValue(row.original) : row.getValue(c.id))
        })
        .join(",")
    ),
  ]
  const blob = new Blob(["﻿" + lines.join("\r\n")], { type: "text/csv;charset=utf-8" })
  const url = URL.createObjectURL(blob)
  // پیوند به سند وصل و آزادسازی نشانی با تأخیر است تا مرورگر نام فایل را گم نکند (دانلود بی‌نام).
  const a = Object.assign(document.createElement("a"), { href: url, download: csvFileName(fileName) })
  document.body.append(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
