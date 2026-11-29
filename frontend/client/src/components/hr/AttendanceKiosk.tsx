import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { LogIn, LogOut, Nfc, TriangleAlert } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { useLanguage } from "@/contexts/LanguageContext";
import { formatDay, formatTime, type KioskToday, type ScanResult } from "@/lib/hr";

const TODAY_KEY = "/attendance/today";
const TODAY_REFRESH_MS = 30_000;
const FEEDBACK_MS = 6_000;
// A USB reader types a whole code in well under a second; a longer pause means
// the buffer holds stray keystrokes, not a card.
const KEY_GAP_RESET_MS = 2_000;

type Feedback =
  | { kind: "scan"; result: ScanResult }
  | { kind: "error"; message: string };

function useCardReader(onCode: (code: string) => void) {
  const buffer = useRef("");
  const lastKeyAt = useRef(0);
  const handler = useRef(onCode);
  handler.current = onCode;

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName)) return;
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const now = Date.now();
      if (now - lastKeyAt.current > KEY_GAP_RESET_MS) buffer.current = "";
      lastKeyAt.current = now;
      if (e.key === "Enter") {
        const code = buffer.current.trim();
        buffer.current = "";
        if (code) handler.current(code);
        e.preventDefault();
        return;
      }
      if (e.key.length === 1) buffer.current += e.key;
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);
}

function DirectionBadge({ direction }: { direction: "in" | "out" }) {
  const { t } = useLanguage();
  return direction === "in" ? (
    <Badge className="bg-emerald-600 hover:bg-emerald-600 gap-1">
      <LogIn className="h-3 w-3" />
      {t("hr.in")}
    </Badge>
  ) : (
    <Badge className="bg-slate-600 hover:bg-slate-600 gap-1">
      <LogOut className="h-3 w-3" />
      {t("hr.out")}
    </Badge>
  );
}

function FeedbackPanel({ feedback }: { feedback: Feedback | null }) {
  const { t, lang } = useLanguage();
  if (!feedback) {
    return (
      <div className="flex flex-col items-center justify-center gap-4 py-10 text-center">
        <Nfc className="h-20 w-20 text-primary animate-pulse" />
        <p className="text-3xl font-medium">{t("hr.scanYourCard")}</p>
        <p className="text-muted-foreground">{t("hr.scanHint")}</p>
      </div>
    );
  }
  if (feedback.kind === "error") {
    return (
      <div className="flex flex-col items-center justify-center gap-4 py-10 text-center text-red-700">
        <TriangleAlert className="h-20 w-20" />
        <p className="text-3xl font-medium">{feedback.message}</p>
      </div>
    );
  }
  const { event, duplicate } = feedback.result;
  const arriving = event.direction === "in";
  return (
    <div
      className={`flex flex-col items-center justify-center gap-3 py-10 text-center rounded-lg ${
        arriving ? "bg-emerald-50 text-emerald-800" : "bg-slate-100 text-slate-800"
      }`}
    >
      {arriving ? <LogIn className="h-20 w-20" /> : <LogOut className="h-20 w-20" />}
      <p className="text-3xl font-medium">
        {t(arriving ? "hr.welcome" : "hr.goodbye", { name: event.employee_name })}
      </p>
      <p className="text-xl">
        {t(arriving ? "hr.checkedInAt" : "hr.checkedOutAt", { time: formatTime(event.scanned_at, lang) })}
      </p>
      {duplicate && <p className="text-sm text-muted-foreground">{t("hr.alreadyRecorded")}</p>}
    </div>
  );
}

/**
 * The attendance kiosk: waits for a card, records it, and lists today's scans.
 * Read-only apart from scanning, because employees stand in front of it.
 */
export function AttendanceKiosk() {
  const { t, lang } = useLanguage();
  const queryClient = useQueryClient();
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const clearTimer = useRef<number | undefined>(undefined);

  const { data: today } = useQuery<KioskToday>({
    queryKey: [TODAY_KEY],
    queryFn: async () => await apiRequest(TODAY_KEY),
    refetchInterval: TODAY_REFRESH_MS,
  });

  const show = (next: Feedback) => {
    setFeedback(next);
    window.clearTimeout(clearTimer.current);
    clearTimer.current = window.setTimeout(() => setFeedback(null), FEEDBACK_MS);
  };
  useEffect(() => () => window.clearTimeout(clearTimer.current), []);

  const scan = useMutation({
    mutationFn: async (code: string): Promise<ScanResult> =>
      await apiRequest("/attendance/scan", { method: "POST", body: { code } }),
    onSuccess: (result) => {
      show({ kind: "scan", result });
      queryClient.invalidateQueries({ queryKey: [TODAY_KEY] });
    },
    onError: (error: unknown) => {
      const status = String((error as any)?.message ?? "").slice(0, 3);
      show({
        kind: "error",
        message: status === "404" ? t("hr.cardUnknown") : apiErrorMessage(error, t("hr.scanFailed")),
      });
    },
  });

  useCardReader((code) => {
    if (!scan.isPending) scan.mutate(code);
  });

  const events = today?.events ?? [];
  const inside = new Set<string>();
  // events arrive newest first; an employee is inside if their latest scan is IN
  const seen = new Set<string>();
  for (const e of events) {
    if (seen.has(e.employee_uuid)) continue;
    seen.add(e.employee_uuid);
    if (e.direction === "in") inside.add(e.employee_uuid);
  }

  return (
    <div className="space-y-6">
      <Card>
        <CardContent className="p-6">
          <FeedbackPanel feedback={feedback} />
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-4 space-y-0">
          <CardTitle className="text-lg">
            {t("hr.todaysScans")}
            {today && <span className="ms-2 text-sm font-normal text-muted-foreground">{formatDay(today.business_day, lang)}</span>}
          </CardTitle>
          <span className="text-sm text-muted-foreground">{t("hr.insideNow", { count: inside.size })}</span>
        </CardHeader>
        <CardContent>
          {events.length === 0 ? (
            <p className="py-6 text-center text-muted-foreground">{t("hr.noScansToday")}</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="text-start">{t("hr.time")}</TableHead>
                  <TableHead className="text-start">{t("hr.employee")}</TableHead>
                  <TableHead className="text-start">{t("hr.direction")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {events.map((e) => (
                  <TableRow key={e.uuid}>
                    <TableCell className="font-mono">{formatTime(e.scanned_at, lang)}</TableCell>
                    <TableCell>{e.employee_name}</TableCell>
                    <TableCell>
                      <DirectionBadge direction={e.direction} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
