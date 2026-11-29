import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useLanguage } from "@/contexts/LanguageContext";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import type { EmployeePage } from "@/lib/types";
import {
  damascusToday,
  formatDay,
  formatTime,
  minuteOfDay,
  shiftDay,
  type AttendanceAnalytics as Analytics,
  type AttendanceFigures,
  type AttendanceGroupBy,
  type AttendancePeriod,
} from "@/lib/hr";
import { AttendancePolicyDialog } from "@/components/hr/AttendancePolicyDialog";
import { AttendanceCorrectionsDialog } from "@/components/hr/AttendanceCorrectionsDialog";

type RangePreset = "thisWeek" | "thisMonth" | "lastMonth" | "custom";
const SATURDAY = 6; // JS getUTCDay()
const GROUPS: AttendanceGroupBy[] = ["day", "week", "month"];
const PRESETS: RangePreset[] = ["thisWeek", "thisMonth", "lastMonth", "custom"];
const ALL = "";

function presetRange(preset: Exclude<RangePreset, "custom">): [string, string] {
  const today = damascusToday();
  if (preset === "thisWeek") {
    const weekday = new Date(`${today}T00:00:00Z`).getUTCDay();
    return [shiftDay(today, -((weekday - SATURDAY + 7) % 7)), today];
  }
  if (preset === "thisMonth") return [`${today.slice(0, 7)}-01`, today];
  const firstOfThis = `${today.slice(0, 7)}-01`;
  const lastOfPrevious = shiftDay(firstOfThis, -1);
  return [`${lastOfPrevious.slice(0, 7)}-01`, lastOfPrevious];
}

function useDuration() {
  const { t } = useLanguage();
  return (minutes: number) =>
    t("hr.hoursMinutes", { h: Math.floor(minutes / 60), m: minutes % 60 });
}

function SummaryCards({ totals }: { totals: AttendanceFigures }) {
  const { t } = useLanguage();
  const duration = useDuration();
  const cards = [
    { label: t("hr.daysPresent"), value: totals.days_present },
    { label: t("hr.daysAbsent"), value: totals.days_absent },
    { label: t("hr.daysLate"), value: totals.days_late },
    { label: t("hr.timePresent"), value: duration(totals.worked_minutes) },
    { label: t("hr.missingOut"), value: totals.missing_out_days },
    { label: t("hr.avgFirstIn"), value: minuteOfDay(totals.avg_first_in_minute) },
  ];
  return (
    <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
      {cards.map((c) => (
        <Card key={c.label}>
          <CardContent className="p-4">
            <p className="text-sm text-muted-foreground">{c.label}</p>
            <p className="text-2xl font-medium">{c.value}</p>
          </CardContent>
        </Card>
      ))}
    </div>
  );
}

function sumFigures(periods: AttendancePeriod[]): AttendanceFigures {
  let firstInSum = 0;
  let firstInCount = 0;
  const total: AttendanceFigures = {
    workdays: 0, days_present: 0, days_absent: 0, days_late: 0,
    late_minutes: 0, missing_out_days: 0, worked_minutes: 0, avg_first_in_minute: null,
  };
  for (const p of periods) {
    const f = p.totals;
    total.workdays += f.workdays;
    total.days_present += f.days_present;
    total.days_absent += f.days_absent;
    total.days_late += f.days_late;
    total.late_minutes += f.late_minutes;
    total.missing_out_days += f.missing_out_days;
    total.worked_minutes += f.worked_minutes;
    if (f.avg_first_in_minute !== null) {
      firstInSum += f.avg_first_in_minute * f.days_present;
      firstInCount += f.days_present;
    }
  }
  total.avg_first_in_minute = firstInCount ? Math.round(firstInSum / firstInCount) : null;
  return total;
}

function PeriodTable({ period, single }: { period: AttendancePeriod; single: boolean }) {
  const { t, lang } = useLanguage();
  const duration = useDuration();
  const title =
    period.start === period.end
      ? formatDay(period.start, lang)
      : `${formatDay(period.start, lang)} – ${formatDay(period.end, lang)}`;
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-base">{title}</CardTitle>
      </CardHeader>
      <CardContent className="overflow-x-auto">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="text-start">{t("hr.employee")}</TableHead>
              {single ? (
                <>
                  <TableHead className="text-start">{t("hr.firstIn")}</TableHead>
                  <TableHead className="text-start">{t("hr.lastOut")}</TableHead>
                </>
              ) : (
                <>
                  <TableHead className="text-start">{t("hr.daysPresent")}</TableHead>
                  <TableHead className="text-start">{t("hr.daysAbsent")}</TableHead>
                  <TableHead className="text-start">{t("hr.avgFirstIn")}</TableHead>
                </>
              )}
              <TableHead className="text-start">{t("hr.timePresent")}</TableHead>
              <TableHead className="text-start">{t("hr.late")}</TableHead>
              <TableHead className="text-start">{t("hr.missingOut")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {period.rows.map((r) => {
              const absent = single && r.days_absent > 0;
              return (
                <TableRow key={r.employee_uuid} className={absent ? "text-red-700" : undefined}>
                  <TableCell className="font-medium">
                    <div className="flex items-center gap-1">
                      <span>{r.full_name}</span>
                      <AttendanceCorrectionsDialog
                        employeeUuid={r.employee_uuid}
                        employeeName={r.full_name}
                        initialDay={single ? period.start : period.end}
                      />
                    </div>
                  </TableCell>
                  {single ? (
                    <>
                      <TableCell className="font-mono">
                        {absent ? t("hr.absent") : formatTime(r.first_in, lang)}
                      </TableCell>
                      <TableCell className="font-mono">{formatTime(r.last_out, lang)}</TableCell>
                    </>
                  ) : (
                    <>
                      <TableCell>{t("hr.ofWorkdays", { n: r.days_present, total: r.workdays })}</TableCell>
                      <TableCell className={r.days_absent ? "text-red-700" : undefined}>{r.days_absent}</TableCell>
                      <TableCell className="font-mono">{minuteOfDay(r.avg_first_in_minute)}</TableCell>
                    </>
                  )}
                  <TableCell>{duration(r.worked_minutes)}</TableCell>
                  <TableCell className={r.days_late ? "text-amber-700" : undefined}>
                    {r.days_late
                      ? single
                        ? t("hr.lateBy", { m: r.late_minutes })
                        : t("hr.lateDays", { n: r.days_late, m: r.late_minutes })
                      : "—"}
                  </TableCell>
                  <TableCell className={r.missing_out_days ? "text-amber-700" : undefined}>
                    {r.missing_out_days ? (single ? t("hr.yes") : r.missing_out_days) : "—"}
                  </TableCell>
                </TableRow>
              );
            })}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  );
}

/** Admin-only attendance analytics; the backend refuses every other role. */
export function AttendanceAnalytics() {
  const { t } = useLanguage();
  const [preset, setPreset] = useState<RangePreset>("thisMonth");
  const [custom, setCustom] = useState<[string, string]>(presetRange("thisMonth"));
  const [groupBy, setGroupBy] = useState<AttendanceGroupBy>("week");
  const [employeeUuid, setEmployeeUuid] = useState<string>(ALL);

  const [start, end] = preset === "custom" ? custom : presetRange(preset);
  const params = new URLSearchParams({ start, end, group_by: groupBy });
  if (employeeUuid) params.set("employee_uuid", employeeUuid);
  const url = `/attendance/analytics?${params.toString()}`;

  const { data, isLoading, error } = useQuery<Analytics>({
    queryKey: [url],
    queryFn: async () => await apiRequest(url),
    enabled: start <= end,
  });

  const { data: employeePage } = useQuery<EmployeePage>({
    queryKey: ["/employee/?per_page=100"],
    queryFn: async () => await apiRequest("/employee/?per_page=100"),
  });

  const totals = useMemo(() => (data ? sumFigures(data.periods) : null), [data]);
  // newest period first: the one an admin usually opens this for
  const periods = useMemo(() => [...(data?.periods ?? [])].reverse(), [data]);

  const selectClass =
    "h-9 rounded-md border border-gray-200 bg-white px-2 text-sm dark:border-gray-700 dark:bg-gray-900";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end gap-4">
        <div className="space-y-1">
          <Label htmlFor="hr-range">{t("hr.range")}</Label>
          <select id="hr-range" className={selectClass} value={preset}
                  onChange={(e) => setPreset(e.target.value as RangePreset)}>
            {PRESETS.map((p) => (
              <option key={p} value={p}>{t(`hr.range_${p}`)}</option>
            ))}
          </select>
        </div>
        {preset === "custom" && (
          <>
            <div className="space-y-1">
              <Label htmlFor="hr-start">{t("hr.from")}</Label>
              <Input id="hr-start" type="date" value={custom[0]} className="h-9"
                     onChange={(e) => setCustom([e.target.value, custom[1]])} />
            </div>
            <div className="space-y-1">
              <Label htmlFor="hr-end">{t("hr.to")}</Label>
              <Input id="hr-end" type="date" value={custom[1]} className="h-9"
                     onChange={(e) => setCustom([custom[0], e.target.value])} />
            </div>
          </>
        )}
        <div className="space-y-1">
          <Label htmlFor="hr-group">{t("hr.groupBy")}</Label>
          <select id="hr-group" className={selectClass} value={groupBy}
                  onChange={(e) => setGroupBy(e.target.value as AttendanceGroupBy)}>
            {GROUPS.map((g) => (
              <option key={g} value={g}>{t(`hr.group_${g}`)}</option>
            ))}
          </select>
        </div>
        <div className="space-y-1">
          <Label htmlFor="hr-employee">{t("hr.employee")}</Label>
          <select id="hr-employee" className={selectClass} value={employeeUuid}
                  onChange={(e) => setEmployeeUuid(e.target.value)}>
            <option value={ALL}>{t("hr.allEmployees")}</option>
            {(employeePage?.employees ?? []).map((e) => (
              <option key={e.uuid} value={e.uuid}>{e.full_name}</option>
            ))}
          </select>
        </div>
        <div className="ms-auto">{data && <AttendancePolicyDialog policy={data.policy} />}</div>
      </div>

      {start > end && <p className="text-red-600">{t("hr.invalidRange")}</p>}
      {error && <p className="text-red-600">{apiErrorMessage(error, t("hr.loadFailed"))}</p>}
      {isLoading && <div className="h-32 animate-pulse rounded bg-gray-200" />}

      {data && totals && (
        <>
          <SummaryCards totals={totals} />
          {!data.policy.is_custom && (
            <p className="text-sm text-muted-foreground">{t("hr.defaultPolicyNote")}</p>
          )}
          {periods.map((p) => (
            <PeriodTable key={p.start} period={p} single={p.start === p.end} />
          ))}
        </>
      )}
    </div>
  );
}
