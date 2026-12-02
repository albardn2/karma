import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { format } from "date-fns";
import { MapPinCheck } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { useLanguage } from "@/contexts/LanguageContext";
import { cn } from "@/lib/utils";

type Band = "at_stop" | "near" | "far" | "no_location" | "pending";
type Origin = "route" | "manual" | "manual_located_here";

/** GET /trip/<uuid>/location-checks (admin only) */
interface LocationCheckRow {
  stop_uuid: string;
  index: number | null;
  customer_name: string | null;
  origin: Origin;
  status: string;
  checked_at: string | null;
  source: "phone" | "track" | null;
  distance_m: number | null;
  accuracy_m: number | null;
  fix_age_s: number | null;
  track_distance_m: number | null;
  band: Band;
}

interface LocationChecksPayload {
  summary: {
    checked: number;
    counts: Record<Band, number>;
    median_m: number | null;
    max_m: number | null;
    thresholds: { at_stop_max_m: number; near_max_m: number };
  };
  stops: LocationCheckRow[];
}

// a phone fix this much older than the action was probably a last-known position
const STALE_FIX_S = 300;
// the phone and the GPS track disagree by more than this
const TRACK_DISAGREES_M = 200;

const BAND_STYLE: Record<Band, { bar: string; badge: string }> = {
  at_stop: { bar: "bg-emerald-500", badge: "bg-emerald-50 text-emerald-700 border-emerald-200" },
  near: { bar: "bg-amber-400", badge: "bg-amber-50 text-amber-800 border-amber-200" },
  far: { bar: "bg-red-500", badge: "bg-red-50 text-red-700 border-red-200" },
  no_location: { bar: "bg-gray-300", badge: "bg-gray-50 text-gray-600 border-gray-200" },
  pending: { bar: "bg-slate-200", badge: "bg-slate-50 text-slate-500 border-slate-200" },
};
const BAND_ORDER: Band[] = ["far", "near", "at_stop", "no_location", "pending"];
const ISSUE_BANDS: Band[] = ["far", "near", "no_location"];

function metres(value: number | null): string {
  if (value === null) return "—";
  return value >= 1000 ? `${(value / 1000).toFixed(1)} km` : `${Math.round(value)} m`;
}

/**
 * Was the driver really at each stop? Distance between the stop and the
 * driver's position when a custom stop was added, or when a routed stop was
 * completed — the phone's own fix, or the GPS track when the phone sent none.
 */
export function TripStopLocationChecks({ tripUuid }: { tripUuid: string }) {
  const { t } = useLanguage();
  const [issuesOnly, setIssuesOnly] = useState(false);
  const { data, isLoading, error } = useQuery<LocationChecksPayload>({
    queryKey: ["/trip/", tripUuid, "location-checks"],
    queryFn: () => apiRequest(`/trip/${tripUuid}/location-checks`),
    enabled: !!tripUuid,
    retry: false,
  });

  const rows = useMemo(
    () => (data?.stops ?? []).filter((r) => !issuesOnly || ISSUE_BANDS.includes(r.band)),
    [data, issuesOnly]
  );

  return (
    <Card className="mt-6" data-testid="trip-location-checks">
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle className="flex items-center gap-2">
            <MapPinCheck className="h-5 w-5" /> {t("trips.locCheckTitle")}
          </CardTitle>
          {data && data.stops.length > 0 && (
            <Button
              variant={issuesOnly ? "default" : "outline"}
              size="sm"
              onClick={() => setIssuesOnly((v) => !v)}
              data-testid="button-location-issues-only"
            >
              {t("trips.locCheckIssuesOnly")}
            </Button>
          )}
        </div>
        <p className="text-sm text-gray-600">{t("trips.locCheckDesc")}</p>
      </CardHeader>
      <CardContent className="space-y-5">
        {isLoading ? (
          <div className="h-32 rounded-lg bg-gray-50 animate-pulse" />
        ) : error ? (
          <p className="text-sm text-red-700" data-testid="trip-location-checks-error">
            {apiErrorMessage(error, t("common.error"))}
          </p>
        ) : !data || data.stops.length === 0 ? (
          <p className="text-sm text-gray-500">{t("trips.noStopsYet")}</p>
        ) : (
          <>
            <Summary data={data} />
            <StopTable rows={rows} />
            <p className="text-xs text-gray-500">{t("trips.locCheckHint")}</p>
          </>
        )}
      </CardContent>
    </Card>
  );
}

function Summary({ data }: { data: LocationChecksPayload }) {
  const { t } = useLanguage();
  const { counts, thresholds } = data.summary;
  const total = BAND_ORDER.reduce((sum, band) => sum + counts[band], 0);
  const tiles: { band: Band; label: string }[] = [
    { band: "at_stop", label: t("trips.locBandAtStop", { m: thresholds.at_stop_max_m }) },
    { band: "near", label: t("trips.locBandNear", { a: thresholds.at_stop_max_m, b: thresholds.near_max_m }) },
    { band: "far", label: t("trips.locBandFar", { m: thresholds.near_max_m }) },
    { band: "no_location", label: t("trips.locBandNoLocation") },
  ];
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
        {tiles.map(({ band, label }) => (
          <div key={band} className={cn("rounded-lg border p-3", BAND_STYLE[band].badge)} data-testid={`loc-count-${band}`}>
            <div className="text-2xl font-semibold">{counts[band]}</div>
            <div className="text-xs">{label}</div>
          </div>
        ))}
        <div className="rounded-lg border p-3">
          <div className="text-2xl font-semibold">{metres(data.summary.median_m)}</div>
          <div className="text-xs text-gray-600">{t("trips.locMedian")}</div>
        </div>
        <div className="rounded-lg border p-3">
          <div className="text-2xl font-semibold">{metres(data.summary.max_m)}</div>
          <div className="text-xs text-gray-600">{t("trips.locMax")}</div>
        </div>
      </div>
      {total > 0 && (
        <div className="flex h-3 w-full overflow-hidden rounded-full" aria-hidden>
          {BAND_ORDER.filter((b) => counts[b] > 0).map((band) => (
            <div key={band} className={BAND_STYLE[band].bar} style={{ width: `${(counts[band] / total) * 100}%` }} />
          ))}
        </div>
      )}
    </div>
  );
}

function StopTable({ rows }: { rows: LocationCheckRow[] }) {
  const { t } = useLanguage();
  if (rows.length === 0) {
    return <p className="text-sm text-gray-500">{t("trips.locNoIssues")}</p>;
  }
  return (
    <div className="max-h-[480px] overflow-auto rounded-md border">
      <table className="w-full text-sm" data-testid="table-location-checks">
        <thead className="sticky top-0 bg-white">
          <tr className="border-b text-start text-gray-500">
            <th className="p-2 text-start">#</th>
            <th className="p-2 text-start">{t("trips.locColCustomer")}</th>
            <th className="p-2 text-start">{t("trips.locColType")}</th>
            <th className="p-2 text-start">{t("trips.locColWhen")}</th>
            <th className="p-2 text-end">{t("trips.locColDistance")}</th>
            <th className="p-2 text-start">{t("trips.locColSource")}</th>
            <th className="p-2 text-start">{t("trips.locColResult")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.stop_uuid} className="border-b last:border-0 align-top" data-testid={`loc-row-${r.stop_uuid}`}>
              <td className="p-2 text-gray-500">{r.index !== null ? r.index + 1 : "—"}</td>
              <td className="p-2">{r.customer_name ?? "—"}</td>
              <td className="p-2 text-gray-600">{t(`trips.locOrigin.${r.origin}`)}</td>
              <td className="p-2 text-gray-600">{r.checked_at ? format(new Date(r.checked_at), "HH:mm") : "—"}</td>
              <td className="p-2 text-end font-medium tabular-nums">
                {metres(r.distance_m)}
                {r.accuracy_m !== null && (
                  <div className="text-xs font-normal text-gray-500">±{Math.round(r.accuracy_m)} m</div>
                )}
              </td>
              <td className="p-2 text-gray-600">
                {r.source ? t(`trips.locSource.${r.source}`) : "—"}
                <Warnings row={r} />
              </td>
              <td className="p-2">
                <span className={cn("inline-block rounded border px-2 py-0.5 text-xs", BAND_STYLE[r.band].badge)}>
                  {t(`trips.locBand.${r.band}`)}
                </span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Warnings({ row }: { row: LocationCheckRow }) {
  const { t } = useLanguage();
  const notes: string[] = [];
  if (row.source === "phone" && row.fix_age_s !== null && row.fix_age_s > STALE_FIX_S) {
    notes.push(t("trips.locStaleFix", { min: Math.round(row.fix_age_s / 60) }));
  }
  if (
    row.source === "phone" &&
    row.distance_m !== null &&
    row.track_distance_m !== null &&
    Math.abs(row.track_distance_m - row.distance_m) > TRACK_DISAGREES_M
  ) {
    notes.push(t("trips.locTrackDisagrees", { d: metres(row.track_distance_m) }));
  }
  return (
    <>
      {notes.map((n) => (
        <div key={n} className="text-xs text-amber-700">
          {n}
        </div>
      ))}
    </>
  );
}
