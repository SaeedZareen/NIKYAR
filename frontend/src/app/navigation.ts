// ساختار منوی اصلی. هر مورد مجوز لازم را اعلام می‌کند و فقط به کاربر دارای مجوز نمایش داده می‌شود.
// ماژول‌ها گروه خودشان را دارند (منابع انسانی) و با پرچم نشست خود (`flag:…`) دیده می‌شوند.
import type { LucideIcon } from "lucide-react"
import { Bell, Cable, ChartColumn, ChartPie, IdCard, UserRoundCheck, FileCog, FilePlus2, Inbox, ListTodo, Building2, ClipboardList, FileCheck, FileSpreadsheet, PencilRuler, KeyRound, UserRound, UserRoundCog, CalendarDays, Component, DatabaseBackup, HeartPulse, ListChecks, FormInput, History, LayoutDashboard, ListTree, PackageCheck, Settings, ShieldCheck, Table2, Users, Workflow } from "lucide-react"
import { isAllowed, type Access, type Viewer } from "./access"

export { isAllowed, type Access, type Viewer }

/** badge: شمارنده‌ی کنار مورد منو (tasks: کارهای منتظر کارتابل). quick: اولویت کاشی پیشخوان (کمتر یعنی جلوتر). */
type NavItem = { title: string; url: string; icon: LucideIcon; access?: Access; keywords?: string; badge?: "tasks"; quick?: number }
type NavGroup = { title: string; items: NavItem[]; collapsed?: boolean }

const navigation: NavGroup[] = [
  {
    title: "کار من",
    items: [
      { title: "پیشخوان", url: "/", icon: LayoutDashboard, keywords: "خانه صفحه‌ی اصلی" },
      { title: "کارتابل", url: "/tasks", icon: Inbox, keywords: "کار منتظر تأیید گردش کار جانشینی گروهی", badge: "tasks", quick: 1 },
      { title: "درخواست جدید", url: "/requests/new", icon: FilePlus2, keywords: "درخواست فرایند ثبت شروع پیش‌نویس گردش کار", quick: 2 },
      { title: "درخواست‌های من", url: "/requests", icon: ListTodo, keywords: "پیگیری درخواست وضعیت مرحله لغو چاپ", quick: 3 },
      { title: "فرم‌ها", url: "/forms", icon: ClipboardList, keywords: "فرم درخواست پر کردن پیش‌نویس", quick: 4 },
      { title: "ثبت‌های من", url: "/forms/mine", icon: FileCheck, keywords: "ثبت فرم پیش‌نویس رسید پیگیری", quick: 5 },
      { title: "ثبت‌های فرم‌ها", url: "/forms/reports", icon: FileSpreadsheet, access: "forms-viewer", keywords: "گزارش ثبت فرم خروجی CSV اکسل چاپ", quick: 9 },
      { title: "اعلان‌ها", url: "/notifications", icon: Bell, keywords: "اعلان پیام زنگوله", quick: 6 },
      { title: "حساب من", url: "/account", icon: UserRound, keywords: "گذرواژه امضا جانشین پروفایل", quick: 10 },
    ],
  },
  {
    title: "فرم‌ساز و فرایندساز",
    items: [
      { title: "طراحی فرم‌ها", url: "/forms/design", icon: PencilRuler, access: "forms.design", keywords: "فرم‌ساز طراح فرم ساخت فرم انتشار الگو" },
      { title: "مدیریت درخواست‌ها", url: "/workflow/requests", icon: FileCog, access: "workflow-manager", keywords: "مدیریت درخواست ارجاع دوباره لغو شروع دوباره دیرکرد بی‌گیرنده" },
      { title: "گزارش عملکرد", url: "/workflow/performance", icon: ChartColumn, access: "workflow-manager", keywords: "گزارش عملکرد گلوگاه زمان مرحله بار کاری دیرکرد نمودار" },
      { title: "طراحی فرایندها", url: "/workflow/design", icon: Workflow, access: "workflow.design", keywords: "فرایندساز گردش کار مرحله تأیید BPMN" },
      { title: "فرایندهای آماده", url: "/workflow/ready", icon: PackageCheck, access: "workflow.design", keywords: "فرایند آماده مرخصی مأموریت اضافه‌کار دورکاری تردد شیفت فعال‌سازی", quick: 11 },
    ],
  },
  {
    title: "منابع انسانی",
    items: [
      { title: "پرونده‌ی من", url: "/hr/me", icon: UserRoundCheck, access: "flag:hr_self", keywords: "پرونده پرسنلی من مشخصات سوابق", quick: 7 },
      { title: "پرونده‌های پرسنلی", url: "/hr/employees", icon: IdCard, access: "flag:hr_viewer", keywords: "کارمند پرسنل پرونده کارگزینی کد پرسنلی", quick: 8 },
      { title: "گزارش نیروی انسانی", url: "/hr/report", icon: ChartPie, access: "flag:hr_viewer", keywords: "گزارش آمار کارکنان واحد جنسیت سن تحصیلات ورود خروج مدارک اعتبار نمودار" },
    ],
  },
  {
    title: "سازمان و کاربران",
    items: [
      { title: "کاربران", url: "/admin/users", icon: Users, access: "accounts.users.view", keywords: "کاربر حساب گذرواژه", quick: 12 },
      { title: "نقش‌ها و مجوزها", url: "/admin/roles", icon: ShieldCheck, access: "accounts.roles.manage", keywords: "نقش مجوز دسترسی" },
      { title: "ساختار سازمانی", url: "/admin/org", icon: Building2, access: "org.view", keywords: "واحد سمت چارت انتصاب" },
      { title: "جانشینی‌ها", url: "/admin/delegations", icon: UserRoundCog, access: "delegation.manage", keywords: "جانشین مرخصی نیابت" },
    ],
  },
  {
    title: "تنظیمات و تقویم",
    items: [
      { title: "تنظیمات", url: "/admin/settings", icon: Settings, access: "settings.manage", keywords: "تنظیمات سازمان مشخصات سال مالی شماره‌گذاری اعلان", quick: 13 },
      { title: "فهرست‌های پایه", url: "/admin/lookups", icon: ListTree, access: "lookups.manage", keywords: "فهرست مقدار پایه" },
      { title: "تقویم کاری", url: "/admin/calendar", icon: CalendarDays, access: "workcalendar.manage", keywords: "تعطیلات تقویم روز کاری" },
    ],
  },
  {
    title: "نگه‌داری سامانه",
    items: [
      { title: "سلامت سامانه", url: "/admin/health", icon: HeartPulse, access: "monitoring.view", keywords: "سلامت هشدار دیسک خطا به‌روزرسانی پایش" },
      { title: "پشتیبان‌گیری", url: "/admin/backups", icon: DatabaseBackup, access: "backup.manage", keywords: "پشتیبان بک‌آپ بازیابی" },
      { title: "کارهای سامانه", url: "/admin/jobs", icon: ListChecks, access: "jobs.manage", keywords: "کار زمان‌بندی پس‌زمینه" },
      { title: "سوابق تغییرات", url: "/admin/audit", icon: History, access: "audit.view", keywords: "سابقه لاگ تغییر" },
      { title: "ماژول‌ها و لایسنس", url: "/admin/license", icon: KeyRound, access: "license.manage", keywords: "لایسنس مجوز ماژول اعتبار" },
      { title: "اتصال بیرونی", url: "/admin/integrations", icon: Cable, access: "integrations.manage", keywords: "کلید API وب‌هوک اتصال نرم‌افزار دیگر" },
    ],
  },
  {
    // راهنمای توسعه، فقط برای مدیر سامانه؛ پیش‌فرض بسته
    title: "کیت رابط کاربری",
    collapsed: true,
    items: [
      { title: "جدول داده", url: "/ui-kit/data-table", icon: Table2, access: "superuser", keywords: "جدول فهرست گرید" },
      { title: "اجزای فرم", url: "/ui-kit/forms", icon: FormInput, access: "superuser", keywords: "فرم فیلد ورودی تاریخ" },
      { title: "اجزای پایه", url: "/ui-kit/components", icon: Component, access: "superuser", keywords: "دکمه پنجره اعلان" },
    ],
  },
]

/** مورد منو برای نشانی فعلی: دقیق‌ترین پیوند (طولانی‌ترین پیشوند)؛ «/forms/design/۵» مال «طراحی فرم‌ها» است نه «فرم‌ها». */
export function activeUrl(pathname: string): string | undefined {
  const urls = navigation.flatMap((g) => g.items.map((i) => i.url))
  return urls
    .filter((u) => (u === "/" ? pathname === "/" : pathname === u || pathname.startsWith(`${u}/`)))
    .sort((a, b) => b.length - a.length)[0]
}

/** منوی قابل دسترس برای کاربر فعلی (گروه‌های خالی حذف می‌شوند). */
export function visibleNavigation(user: Viewer, can: (permission: string) => boolean): NavGroup[] {
  return navigation.map((g) => ({ ...g, items: g.items.filter((i) => isAllowed(i.access, user, can)) })).filter((g) => g.items.length > 0)
}

/**
 * کاشی‌های «دسترسی سریع» پیشخوان: حداکثر ۹ بخش با اولویت کار روزانه، نه تکرار کامل منو
 * (مدیر سامانه ۲۶ کاشی می‌دید؛ بسته‌ی اصلاحی ۱۷). بخش بی اولویت (از جمله کیت رابط کاربری)
 * فقط در منوی کناری می‌ماند؛ کارمند کم‌بخش همه‌ی بخش‌هایش را می‌بیند.
 */
export function quickAccess(user: Viewer, can: (permission: string) => boolean): NavItem[] {
  const items = visibleNavigation(user, can).flatMap((g) => g.items.filter((i) => i.url !== "/"))
  const prioritized = items.filter((i) => i.quick !== undefined).sort((a, b) => (a.quick ?? 0) - (b.quick ?? 0))
  return (prioritized.length >= 9 ? prioritized : [...prioritized, ...items.filter((i) => i.quick === undefined)]).slice(0, 9)
}
