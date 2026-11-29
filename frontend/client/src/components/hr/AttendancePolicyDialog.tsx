import { useEffect, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Settings } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useToast } from "@/hooks/use-toast";
import { useLanguage } from "@/contexts/LanguageContext";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import type { AttendancePolicy } from "@/lib/hr";

// Python weekday numbers, in the order a Syrian week is read (Saturday first)
const WEEKDAYS = [5, 6, 0, 1, 2, 3, 4];

const hhmm = (value: string) => value.slice(0, 5);

export function AttendancePolicyDialog({ policy }: { policy: AttendancePolicy }) {
  const { t } = useLanguage();
  const { toast } = useToast();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [workStart, setWorkStart] = useState(hhmm(policy.work_start));
  const [workEnd, setWorkEnd] = useState(hhmm(policy.work_end));
  const [grace, setGrace] = useState(String(policy.late_grace_minutes));
  const [weekend, setWeekend] = useState<number[]>(policy.weekend_days);

  useEffect(() => {
    if (!open) return;
    setWorkStart(hhmm(policy.work_start));
    setWorkEnd(hhmm(policy.work_end));
    setGrace(String(policy.late_grace_minutes));
    setWeekend(policy.weekend_days);
  }, [open, policy]);

  const save = useMutation({
    mutationFn: async () =>
      await apiRequest("/attendance/policy", {
        method: "PUT",
        body: {
          work_start: workStart,
          work_end: workEnd,
          late_grace_minutes: Number(grace),
          weekend_days: weekend,
        },
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({
        predicate: (q) => String(q.queryKey[0]).startsWith("/attendance/"),
      });
      setOpen(false);
      toast({ title: t("common.success"), description: t("hr.policySaved") });
    },
    onError: (error: unknown) => {
      toast({
        title: t("common.error"),
        description: apiErrorMessage(error, t("hr.policySaveFailed")),
        variant: "destructive",
      });
    },
  });

  const toggleDay = (day: number, checked: boolean) =>
    setWeekend((prev) => (checked ? [...prev, day] : prev.filter((d) => d !== day)));

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline" className="gap-2">
          <Settings className="h-4 w-4" />
          {t("hr.workingHours")}
        </Button>
      </DialogTrigger>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{t("hr.workingHours")}</DialogTitle>
          <DialogDescription>{t("hr.workingHoursDescription")}</DialogDescription>
        </DialogHeader>
        <form
          className="space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            save.mutate();
          }}
        >
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-2">
              <Label htmlFor="work_start">{t("hr.workStart")}</Label>
              <Input id="work_start" type="time" value={workStart} onChange={(e) => setWorkStart(e.target.value)} required />
            </div>
            <div className="space-y-2">
              <Label htmlFor="work_end">{t("hr.workEnd")}</Label>
              <Input id="work_end" type="time" value={workEnd} onChange={(e) => setWorkEnd(e.target.value)} required />
            </div>
          </div>
          <div className="space-y-2">
            <Label htmlFor="grace">{t("hr.graceMinutes")}</Label>
            <Input id="grace" type="number" min={0} max={240} value={grace} onChange={(e) => setGrace(e.target.value)} required />
          </div>
          <div className="space-y-2">
            <Label>{t("hr.weekendDays")}</Label>
            <div className="grid grid-cols-2 gap-2">
              {WEEKDAYS.map((day) => (
                <label key={day} className="flex items-center gap-2 text-sm">
                  <Checkbox
                    checked={weekend.includes(day)}
                    onCheckedChange={(checked) => toggleDay(day, checked === true)}
                  />
                  {t(`hr.weekday_${day}`)}
                </label>
              ))}
            </div>
          </div>
          <DialogFooter>
            <Button type="submit" disabled={save.isPending}>
              {t("common.save")}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
