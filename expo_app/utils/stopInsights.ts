// Types and pure helpers for the trip page's stop timeline and stop location
// check (GET /trip/<uuid>/stop-timeline and /trip/<uuid>/location-checks).

export type CheckBand = 'at_stop' | 'near' | 'far' | 'no_location' | 'pending';
export type StopOrigin = 'route' | 'manual' | 'manual_located_here';

export interface LocationCheckRow {
  stop_uuid: string;
  index: number | null;
  customer_name: string | null;
  origin: StopOrigin;
  status: string;
  checked_at: string | null;
  source: 'phone' | 'track' | null;
  distance_m: number | null;
  accuracy_m: number | null;
  fix_age_s: number | null;
  track_distance_m: number | null;
  // "lat,lon" of the driver position distance_m was measured from
  measured_from: string | null;
  band: CheckBand;
}

export interface LocationChecks {
  summary: {
    checked: number;
    counts: Record<CheckBand, number>;
    median_m: number | null;
    max_m: number | null;
    thresholds: { at_stop_max_m: number; near_max_m: number };
  };
  stops: LocationCheckRow[];
}

export interface TimelineStop {
  stop_uuid: string;
  index: number | null;
  customer_name: string | null;
  origin: StopOrigin;
  status: string;
  outcome: string | null;
  window_start: string;
  arrived_at: string | null;
  completed_at: string;
  travel_s: number | null;
  on_site_s: number | null;
  total_s: number;
}

export interface StopTimeline {
  starts_at: string | null;
  summary: {
    stops: number;
    with_arrival: number;
    total_on_site_s: number;
    average_on_site_s: number | null;
    median_on_site_s: number | null;
    longest_stop_uuid: string | null;
  };
  stops: TimelineStop[];
}

/** One stop's bar, in minutes since the first stop. */
export interface TimelineBar {
  stop: TimelineStop;
  start: number;
  // where getting there ends and time at the customer begins; null when the
  // arrival is unknown and the bar stays unsplit
  arrived: number | null;
  end: number;
}

export const ISSUE_BANDS: CheckBand[] = ['far', 'near', 'no_location'];

/** One look per band, shared by the location check card and the map's stop pins. */
export const BAND_COLORS: Record<CheckBand, { bg: string; fg: string; bar: string }> = {
  at_stop: { bg: '#ECFDF5', fg: '#047857', bar: '#10B981' },
  near: { bg: '#FFFBEB', fg: '#92400E', bar: '#FBBF24' },
  far: { bg: '#FEF2F2', fg: '#B91C1C', bar: '#EF4444' },
  no_location: { bg: '#F9FAFB', fg: '#4B5563', bar: '#D1D5DB' },
  pending: { bg: '#F8FAFC', fg: '#64748B', bar: '#E2E8F0' },
};

export function metres(value: number | null): string {
  if (value === null) return '—';
  return value >= 1000 ? `${(value / 1000).toFixed(1)} km` : `${Math.round(value)} m`;
}

export function duration(seconds: number | null): string {
  if (seconds === null) return '—';
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes}m`;
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, '0')}m`;
}

/** Local wall-clock time, HH:mm. */
export function clockTime(date: Date): string {
  return `${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`;
}

const minutesBetween = (from: string, to: string) =>
  (new Date(to).getTime() - new Date(from).getTime()) / 60000;

export function timelineBars(data: StopTimeline): TimelineBar[] {
  const origin = data.starts_at;
  if (!origin) return [];
  return data.stops.map((stop) => {
    // the first stop's lead-in started before the axis does: clip it at 0
    const start = Math.max(0, minutesBetween(origin, stop.window_start));
    const end = Math.max(start, minutesBetween(origin, stop.completed_at));
    const arrived = stop.arrived_at
      ? Math.min(end, Math.max(start, minutesBetween(origin, stop.arrived_at)))
      : null;
    return { stop, start, arrived, end };
  });
}

/** Axis ticks on round local clock times (every 15 min up to every 2 h), as
 * minutes since `origin`. */
export function clockTicks(origin: Date, spanMinutes: number): number[] {
  const step = spanMinutes <= 90 ? 15 : spanMinutes <= 240 ? 30 : spanMinutes <= 600 ? 60 : 120;
  const originOfDay = origin.getHours() * 60 + origin.getMinutes() + origin.getSeconds() / 60;
  const ticks: number[] = [];
  for (let m = Math.ceil(originOfDay / step) * step - originOfDay; m <= spanMinutes; m += step) ticks.push(m);
  return ticks;
}
