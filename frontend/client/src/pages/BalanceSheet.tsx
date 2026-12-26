import { Fragment, useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "wouter";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, ChevronDown, ChevronLeft, ChevronRight, FileSpreadsheet, Loader2, Printer } from "lucide-react";
import { DashboardShell } from "@/components/DashboardShell";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { API_BASE_URL } from "@/lib/config";
import { useLanguage } from "@/contexts/LanguageContext";
import { useToast } from "@/hooks/use-toast";
import { fmtMoney, useDebounced } from "@/components/analytics/shared";
import { BalanceSheetHistory, SaveSnapshotButton, monthLabel, useSnapshots } from "@/components/reports/BalanceSheetHistory";

type Label = { en: string; ar: string };
interface Child {
  label: Label;
  amount: number;
  quantity?: number;
  unit?: string | null;
  type_label?: Label | null;
  cost?: number | null;
  depreciation?: number | null;
}
interface Line {
  key: string;
  label: Label;
  amount: number | null;
  children: Child[];
  entered?: boolean;
  breakdown?: {
    from: string;
    sales: number;
    cost_of_sales: number;
    expenses: number;
    uncosted_sales: number;
  };
}
interface Section {
  key: "assets" | "liabilities" | "equity";
  label: Label;
  lines: Line[];
  total: { label: Label; amount: number };
}
interface Payload {
  target_currency: string;
  filters: { as_of: string; cash: number; debt: number };
  sections: Section[];
  total_liabilities_and_equity: number;
  stock: { uncosted_lots: number; negative_lots: number };
  unconverted: { count: number; by_currency: Record<string, number> };
}

function ymd(d: Date) {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** Amount input: digits, one decimal point, thousands commas ignored. */
function cleanAmount(v: string) {
  return v.replace(/[^\d.]/g, "").replace(/(\..*)\./g, "$1");
}

export default function BalanceSheet() {
  const { t, te, lang } = useLanguage();
  const { toast } = useToast();
  const [asOf, setAsOf] = useState(ymd(new Date()));
  const [ccy, setCcy] = useState("USD");
  const [cash, setCash] = useState("");
  const [debt, setDebt] = useState("");
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [exporting, setExporting] = useState(false);
  const [printing, setPrinting] = useState(false);
  // cash and debt typed for THIS date; until then they come from its saved sheet
  const [touched, setTouched] = useState(false);

  // typing a figure should not fire a request per keystroke
  const cashQ = useDebounced(cash, 400);
  const debtQ = useDebounced(debt, 400);
  const params = useMemo(() => {
    const p = new URLSearchParams({ as_of: asOf, target_currency: ccy });
    if (cashQ) p.set("cash", cashQ);
    if (debtQ) p.set("debt", debtQ);
    return p.toString();
  }, [asOf, ccy, cashQ, debtQ]);

  const { data, isLoading, isFetching, error } = useQuery<Payload>({
    queryKey: ["/dashboard/reports/balance-sheet", params],
    queryFn: () => apiRequest(`/dashboard/reports/balance-sheet?${params}`),
    retry: false,
    placeholderData: (prev) => prev,
  });
  const forbidden = !!error && /^403/.test((error as Error).message || "");

  const { data: snaps } = useSnapshots(ccy);
  const monthSnap = snaps?.snapshots.find((s) => s.month === asOf.slice(0, 7));
  // a date that was saved reopens with the cash and debt it was saved with
  useEffect(() => {
    if (touched) return;
    const exact = snaps?.snapshots.find((s) => s.as_of === asOf && s.sheet);
    // a date with no save starts empty, so the previous date's figures are
    // never carried into it (and saved as its month's cash and debt)
    setCash(exact?.sheet?.filters.cash ? String(exact.sheet.filters.cash) : "");
    setDebt(exact?.sheet?.filters.debt ? String(exact.sheet.filters.debt) : "");
  }, [snaps, asOf, ccy, touched]);

  const money = (v: number | null | undefined) => (v === null || v === undefined ? "—" : fmtMoney(v));
  const toggle = (key: string) => setOpen((o) => ({ ...o, [key]: !o[key] }));

  const notes: string[] = [];
  if (data) {
    notes.push(t("reports.bsBasis", { ccy: te(data.target_currency) }));
    notes.push(t("reports.bsEquityNote"));
    if (!cash || !debt) notes.push(t("reports.bsEnterNote"));
    if (data.stock.negative_lots) notes.push(t("reports.bsNegativeLots", { count: data.stock.negative_lots }));
    if (data.stock.uncosted_lots) notes.push(t("reports.bsUncostedLots", { count: data.stock.uncosted_lots }));
    if (data.unconverted?.count) {
      const detail = Object.entries(data.unconverted.by_currency)
        .map(([k, v]) => `${fmtMoney(v)} ${te(k)}`)
        .join(", ");
      notes.push(t("reports.unconverted", { count: data.unconverted.count, detail }));
    }
  }

  async function exportExcel() {
    setExporting(true);
    try {
      const token = localStorage.getItem("auth_token");
      const res = await fetch(`${API_BASE_URL}/dashboard/reports/balance-sheet?${params}&format=xlsx&lang=${lang}`, {
        headers: { "ngrok-skip-browser-warning": "true", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      });
      if (!res.ok) throw new Error(`${res.status}: ${(await res.text()) || res.statusText}`);
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = `balance-sheet-${asOf}.xlsx`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (e) {
      toast({ title: t("reports.exportFailed"), description: apiErrorMessage(e), variant: "destructive" });
    } finally {
      setExporting(false);
    }
  }

  // same print-to-PDF path as the other reports (index.css `printing-report`)
  useEffect(() => {
    if (!printing) return;
    document.body.classList.add("printing-report");
    const done = () => {
      document.body.classList.remove("printing-report");
      setPrinting(false);
    };
    window.addEventListener("afterprint", done, { once: true });
    const id = window.setTimeout(() => window.print(), 50);
    return () => {
      window.clearTimeout(id);
      window.removeEventListener("afterprint", done);
      document.body.classList.remove("printing-report");
    };
  }, [printing]);

  const Back = lang === "ar" ? ArrowRight : ArrowLeft;
  // collapsed rows point along the reading direction; open ones point down
  const Closed = lang === "ar" ? ChevronLeft : ChevronRight;

  function childDetail(c: Child) {
    if (c.quantity !== undefined) return `${c.quantity.toLocaleString()} ${c.unit ? te(c.unit) : ""}`;
    if (c.cost !== undefined && c.cost !== null)
      return t("reports.bsAssetDetail", { cost: fmtMoney(c.cost), dep: fmtMoney(c.depreciation ?? 0) });
    return "";
  }

  function Sheet({ print = false }: { print?: boolean }) {
    if (!data) return null;
    return (
      <table className="w-full text-sm border-collapse" data-testid="balance-sheet-table">
        <tbody>
          {data.sections.map((sec) => (
            <Fragment key={sec.key}>
              <tr>
                <td colSpan={3} className="pt-4 pb-1 font-bold text-gray-900 text-base">{sec.label[lang]}</td>
              </tr>
              {sec.lines.map((ln) => {
                const expandable = ln.children.length > 0 || !!ln.breakdown;
                const isOpen = print || !!open[ln.key];
                return (
                  <Fragment key={ln.key}>
                    <tr
                      className={`border-b ${expandable && !print ? "cursor-pointer hover:bg-gray-50" : ""}`}
                      onClick={expandable && !print ? () => toggle(ln.key) : undefined}
                      data-testid={`bs-line-${ln.key}`}
                    >
                      <td className="py-2 ps-4 text-gray-800">
                        <span className="inline-flex items-center gap-1.5">
                          {!print && (expandable ? (isOpen ? <ChevronDown className="w-4 h-4 text-gray-400" /> : <Closed className="w-4 h-4 text-gray-400" />) : <span className="w-4" />)}
                          {ln.label[lang]}
                          {ln.entered && <span className="text-xs text-gray-400">({t("reports.bsEntered")})</span>}
                        </span>
                      </td>
                      <td />
                      <td className={`py-2 pe-2 text-end tabular-nums ${Number(ln.amount) < 0 ? "text-red-600" : "text-gray-900"}`}>
                        <span dir="ltr">{money(ln.amount)}</span>
                      </td>
                    </tr>
                    {isOpen &&
                      ln.children.map((c, i) => (
                        <tr key={i} className="border-b border-gray-100 bg-gray-50/60 text-gray-600">
                          <td className="py-1.5 ps-12">
                            {c.label[lang]}
                            {c.type_label && <span className="ms-2 text-xs text-gray-400">{c.type_label[lang]}</span>}
                          </td>
                          <td className="py-1.5 text-end text-xs tabular-nums text-gray-500"><span dir="ltr">{childDetail(c)}</span></td>
                          <td className="py-1.5 pe-2 text-end tabular-nums"><span dir="ltr">{money(c.amount)}</span></td>
                        </tr>
                      ))}
                    {isOpen && ln.breakdown && (
                      <>
                        {(
                          [
                            ["bsSales", ln.breakdown.sales],
                            ["bsCostOfSales", -ln.breakdown.cost_of_sales],
                            ["bsExpenses", -ln.breakdown.expenses],
                          ] as const
                        ).map(([k, v]) => (
                          <tr key={k} className="border-b border-gray-100 bg-gray-50/60 text-gray-600">
                            <td className="py-1.5 ps-12">{t(`reports.${k}`)}</td>
                            <td className="py-1.5 text-end text-xs text-gray-400">{k === "bsSales" ? t("reports.bsSince", { date: ln.breakdown!.from }) : ""}</td>
                            <td className={`py-1.5 pe-2 text-end tabular-nums ${v < 0 ? "text-red-600" : ""}`}><span dir="ltr">{money(v)}</span></td>
                          </tr>
                        ))}
                      </>
                    )}
                  </Fragment>
                );
              })}
              <tr className="border-t-2 border-gray-300">
                <td className="py-2 ps-4 font-semibold text-gray-900">{sec.total.label[lang]}</td>
                <td />
                <td className={`py-2 pe-2 text-end font-semibold tabular-nums ${sec.total.amount < 0 ? "text-red-600" : "text-gray-900"}`}>
                  <span dir="ltr">{money(sec.total.amount)}</span>
                </td>
              </tr>
            </Fragment>
          ))}
          <tr className="border-t-4 border-double border-gray-400">
            <td className="py-2.5 ps-4 font-bold text-gray-900">{t("reports.bsTotalLE")}</td>
            <td />
            <td className="py-2.5 pe-2 text-end font-bold tabular-nums"><span dir="ltr">{money(data.total_liabilities_and_equity)}</span></td>
          </tr>
        </tbody>
      </table>
    );
  }

  const ready = !!data && !error;
  return (
    <DashboardShell>
      <div className="flex items-start justify-between flex-wrap gap-3">
        <div>
          <Link href="/dashboards" className="inline-flex items-center gap-1 text-xs text-gray-500 hover:text-gray-900">
            <Back className="w-3.5 h-3.5" />
            {t("reports.backToAll")}
          </Link>
          <h2 className="text-2xl font-bold text-gray-900 mt-1">{t("reports.balanceSheet")}</h2>
          <p className="text-sm text-gray-600">{t("reports.balanceSheetDesc")}</p>
        </div>
        {!forbidden && (
          <div className="flex items-center gap-2">
            <SaveSnapshotButton asOf={asOf} ccy={ccy} cash={cash} debt={debt} existing={monthSnap} disabled={!ready} />
            <Button variant="outline" size="sm" onClick={exportExcel} disabled={!ready || exporting} data-testid="report-export-xlsx">
              {exporting ? <Loader2 className="w-4 h-4 animate-spin me-1.5" /> : <FileSpreadsheet className="w-4 h-4 me-1.5" />}
              {t("reports.exportExcel")}
            </Button>
            <Button variant="outline" size="sm" onClick={() => setPrinting(true)} disabled={!ready} data-testid="report-export-pdf">
              <Printer className="w-4 h-4 me-1.5" />
              {t("reports.exportPdf")}
            </Button>
          </div>
        )}
      </div>

      {forbidden ? (
        <Card>
          <CardContent className="pt-6 text-sm text-gray-500">{t("reports.notAssigned")}</CardContent>
        </Card>
      ) : (
        <>
          <Card>
            <CardContent className="pt-4 pb-4">
              <div className="flex flex-wrap items-end gap-3">
                <Field label={t("reports.asOf")}>
                  <Input
                    type="date"
                    value={asOf}
                    max={ymd(new Date())}
                    onChange={(e) => {
                      if (!e.target.value) return;
                      setAsOf(e.target.value);
                      setTouched(false);
                    }}
                    className="w-40"
                    data-testid="report-as-of"
                  />
                </Field>
                <Field label={t("reports.currency")}>
                  <Select value={ccy} onValueChange={setCcy}>
                    <SelectTrigger className="w-28" data-testid="report-currency"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      {["USD", "SYP"].map((c) => (
                        <SelectItem key={c} value={c}>{te(c)}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </Field>
                <Field label={t("reports.bsCashInput", { ccy: te(ccy) })}>
                  <Input inputMode="decimal" value={cash} onChange={(e) => {
                      setCash(cleanAmount(e.target.value));
                      setTouched(true);
                    }} placeholder="0" className="w-40" data-testid="bs-cash" />
                </Field>
                <Field label={t("reports.bsDebtInput", { ccy: te(ccy) })}>
                  <Input inputMode="decimal" value={debt} onChange={(e) => {
                      setDebt(cleanAmount(e.target.value));
                      setTouched(true);
                    }} placeholder="0" className="w-40" data-testid="bs-debt" />
                </Field>
                {isFetching && <Loader2 className="w-4 h-4 animate-spin text-gray-400 mb-2.5" />}
              </div>
              {monthSnap && (
                <p className="mt-3 text-xs text-gray-500" data-testid="bs-saved-note">
                  {t("reports.bsSavedNote", {
                    month: monthLabel(monthSnap.month, lang),
                    asOf: monthSnap.as_of,
                    date: new Date(monthSnap.updated_at).toLocaleString(),
                    by: monthSnap.created_by_name ?? "—",
                  })}
                </p>
              )}
            </CardContent>
          </Card>

          <Card>
            <CardContent className="py-2 px-4">
              {isLoading ? (
                <div className="h-64 my-2 rounded-lg bg-gray-50 animate-pulse" />
              ) : error ? (
                <div className="p-4 text-sm text-red-600">{t("reports.loadFailed")} {apiErrorMessage(error)}</div>
              ) : (
                <div className="max-w-3xl">
                  <Sheet />
                </div>
              )}
            </CardContent>
          </Card>

          {data && (
            <div className="space-y-1 text-xs text-gray-500">
              {notes.map((n) => (
                <p key={n}>{n}</p>
              ))}
            </div>
          )}

          <BalanceSheetHistory ccy={ccy} />
        </>
      )}

      {printing && data &&
        createPortal(
          <div className="report-print-view" dir={lang === "ar" ? "rtl" : "ltr"}>
            <h1>{t("reports.balanceSheet")}</h1>
            <p className="report-print-meta">
              {t("reports.asOf")} {asOf} · {t("reports.currency")}: {te(data.target_currency)}
            </p>
            <p className="report-print-meta">{t("reports.generated", { date: new Date().toLocaleString() })}</p>
            <Sheet print />
            <div className="report-print-notes">
              {notes.map((n) => (
                <p key={n}>{n}</p>
              ))}
            </div>
          </div>,
          document.body,
        )}
    </DashboardShell>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <span className="text-xs font-medium text-gray-500">{label}</span>
      {children}
    </div>
  );
}
