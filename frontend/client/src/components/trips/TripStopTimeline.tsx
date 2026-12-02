import { useMemo } from "react";
import { useQuery } from "@tanstack/react-query";
import { format } from "date-fns";
import { ChartGantt } from "lucide-react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { useLanguage } from "@/contexts/LanguageContext";

/** GET /trip/<uuid>/stop-timeline */
interface TimelineRow {
  stop_uuid: string;
  index: number | null;
  customer_name: string | null;
  origin: "route" | "manual" | "manual_located_here";
  status: string;
  outcome: string | null;
  window_start: string;
  arrived_at: string | null;
  completed_at: string;
  travel_s: number | null;
  on_site_s: number | null;
  total_s: number;
}

interface TimelinePayload {
  starts_at: string | null;
  summary: {
    stops: number;
    with_arrival: number;
    total_on_site_s: number;
    average_on_site_s: number | null;
    median_on_site_s: number | null;
    longest_stop_uuid: string | null;
  };
  stops: TimelineRow[];
}

interface ChartRow {
  label: string;
  // minutes since the first stop; `offset` is the invisible lead-in of each bar
  offset: number;
  travel: number;
  onSite: number;
  unsplit: number;
  row: TimelineRow;
}

const ROW_HEIGHT = 26;
const COLORS = { travel: "#CBD5E1", onSite: "#5469D4", unsplit: "#94A3B8" };

function duration(seconds: number | null): string {
  if (seconds === null) return "—";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes}m`;
  return `${Math.floor(minutes / 60)}h ${String(minutes % 60).padStart(2, "0")}m`;
}

/** Axis ticks on round local clock times (every 15 min up to every 2 h), as
 * minutes since `origin`. */
function clockTicks(origin: Date, spanMinutes: number): number[] {
  const step = spanMinutes <= 90 ? 15 : spanMinutes <= 240 ? 30 : spanMinutes <= 600 ? 60 : 120;
  const originOfDay = origin.getHours() * 60 + origin.getMinutes() + origin.getSeconds() / 60;
  const ticks: number[] = [];
  for (let m = Math.ceil(originOfDay / step) * step - originOfDay; m <= spanMinutes; m += step) ticks.push(m);
  return ticks;
}

function minutesBetween(from: string, to: string): number {
  return (new Date(to).getTime() - new Date(from).getTime()) / 60000;
}

function toChartRows(data: TimelinePayload): ChartRow[] {
  const origin = data.starts_at;
  if (!origin) return [];
  return data.stops.map((row) => {
    const start = minutesBetween(origin, row.window_start);
    const end = minutesBetween(origin, row.completed_at);
    const arrived = row.arrived_at ? minutesBetween(origin, row.arrived_at) : null;
    // the first stop's lead-in started before the axis does: clip it at 0
    const from = Math.max(0, start);
    const label = `${row.index !== null ? row.index + 1 : "–"}. ${row.customer_name ?? ""}`;
    if (arrived === null) {
      return { label, offset: from, travel: 0, onSite: 0, unsplit: Math.max(0, end - from), row };
    }
    const arrivedClipped = Math.max(from, arrived);
    return {
      label,
      offset: from,
      travel: arrivedClipped - from,
      onSite: Math.max(0, end - arrivedClipped),
      unsplit: 0,
      row,
    };
  });
}

/**
 * Stops in the order they were finished, on one time axis that starts at the
 * first stop: each bar runs from the previous stop's completion to this one's,
 * split into getting there and time at the customer when the arrival is known.
 */
export function TripStopTimeline({ tripUuid }: { tripUuid: string }) {
  const { t } = useLanguage();
  const { data, isLoading, error } = useQuery<TimelinePayload>({
    queryKey: ["/trip/", tripUuid, "stop-timeline"],
    queryFn: () => apiRequest(`/trip/${tripUuid}/stop-timeline`),
    enabled: !!tripUuid,
    retry: false,
  });
  const rows = useMemo(() => (data ? toChartRows(data) : []), [data]);
  const spanMinutes = Math.max(0, ...rows.map((r) => r.offset + r.travel + r.onSite + r.unsplit));
  const origin = data?.starts_at ? new Date(data.starts_at) : null;
  const clock = (minutes: number) =>
    origin ? format(new Date(origin.getTime() + minutes * 60000), "HH:mm") : "";
  const ticks = origin ? clockTicks(origin, spanMinutes) : undefined;

  return (
    <Card className="mt-6" data-testid="trip-stop-timeline">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <ChartGantt className="h-5 w-5" /> {t("trips.timelineTitle")}
        </CardTitle>
        <p className="text-sm text-gray-600">{t("trips.timelineDesc")}</p>
      </CardHeader>
      <CardContent className="space-y-4">
        {isLoading ? (
          <div className="h-48 rounded-lg bg-gray-50 animate-pulse" />
        ) : error ? (
          <p className="text-sm text-red-700">{apiErrorMessage(error, t("common.error"))}</p>
        ) : !data || rows.length === 0 ? (
          <p className="text-sm text-gray-500" data-testid="trip-stop-timeline-empty">
            {t("trips.timelineEmpty")}
          </p>
        ) : (
          <>
            <TimelineSummary data={data} spanMinutes={spanMinutes} />
            <Legend />
            <div className="max-h-[560px] overflow-y-auto" dir="ltr">
              <div style={{ height: rows.length * ROW_HEIGHT + 40 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={rows} layout="vertical" margin={{ top: 0, right: 16, bottom: 0, left: 0 }} barCategoryGap={4}>
                    <CartesianGrid horizontal={false} strokeDasharray="3 3" />
                    <XAxis type="number" orientation="top" tickFormatter={clock} ticks={ticks} domain={[0, spanMinutes]} fontSize={11} />
                    <YAxis type="category" dataKey="label" width={170} fontSize={11} interval={0} tickLine={false} />
                    <Tooltip content={<StopTooltip />} cursor={{ fill: "rgba(84,105,212,0.06)" }} />
                    <Bar dataKey="offset" stackId="t" fill="transparent" isAnimationActive={false} />
                    <Bar dataKey="travel" stackId="t" fill={COLORS.travel} isAnimationActive={false} />
                    <Bar dataKey="onSite" stackId="t" fill={COLORS.onSite} isAnimationActive={false} />
                    <Bar dataKey="unsplit" stackId="t" fill={COLORS.unsplit} isAnimationActive={false} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
            {data.summary.with_arrival < data.summary.stops && (
              <p className="text-xs text-gray-500">{t("trips.timelineNoArrivalHint")}</p>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

function TimelineSummary({ data, spanMinutes }: { data: TimelinePayload; spanMinutes: number }) {
  const { t } = useLanguage();
  const longest = data.stops.find((s) => s.stop_uuid === data.summary.longest_stop_uuid);
  const tiles = [
    { label: t("trips.timelineStops"), value: String(data.summary.stops) },
    { label: t("trips.timelineSpan"), value: duration(spanMinutes * 60) },
    { label: t("trips.timelineOnSite"), value: duration(data.summary.total_on_site_s) },
    { label: t("trips.timelineMedianOnSite"), value: duration(data.summary.median_on_site_s) },
    {
      label: t("trips.timelineLongest"),
      value: longest ? `${duration(longest.on_site_s ?? longest.total_s)} · ${longest.customer_name ?? ""}` : "—",
    },
  ];
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
      {tiles.map((tile) => (
        <div key={tile.label} className="rounded-lg border p-3">
          <div className="truncate text-lg font-semibold">{tile.value}</div>
          <div className="text-xs text-gray-600">{tile.label}</div>
        </div>
      ))}
    </div>
  );
}

function Legend() {
  const { t } = useLanguage();
  const items = [
    { color: COLORS.travel, label: t("trips.timelineTravel") },
    { color: COLORS.onSite, label: t("trips.timelineAtStop") },
    { color: COLORS.unsplit, label: t("trips.timelineUnsplit") },
  ];
  return (
    <div className="flex flex-wrap gap-4 text-xs text-gray-600">
      {items.map((i) => (
        <span key={i.label} className="flex items-center gap-1.5">
          <span className="inline-block h-3 w-3 rounded-sm" style={{ background: i.color }} /> {i.label}
        </span>
      ))}
    </div>
  );
}

function StopTooltip({ active, payload }: { active?: boolean; payload?: { payload: ChartRow }[] }) {
  const { t } = useLanguage();
  if (!active || !payload?.length) return null;
  const { row } = payload[0].payload;
  const at = (iso: string | null) => (iso ? format(new Date(iso), "HH:mm") : "—");
  return (
    <div className="rounded-md border bg-white p-2 text-xs shadow">
      <div className="mb-1 font-medium">{row.customer_name ?? "—"}</div>
      <div>{t("trips.timelineArrived")}: {at(row.arrived_at)}</div>
      <div>{t("trips.timelineCompleted")}: {at(row.completed_at)}</div>
      <div>{t("trips.timelineTravel")}: {duration(row.travel_s)}</div>
      <div>{t("trips.timelineAtStop")}: {duration(row.on_site_s)}</div>
      {row.on_site_s === null && <div>{t("trips.timelineTotal")}: {duration(row.total_s)}</div>}
    </div>
  );
}
