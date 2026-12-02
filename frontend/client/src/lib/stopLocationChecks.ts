import { useQuery } from "@tanstack/react-query";
import { apiRequest } from "@/lib/queryClient";

// GET /trip/<uuid>/location-checks (admin only): how far the driver was from
// each stop when it was added (custom) or completed (routed).

export type CheckBand = "at_stop" | "near" | "far" | "no_location" | "pending";
export type StopOrigin = "route" | "manual" | "manual_located_here";

export interface LocationCheckRow {
  stop_uuid: string;
  index: number | null;
  customer_name: string | null;
  origin: StopOrigin;
  status: string;
  checked_at: string | null;
  source: "phone" | "track" | null;
  distance_m: number | null;
  accuracy_m: number | null;
  fix_age_s: number | null;
  track_distance_m: number | null;
  // "lat,lon" of the driver position distance_m was measured from
  measured_from: string | null;
  band: CheckBand;
}

export interface LocationChecksPayload {
  summary: {
    checked: number;
    counts: Record<CheckBand, number>;
    median_m: number | null;
    max_m: number | null;
    thresholds: { at_stop_max_m: number; near_max_m: number };
  };
  stops: LocationCheckRow[];
}

/** One look per band, shared by the check table and the map pins. */
export const BAND_STYLE: Record<CheckBand, { bar: string; badge: string; pin: string }> = {
  at_stop: { bar: "bg-emerald-500", badge: "bg-emerald-50 text-emerald-700 border-emerald-200", pin: "#10b981" },
  near: { bar: "bg-amber-400", badge: "bg-amber-50 text-amber-800 border-amber-200", pin: "#f59e0b" },
  far: { bar: "bg-red-500", badge: "bg-red-50 text-red-700 border-red-200", pin: "#dc2626" },
  no_location: { bar: "bg-gray-300", badge: "bg-gray-50 text-gray-600 border-gray-200", pin: "#9ca3af" },
  pending: { bar: "bg-slate-200", badge: "bg-slate-50 text-slate-500 border-slate-200", pin: "#94a3b8" },
};

export function useLocationChecks(tripUuid: string | undefined, enabled: boolean) {
  // under ["/trip/"], so the page's own invalidations refresh it too
  return useQuery<LocationChecksPayload>({
    queryKey: ["/trip/", tripUuid, "location-checks"],
    queryFn: () => apiRequest(`/trip/${tripUuid}/location-checks`),
    enabled: enabled && !!tripUuid,
    retry: false,
  });
}

export function metres(value: number | null): string {
  if (value === null) return "—";
  return value >= 1000 ? `${(value / 1000).toFixed(1)} km` : `${Math.round(value)} m`;
}
