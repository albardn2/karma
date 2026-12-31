import { Fragment, useEffect, useState } from "react";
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
import { fmtMoney } from "@/components/analytics/shared";

type Label = { en: string; ar: string };
type Period = "this" | "last" | "ytd";
type Values = Record<Period, number | null>;
interface Child {
  label: Label;
  group: Label | null;
  group_key: string | null;
  values: Values;
  pct: number | null;
}
interface Line {
  key: string;
  kind: "header" | "line" | "subtotal" | "result";
  label: Label;
  values?: Values;
  pct?: number | null;
  children?: Child[];
  /** the cost of sales reconciliation under the statement: not part of the profit */
  memo?: boolean;
}
interface Payload {
  target_currency: string;
  filters: { month: string; from: string; to: string };
  periods: Record<Period, { from: string; to: string }>;
  lines: Line[];
  uncosted_sales: Record<Period, number>;
  stock: { uncosted_lots: number; negative_lots: number; estimated_lots: number };
  unconverted: { count: number; by_currency: Record<string, number> };
}

function thisMonth() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

export default function IncomeStatement() {
  const { t, te, lang } = useLanguage();
  const { toast } = useToast();
  const [month, setMonth] = useState(thisMonth());
  const [ccy, setCcy] = useState("USD");
  const [open, setOpen] = useState<Record<string, boolean>>({});
  const [exporting, setExporting] = useState(false);
  const [printing, setPrinting] = useState(false);

  const params = new URLSearchParams({ month, target_currency: ccy }).toString();
  const { data, isLoading, isFetching, error } = useQuery<Payload>({
    queryKey: ["/dashboard/reports/income-statement", params],
    queryFn: () => apiRequest(`/dashboard/reports/income-statement?${params}`),
    retry: false,
    placeholderData: (prev) => prev,
  });
  const forbidden = !!error && /^403/.test((error as Error).message || "");

  const money = (v: number | null | undefined) => (v === null || v === undefined ? "—" : fmtMoney(v));
  const pct = (v: number | null | undefined) => (v === null || v === undefined ? "" : `${v.toFixed(1)}%`);
  const toggle = (key: string) => setOpen((o) => ({ ...o, [key]: !o[key] }));

  const notes: string[] = [];
  if (data) {
    notes.push(t("reports.isBasis", { ccy: te(data.target_currency) }));
    notes.push(t("reports.isCostBasis"));
    notes.push(t("reports.isExpenseBasis"));
    notes.push(t("reports.isReconNote"));
    if (data.uncosted_sales.this > 0)
      notes.push(t("reports.isUncosted", { amount: fmtMoney(data.uncosted_sales.this) }));
    if (data.stock.estimated_lots) notes.push(t("reports.isEstimated", { count: data.stock.estimated_lots }));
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
      const res = await fetch(`${API_BASE_URL}/dashboard/reports/income-statement?${params}&format=xlsx&lang=${lang}`, {
        headers: { "ngrok-skip-browser-warning": "true", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
      });
      if (!res.ok) throw new Error(`${res.status}: ${(await res.text()) || res.statusText}`);
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = `income-statement-${month}.xlsx`;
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
  const num = "py-2 pe-3 text-end tabular-nums whitespace-nowrap";
  const red = (v: number | null | undefined) => (v !== null && v !== undefined && v < 0 ? "text-red-600" : "");

  function periodHead(p: Period) {
    if (!data) return "";
    const r = data.periods[p];
    return p === "last" ? r.from.slice(0, 7) : `${r.from} – ${r.to}`;
  }

  function Statement({ print = false }: { print?: boolean }) {
    if (!data) return null;
    return (
      <table className="w-full text-sm border-collapse" data-testid="income-statement-table">
        <thead>
          <tr className="border-b-2 border-gray-300 text-gray-700">
            <th className="py-2 ps-2 text-start font-semibold">{t("reports.isLine")}</th>
            <th className="py-2 pe-3 text-end font-semibold">
              {t("reports.isThis")}
              <div className="text-xs font-normal text-gray-400" dir="ltr">{periodHead("this")}</div>
            </th>
            <th className="py-2 pe-3 text-end font-semibold">{t("reports.isPct")}</th>
            <th className="py-2 pe-3 text-end font-semibold">
              {t("reports.isLast")}
              <div className="text-xs font-normal text-gray-400" dir="ltr">{periodHead("last")}</div>
            </th>
            <th className="py-2 pe-3 text-end font-semibold">
              {t("reports.isYtd")}
              <div className="text-xs font-normal text-gray-400" dir="ltr">{periodHead("ytd")}</div>
            </th>
          </tr>
        </thead>
        <tbody>
          {data.lines.map((ln) => {
            if (ln.kind === "header") {
              return (
                <tr key={ln.key}>
                  <td
                    colSpan={5}
                    className={ln.memo ? "pt-8 pb-1 ps-2 font-semibold text-gray-600" : "pt-4 pb-1 ps-2 font-bold text-gray-900 text-base"}
                  >
                    {ln.label[lang]}
                  </td>
                </tr>
              );
            }
            const v = ln.values!;
            const kids = ln.children ?? [];
            const expandable = kids.length > 0;
            const isOpen = print || !!open[ln.key];
            const total = ln.kind !== "line";
            const rowCls = ln.memo
              ? total
                ? "border-t border-gray-300 font-semibold text-gray-700"
                : "border-b text-gray-600"
              : ln.kind === "result"
                ? "border-t-2 border-gray-400 bg-gray-50 font-bold text-gray-900"
                : ln.kind === "subtotal"
                  ? "border-t border-gray-300 font-semibold text-gray-900"
                  : "border-b text-gray-800";
            let lastGroup: string | null = null;
            return (
              <Fragment key={ln.key}>
                <tr
                  className={`${rowCls} ${expandable && !print ? "cursor-pointer hover:bg-gray-50" : ""}`}
                  onClick={expandable && !print ? () => toggle(ln.key) : undefined}
                  data-testid={`is-line-${ln.key}`}
                >
                  <td className={`py-2 ${total ? "ps-2" : "ps-4"}`}>
                    <span className="inline-flex items-center gap-1.5">
                      {!print && !total && (expandable ? (isOpen ? <ChevronDown className="w-4 h-4 text-gray-400" /> : <Closed className="w-4 h-4 text-gray-400" />) : <span className="w-4" />)}
                      {ln.label[lang]}
                    </span>
                  </td>
                  <td className={`${num} ${red(v.this)}`}><span dir="ltr">{money(v.this)}</span></td>
                  <td className={`${num} text-gray-500 font-normal`}><span dir="ltr">{pct(ln.pct)}</span></td>
                  <td className={`${num} ${red(v.last)}`}><span dir="ltr">{money(v.last)}</span></td>
                  <td className={`${num} ${red(v.ytd)}`}><span dir="ltr">{money(v.ytd)}</span></td>
                </tr>
                {isOpen &&
                  kids.map((c, i) => {
                    const head = c.group && c.group_key !== lastGroup;
                    lastGroup = c.group_key;
                    return (
                      <Fragment key={i}>
                        {head && (
                          <tr className="bg-gray-50/60">
                            <td colSpan={5} className="pt-2 pb-1 ps-12 text-xs font-semibold uppercase tracking-wide text-gray-500">
                              {c.group![lang]}
                            </td>
                          </tr>
                        )}
                        <tr className="border-b border-gray-100 bg-gray-50/60 text-gray-600">
                          <td className="py-1.5 ps-12">{c.label[lang]}</td>
                          <td className={`${num} py-1.5 ${red(c.values.this)}`}><span dir="ltr">{money(c.values.this)}</span></td>
                          <td className={`${num} py-1.5 text-gray-400`}><span dir="ltr">{pct(c.pct)}</span></td>
                          <td className={`${num} py-1.5 ${red(c.values.last)}`}><span dir="ltr">{money(c.values.last)}</span></td>
                          <td className={`${num} py-1.5 ${red(c.values.ytd)}`}><span dir="ltr">{money(c.values.ytd)}</span></td>
                        </tr>
                      </Fragment>
                    );
                  })}
              </Fragment>
            );
          })}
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
          <h2 className="text-2xl font-bold text-gray-900 mt-1">{t("reports.incomeStatement")}</h2>
          <p className="text-sm text-gray-600">{t("reports.incomeStatementDesc")}</p>
        </div>
        {!forbidden && (
          <div className="flex items-center gap-2">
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
                <Field label={t("reports.isMonth")}>
                  <Input
                    type="month"
                    value={month}
                    max={thisMonth()}
                    onChange={(e) => e.target.value && setMonth(e.target.value)}
                    className="w-44"
                    data-testid="is-month"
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
                {isFetching && <Loader2 className="w-4 h-4 animate-spin text-gray-400 mb-2.5" />}
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardContent className="py-2 px-4 overflow-x-auto">
              {isLoading ? (
                <div className="h-64 my-2 rounded-lg bg-gray-50 animate-pulse" />
              ) : error ? (
                <div className="p-4 text-sm text-red-600">{t("reports.loadFailed")} {apiErrorMessage(error)}</div>
              ) : (
                <div className="max-w-5xl">
                  <Statement />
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
        </>
      )}

      {printing && data &&
        createPortal(
          <div className="report-print-view" dir={lang === "ar" ? "rtl" : "ltr"}>
            <h1>{t("reports.incomeStatement")}</h1>
            <p className="report-print-meta">
              {t("reports.isMonth")} {data.filters.month} · {t("reports.currency")}: {te(data.target_currency)}
            </p>
            <p className="report-print-meta">{t("reports.generated", { date: new Date().toLocaleString() })}</p>
            <Statement print />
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
