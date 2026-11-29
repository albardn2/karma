// Shared types and helpers for the HR attendance screens.

export type AttendanceDirection = 'in' | 'out';
export type AttendanceGroupBy = 'day' | 'week' | 'month';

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
  source: 'kiosk' | 'manual';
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

// The backend groups scans by the Damascus calendar day (fixed UTC+3), so times
// and "today" are shown on that clock whatever zone the device is set to.
const DAMASCUS_OFFSET_MS = 3 * 60 * 60 * 1000;
const pad = (n: number) => String(n).padStart(2, '0');

function scopesOf(permissionScope: string | null | undefined): string[] {
  return String(permissionScope ?? '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
}

/**
 * A user whose only role is HR signs in the facility's attendance kiosk. The whole
 * app is the kiosk for them: employees stand in front of that device, so it must
 * lead nowhere else.
 */
export function isKioskUser(permissionScope: string | null | undefined): boolean {
  const scopes = scopesOf(permissionScope);
  return scopes.length > 0 && scopes.every((s) => s === 'hr');
}

/** "08:05" on the Damascus clock, from a UTC timestamp. */
export function damascusTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(Date.parse(iso) + DAMASCUS_OFFSET_MS);
  return `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
}

/** Today's Damascus calendar day as YYYY-MM-DD. */
export function damascusToday(): string {
  return new Date(Date.now() + DAMASCUS_OFFSET_MS).toISOString().slice(0, 10);
}

export function shiftDay(day: string, days: number): string {
  const [y, m, d] = day.split('-').map(Number);
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10);
}

/** Day of the week of a YYYY-MM-DD, JavaScript numbering (Sunday = 0). */
export function weekdayOf(day: string): number {
  return new Date(`${day}T00:00:00Z`).getUTCDay();
}

/** "09:30" from minutes since midnight. */
export function minuteOfDay(minute: number | null): string {
  if (minute === null) return '—';
  return `${pad(Math.floor(minute / 60))}:${pad(minute % 60)}`;
}
