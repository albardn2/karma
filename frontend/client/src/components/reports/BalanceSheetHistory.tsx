import { Fragment, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Loader2, Save, Trash2 } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { apiErrorMessage, apiRequest, queryClient } from "@/lib/queryClient";
import { useLanguage } from "@/contexts/LanguageContext";
import { useToast } from "@/hooks/use-toast";
import { fmtMoney } from "@/components/analytics/shared";

type Label = { en: string; ar: string };
export interface SavedSheet {
  filters: { as_of: string; cash: number; debt: number };
  sections: {
    key: string;
    label: Label;
    lines: { key: string; label: Label; amount: number | null }[];
    total: { label: Label; amount: number };
  }[];
  total_liabilities_and_equity: number;
}
export interface Snapshot {
  uuid: string;
  month: string; // YYYY-MM
  as_of: string;
  input_currency: string;
  cash: number;
  debt: number;
  created_by_name: string | null;
  updated_at: string;
  sheet: SavedSheet | null;
}

const LIST_KEY = "/balance-sheet-snapshot/";

export function useSnapshots(ccy: string) {
  return useQuery<{ snapshots: Snapshot[]; total: number }>({
    queryKey: [LIST_KEY, ccy],
    queryFn: () => apiRequest(`${LIST_KEY}?target_currency=${ccy}&per_page=24`),
    retry: false,
  });
}

export function monthLabel(month: string, lang: string) {
  const [y, m] = month.split("-").map(Number);
  return new Intl.DateTimeFormat(lang === "ar" ? "ar" : "en", { month: "short", year: "numeric" }).format(new Date(y, m - 1, 1));
}

/** "Save for <month>": the month's one saved sheet, replaced (after asking) if there is one. */
export function SaveSnapshotButton({
  asOf,
  ccy,
  cash,
  debt,
  existing,
  disabled,
}: {
  asOf: string;
  ccy: string;
  cash: string;
  debt: string;
  existing: Snapshot | undefined;
  disabled?: boolean;
}) {
  const { t, lang } = useLanguage();
  const { toast } = useToast();
  const [confirm, setConfirm] = useState(false);
  const month = monthLabel(asOf.slice(0, 7), lang);

  const save = useMutation({
    mutationFn: () =>
      apiRequest(LIST_KEY, {
        method: "POST",
        body: { as_of: asOf, target_currency: ccy, cash: Number(cash || 0), debt: Number(debt || 0) },
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [LIST_KEY] });
      toast({ title: t("reports.bsSaved", { month }) });
    },
    onError: (e) => toast({ title: t("reports.bsSaveFailed"), description: apiErrorMessage(e), variant: "destructive" }),
  });

  return (
    <>
      <Button
        size="sm"
        onClick={() => (existing ? setConfirm(true) : save.mutate())}
        disabled={disabled || save.isPending}
        data-testid="bs-save"
      >
        {save.isPending ? <Loader2 className="w-4 h-4 animate-spin me-1.5" /> : <Save className="w-4 h-4 me-1.5" />}
        {t("reports.bsSaveFor", { month })}
      </Button>
      <AlertDialog open={confirm} onOpenChange={setConfirm}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("reports.bsReplaceTitle", { month })}</AlertDialogTitle>
            <AlertDialogDescription>
              {existing &&
                t("reports.bsReplaceBody", {
                  asOf: existing.as_of,
                  date: new Date(existing.updated_at).toLocaleString(),
                  by: existing.created_by_name ?? "—",
                })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
            <AlertDialogAction onClick={() => save.mutate()} data-testid="bs-save-confirm">
              {t("reports.bsReplace")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}

/** Saved month-end sheets side by side, oldest to newest, with the change on the latest month. */
export function BalanceSheetHistory({ ccy }: { ccy: string }) {
  const { t, te, lang } = useLanguage();
  const { toast } = useToast();
  const { data, isLoading, error } = useSnapshots(ccy);
  const [toDelete, setToDelete] = useState<Snapshot | null>(null);

  const remove = useMutation({
    mutationFn: (uuid: string) => apiRequest(`${LIST_KEY}${uuid}`, { method: "DELETE" }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: [LIST_KEY] }),
    onError: (e) => toast({ title: t("reports.bsDeleteFailed"), description: apiErrorMessage(e), variant: "destructive" }),
  });

  // newest 12 months, shown oldest -> newest so the eye reads the trend left to right
  const months = [...(data?.snapshots ?? [])].slice(0, 12).reverse();
  const withSheet = months.filter((m) => m.sheet);
  const base = withSheet[withSheet.length - 1]?.sheet;
  const latest = withSheet[withSheet.length - 1];
  const prev = withSheet[withSheet.length - 2];

  const amount = (s: Snapshot, section: string, line?: string) => {
    const sec = s.sheet?.sections.find((x) => x.key === section);
    if (!sec) return null;
    if (!line) return sec.total.amount;
    return sec.lines.find((l) => l.key === line)?.amount ?? null;
  };
  const cell = (v: number | null | undefined) => (v === null || v === undefined ? "—" : fmtMoney(v));
  const change = (a: number | null, b: number | null) => (a === null || b === null ? null : a - b);

  return (
    <Card data-testid="bs-history">
      <CardHeader className="pb-2">
        <CardTitle className="text-base">{t("reports.bsHistory")}</CardTitle>
        <p className="text-xs text-gray-500">{t("reports.bsHistoryDesc", { ccy: te(ccy) })}</p>
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <div className="h-32 rounded-lg bg-gray-50 animate-pulse" />
        ) : error ? (
          <p className="text-sm text-red-600">{t("reports.loadFailed")} {apiErrorMessage(error)}</p>
        ) : !base ? (
          <p className="text-sm text-gray-500">{t("reports.bsHistoryEmpty")}</p>
        ) : (
          <div className="overflow-auto">
            <table className="w-full text-sm border-collapse" data-testid="bs-history-table">
              <thead>
                <tr className="border-b">
                  <th className="py-2 pe-4 text-start font-semibold text-gray-700 sticky start-0 bg-white" />
                  {withSheet.map((s) => (
                    <th key={s.uuid} className="py-2 px-3 text-end font-semibold text-gray-700 whitespace-nowrap">
                      <div className="inline-flex items-center gap-1">
                        {monthLabel(s.month, lang)}
                        <button
                          type="button"
                          className="text-gray-300 hover:text-red-600"
                          onClick={() => setToDelete(s)}
                          aria-label={t("reports.bsDelete")}
                          data-testid={`bs-delete-${s.month}`}
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                      <div className="text-[11px] font-normal text-gray-400">{s.as_of}</div>
                    </th>
                  ))}
                  {prev && (
                    <th className="py-2 ps-3 text-end font-semibold text-gray-700 whitespace-nowrap">{t("reports.bsChange")}</th>
                  )}
                </tr>
              </thead>
              <tbody>
                {base.sections.map((sec) => (
                  <Fragment key={sec.key}>
                    <tr>
                      <td colSpan={withSheet.length + 2} className="pt-3 pb-1 font-bold text-gray-900">{sec.label[lang]}</td>
                    </tr>
                    {[...sec.lines.map((l) => ({ key: l.key, label: l.label, total: false })), { key: "", label: sec.total.label, total: true }].map((row) => {
                      const d = latest && prev ? change(amount(latest, sec.key, row.key || undefined), amount(prev, sec.key, row.key || undefined)) : null;
                      return (
                        <tr key={row.key || "total"} className={row.total ? "border-t-2 border-gray-300 font-semibold" : "border-b border-gray-100"}>
                          <td className={`py-1.5 pe-4 sticky start-0 bg-white ${row.total ? "" : "ps-4 text-gray-700"}`}>{row.label[lang]}</td>
                          {withSheet.map((s) => {
                            const v = amount(s, sec.key, row.key || undefined);
                            return (
                              <td key={s.uuid} className={`py-1.5 px-3 text-end tabular-nums ${v !== null && v < 0 ? "text-red-600" : ""}`}>
                                <span dir="ltr">{cell(v)}</span>
                              </td>
                            );
                          })}
                          {prev && (
                            <td className={`py-1.5 ps-3 text-end tabular-nums ${d === null || Math.abs(d) < 0.005 ? "text-gray-400" : d > 0 ? "text-emerald-700" : "text-red-600"}`}>
                              <span dir="ltr">{d === null ? "—" : `${d > 0 ? "+" : ""}${fmtMoney(d)}`}</span>
                            </td>
                          )}
                        </tr>
                      );
                    })}
                  </Fragment>
                ))}
              </tbody>
            </table>
            {months.length > withSheet.length && (
              <p className="mt-2 text-xs text-gray-500">{t("reports.bsHistoryNoRate", { ccy: te(ccy) })}</p>
            )}
          </div>
        )}
      </CardContent>

      <AlertDialog open={!!toDelete} onOpenChange={(o) => !o && setToDelete(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{toDelete && t("reports.bsDeleteTitle", { month: monthLabel(toDelete.month, lang) })}</AlertDialogTitle>
            <AlertDialogDescription>{t("reports.bsDeleteBody")}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => toDelete && remove.mutate(toDelete.uuid)}
              className="bg-red-600 hover:bg-red-700"
              data-testid="bs-delete-confirm"
            >
              {t("reports.bsDelete")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Card>
  );
}
