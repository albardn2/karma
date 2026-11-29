// Shared helpers for the HR attendance module.

// The business runs on Damascus time (UTC+3, no DST); the backend groups scans
// by the Damascus calendar day, so the UI shows times and dates in the same zone.
export const BUSINESS_TIME_ZONE = "Asia/Damascus";
const DAMASCUS_OFFSET_MS = 3 * 60 * 60 * 1000;

export type AttendanceDirection = "in" | "out";
export type AttendanceGroupBy = "day" | "week" | "month";

export interface KioskEvent {
  uuid: string;
  employee_uuid: string;
  employee_name: string;
  direction: AttendanceDirection;
  scanned_at: string;
}

export interface ScanResult {
  event: KioskEvent;
  duplicate: boolean;
}

export interface KioskToday {
  business_day: string;
  events: KioskEvent[];
}

export interface AttendanceEntry {
  uuid: string;
  employee_uuid: string;
  scanned_at: string;
  business_day: string;
  direction: AttendanceDirection;
  source: "kiosk" | "manual";
  note: string | null;
  recorded_by: string | null;
  voided_at: string | null;
  voided_by: string | null;
  void_reason: string | null;
}

export interface AttendancePolicy {
  work_start: string;
  work_end: string;
  late_grace_minutes: number;
  weekend_days: number[];
  is_custom: boolean;
}

export interface AttendanceFigures {
  workdays: number;
  days_present: number;
  days_absent: number;
  days_late: number;
  late_minutes: number;
  missing_out_days: number;
  worked_minutes: number;
  avg_first_in_minute: number | null;
}

export interface EmployeePeriod extends AttendanceFigures {
  employee_uuid: string;
  full_name: string;
  first_in: string | null;
  last_out: string | null;
}

export interface AttendancePeriod {
  start: string;
  end: string;
  rows: EmployeePeriod[];
  totals: AttendanceFigures;
}

export interface AttendanceAnalytics {
  start: string;
  end: string;
  group_by: AttendanceGroupBy;
  policy: AttendancePolicy;
  periods: AttendancePeriod[];
}

function scopesOf(user: unknown): string[] {
  const u = user as any;
  const scope: string = u?.permissionScope ?? u?.permission_scope ?? "";
  return scope.split(",").map((s) => s.trim()).filter(Boolean);
}

/**
 * A user whose only role is HR signs in the facility's attendance kiosk. Every
 * route renders the kiosk for them: employees stand in front of that screen, so
 * it must offer no way into the rest of the console.
 */
export function isKioskUser(user: unknown): boolean {
  const scopes = scopesOf(user);
  return scopes.length > 0 && scopes.every((s) => s === "hr");
}

function locale(lang: string): string {
  return lang === "ar" ? "ar-SY" : "en-GB";
}

export function formatTime(iso: string | null | undefined, lang: string): string {
  if (!iso) return "—";
  return new Intl.DateTimeFormat(locale(lang), {
    hour: "2-digit",
    minute: "2-digit",
    timeZone: BUSINESS_TIME_ZONE,
  }).format(new Date(iso));
}

/** A calendar day sent as YYYY-MM-DD, shown without shifting it through a zone. */
export function formatDay(day: string, lang: string): string {
  const [y, m, d] = day.split("-").map(Number);
  return new Intl.DateTimeFormat(locale(lang), {
    weekday: "short",
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  }).format(new Date(Date.UTC(y, m - 1, d)));
}

/** Today's Damascus calendar day as YYYY-MM-DD. */
export function damascusToday(): string {
  return new Date(Date.now() + DAMASCUS_OFFSET_MS).toISOString().slice(0, 10);
}

export function shiftDay(day: string, days: number): string {
  const [y, m, d] = day.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

export function minuteOfDay(minute: number | null): string {
  if (minute === null) return "—";
  const h = Math.floor(minute / 60);
  const m = minute % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}`;
}
