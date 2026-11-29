import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useToast } from "@/hooks/use-toast";
import { useLanguage } from "@/contexts/LanguageContext";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { formatTime, type AttendanceDirection, type AttendanceEntry } from "@/lib/hr";

const selectClass =
  "h-9 rounded-md border border-gray-200 bg-white px-2 text-sm dark:border-gray-700 dark:bg-gray-900";

function EntryRow({ entry, onVoid, busy }: {
  entry: AttendanceEntry;
  onVoid: (reason: string) => void;
  busy: boolean;
}) {
  const { t, lang } = useLanguage();
  const [voiding, setVoiding] = useState(false);
  const [reason, setReason] = useState("");
  const voided = entry.voided_at !== null;
  return (
    <li className="border-b py-2 last:border-b-0">
      <div className="flex items-center justify-between gap-3">
        <div className={voided ? "text-muted-foreground line-through" : undefined}>
          <span className="font-mono">{formatTime(entry.scanned_at, lang)}</span>
          <span className="ms-3 font-medium">{t(entry.direction === "in" ? "hr.in" : "hr.out")}</span>
          <span className="ms-3 text-xs text-muted-foreground">{t(`hr.source_${entry.source}`)}</span>
        </div>
        {!voided && !voiding && (
          <Button variant="ghost" size="sm" className="text-red-700" onClick={() => setVoiding(true)}>
            {t("hr.void")}
          </Button>
        )}
      </div>
      {entry.note && <p className="text-xs text-muted-foreground">{entry.note}</p>}
      {entry.recorded_by && (
        <p className="text-xs text-muted-foreground">{t("hr.recordedBy", { name: entry.recorded_by })}</p>
      )}
      {voided && (
        <p className="text-xs text-red-700">
          {t("hr.voidedBy", { name: entry.voided_by ?? "—", reason: entry.void_reason ?? "" })}
        </p>
      )}
      {voiding && !voided && (
        <form
          className="mt-2 flex items-center gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (reason.trim()) onVoid(reason.trim());
          }}
        >
          <Input
            autoFocus
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder={t("hr.voidReason")}
            className="h-8"
          />
          <Button type="submit" size="sm" variant="destructive" disabled={busy || !reason.trim()}>
            {t("hr.confirmVoid")}
          </Button>
          <Button type="button" size="sm" variant="ghost" onClick={() => setVoiding(false)}>
            {t("common.cancel")}
          </Button>
        </form>
      )}
    </li>
  );
}

/**
 * An admin's corrections for one employee and day: void a wrong entry (it stays
 * on record, struck through) or add a manual one, such as a forgotten check-out.
 */
export function AttendanceCorrectionsDialog({ employeeUuid, employeeName, initialDay }: {
  employeeUuid: string;
  employeeName: string;
  initialDay: string;
}) {
  const { t } = useLanguage();
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [day, setDay] = useState(initialDay);
  const [time, setTime] = useState("");
  const [direction, setDirection] = useState<AttendanceDirection>("out");
  const [note, setNote] = useState("");

  const url = `/attendance/entries?${new URLSearchParams({ employee_uuid: employeeUuid, start: day, end: day })}`;
  const { data, isLoading } = useQuery<{ entries: AttendanceEntry[] }>({
    queryKey: [url],
    queryFn: async () => await apiRequest(url),
    enabled: open && !!day,
  });

  const refresh = () =>
    queryClient.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith("/attendance/") });
  const fail = (error: unknown) =>
    toast({ title: t("common.error"), description: apiErrorMessage(error, t("hr.correctionFailed")), variant: "destructive" });

  const voidEntry = useMutation({
    mutationFn: async ({ uuid, reason }: { uuid: string; reason: string }) =>
      await apiRequest(`/attendance/entries/${uuid}/void`, { method: "POST", body: { reason } }),
    onSuccess: () => {
      refresh();
      toast({ title: t("common.success"), description: t("hr.entryVoided") });
    },
    onError: fail,
  });

  const addEntry = useMutation({
    mutationFn: async () =>
      await apiRequest("/attendance/entries", {
        method: "POST",
        body: { employee_uuid: employeeUuid, day, time, direction, note: note.trim() },
      }),
    onSuccess: () => {
      refresh();
      setTime("");
      setNote("");
      toast({ title: t("common.success"), description: t("hr.entryAdded") });
    },
    onError: fail,
  });

  const entries = data?.entries ?? [];

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (next) setDay(initialDay);
      }}
    >
      <DialogTrigger asChild>
        <Button variant="ghost" size="sm" className="h-7 px-2 text-xs">
          {t("hr.corrections")}
        </Button>
      </DialogTrigger>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("hr.correctionsFor", { name: employeeName })}</DialogTitle>
          <DialogDescription>{t("hr.correctionsDescription")}</DialogDescription>
        </DialogHeader>

        <div className="space-y-1">
          <Label htmlFor="corr-day">{t("hr.day")}</Label>
          <Input id="corr-day" type="date" value={day} onChange={(e) => setDay(e.target.value)} className="h-9 w-48" />
        </div>

        {isLoading ? (
          <div className="h-16 animate-pulse rounded bg-gray-100" />
        ) : entries.length === 0 ? (
          <p className="text-sm text-muted-foreground">{t("hr.noEntries")}</p>
        ) : (
          <ul className="max-h-64 overflow-y-auto rounded-md border px-3">
            {entries.map((e) => (
              <EntryRow
                key={e.uuid}
                entry={e}
                busy={voidEntry.isPending}
                onVoid={(reason) => voidEntry.mutate({ uuid: e.uuid, reason })}
              />
            ))}
          </ul>
        )}

        <form
          className="space-y-3 rounded-md border p-3"
          onSubmit={(e) => {
            e.preventDefault();
            addEntry.mutate();
          }}
        >
          <p className="text-sm font-medium">{t("hr.addEntry")}</p>
          <div className="flex flex-wrap items-end gap-3">
            <div className="space-y-1">
              <Label htmlFor="corr-time">{t("hr.time")}</Label>
              <Input id="corr-time" type="time" value={time} onChange={(e) => setTime(e.target.value)} required className="h-9" />
            </div>
            <div className="space-y-1">
              <Label htmlFor="corr-direction">{t("hr.direction")}</Label>
              <select id="corr-direction" className={selectClass} value={direction}
                      onChange={(e) => setDirection(e.target.value as AttendanceDirection)}>
                <option value="in">{t("hr.in")}</option>
                <option value="out">{t("hr.out")}</option>
              </select>
            </div>
          </div>
          <div className="space-y-1">
            <Label htmlFor="corr-note">{t("hr.note")}</Label>
            <Input id="corr-note" value={note} onChange={(e) => setNote(e.target.value)} required
                   placeholder={t("hr.notePlaceholder")} />
          </div>
          <Button type="submit" disabled={addEntry.isPending || !time || !note.trim()}>
            {t("hr.add")}
          </Button>
        </form>
      </DialogContent>
    </Dialog>
  );
}
