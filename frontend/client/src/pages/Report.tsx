import { useEffect, useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { Link } from "wouter";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Check,
  ChevronsUpDown,
  FileSpreadsheet,
  Loader2,
  Printer,
} from "lucide-react";
import { DashboardShell } from "@/components/DashboardShell";
import { Card, CardContent } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Checkbox } from "@/components/ui/checkbox";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { API_BASE_URL } from "@/lib/config";
import { IMPLEMENTED_REPORTS, visibleReports } from "@/lib/dashboards";
import { useAuth } from "@/contexts/AuthContext";
import { useLanguage } from "@/contexts/LanguageContext";
import { useToast } from "@/hooks/use-toast";
import { fmtMoney } from "@/components/analytics/shared";
import { SkuCostPanel, type SkuRow } from "@/components/reports/SkuCostPanel";

export type ReportId =
  | "aging-receivables"
  | "customer-balances"
  | "open-receivables"
  | "sales-summary"
  | "sku-cost-margin";

type Kind = "text" | "money" | "int" | "number" | "date" | "pct";
interface Column {
  key: string;
  kind: Kind;
  label: { en: string; ar: string };
  /** long free text (order items, notes): wraps instead of widening the row */
  wrap?: boolean;
}
interface Payload {
  report: ReportId;
  target_currency: string;
  filters: Record<string, unknown>;
  columns: Column[];
  rows: Record<string, any>[];
  totals: Record<string, any>;
  unconverted: { count: number; by_currency: Record<string, number> };
}
interface FilterOptions {
  customers: { uuid: string; name: string; category: string }[];
  categories: string[];
  material_types: string[];
  currencies: string[];
}

const ALL = "__all";

// What each report filters on. Receivables are a snapshot "as of" a day; sales
// cover a range of invoice dates.
const SPEC: Record<ReportId, { range: boolean; minDays?: boolean; zero?: boolean; materialType?: boolean; groupBy?: boolean }> = {
  "aging-receivables": { range: false },
  "customer-balances": { range: false, zero: true },
  "open-receivables": { range: false, minDays: true },
  "sales-summary": { range: true, materialType: true, groupBy: true },
  // the date range and customer filters narrow the SELLING side; cost is the
  // latest lot whatever the range
  "sku-cost-margin": { range: true },
};

// Sales summary rows: per material, per customer category, or both.
const GROUP_BY_LABELS: Record<string, string> = {
  material: "reports.groupByMaterial",
  category: "reports.groupByCategory",
  category_material: "reports.groupByCategoryMaterial",
};

/** Local calendar day as YYYY-MM-DD (toISOString would give the UTC day). */
function ymd(d: Date) {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

function isNumeric(kind: Kind) {
  return kind === "money" || kind === "int" || kind === "number" || kind === "pct";
}

function formatCell(col: Column, v: any, lang: "en" | "ar"): string {
  if (v === null || v === undefined || v === "") return "—";
  if (typeof v === "object" && v[lang] !== undefined) return v[lang];
  switch (col.kind) {
    case "money":
      return fmtMoney(v);
    case "int":
      return Number(v).toLocaleString();
    case "number":
      return Number(v).toLocaleString(undefined, { maximumFractionDigits: 3 });
    case "pct":
      return `${Number(v).toFixed(1)}%`;
    default:
      return String(v);
  }
}

export default function Report({ reportId }: { reportId: ReportId }) {
  const { t, te, lang } = useLanguage();
  const { toast } = useToast();
  const spec = SPEC[reportId];
  const entry = IMPLEMENTED_REPORTS.find((r) => r.id === reportId)!;

  const today = ymd(new Date());
  const monthStart = ymd(new Date(new Date().getFullYear(), new Date().getMonth(), 1));
  const defaults = {
    asOf: today,
    from: monthStart,
    to: today,
    customer: "",
    category: "",
    materialType: "",
    groupBy: "material",
    minDays: "",
    ccy: "USD",
    includeZero: false,
  };
  // A link from another report can open this one pre-filtered
  // (?customer_uuid=&as_of=&target_currency=), e.g. a customer on the Customer
  // Balance Summary opening their Open Receivables Detail.
  const [f, setF] = useState(() => {
    const q = new URLSearchParams(window.location.search);
    const asOf = q.get("as_of");
    const ccy = q.get("target_currency");
    return {
      ...defaults,
      customer: q.get("customer_uuid") ?? defaults.customer,
      asOf: asOf && /^\d{4}-\d{2}-\d{2}$/.test(asOf) ? asOf : defaults.asOf,
      ccy: ccy === "USD" || ccy === "SYP" ? ccy : defaults.ccy,
    };
  });
  const set = <K extends keyof typeof defaults>(k: K, v: (typeof defaults)[K]) =>
    setF((prev) => ({ ...prev, [k]: v }));

  const [sort, setSort] = useState<{ key: string; dir: 1 | -1 } | null>(null);
  const [exporting, setExporting] = useState(false);
  const [printing, setPrinting] = useState(false);

  const params = useMemo(() => {
    const p = new URLSearchParams({ target_currency: f.ccy });
    if (spec.range) {
      p.set("from", f.from);
      p.set("to", f.to);
    } else {
      p.set("as_of", f.asOf);
    }
    if (f.customer) p.set("customer_uuid", f.customer);
    if (f.category) p.set("category", f.category);
    if (spec.materialType && f.materialType) p.set("material_type", f.materialType);
    if (spec.groupBy && f.groupBy !== "material") p.set("group_by", f.groupBy);
    if (spec.minDays && f.minDays) p.set("min_days", f.minDays);
    if (spec.zero && f.includeZero) p.set("include_zero", "1");
    return p.toString();
  }, [f, spec]);

  const { data: options } = useQuery<FilterOptions>({
    queryKey: ["/dashboard/reports/filters"],
    queryFn: () => apiRequest("/dashboard/reports/filters"),
    staleTime: 5 * 60 * 1000,
  });

  const { data, isLoading, isFetching, error } = useQuery<Payload>({
    queryKey: ["/dashboard/reports", reportId, params],
    queryFn: () => apiRequest(`/dashboard/reports/${reportId}?${params}`),
    retry: false,
    placeholderData: (prev) => prev,
  });

  const forbidden = !!error && /^403/.test((error as Error).message || "");

  // Customer Balance Summary: each customer links to their open items, on the
  // same day and in the same currency, when the role can see that report.
  const { user } = useAuth();
  const canOpenItems = visibleReports(user?.dashboards).some((r) => r.id === "open-receivables");
  const linkFor =
    reportId === "customer-balances" && canOpenItems
      ? (r: Record<string, any>, key: string) =>
          key === "customer" && r.customer_uuid
            ? `/dashboards/reports/open-receivables?${new URLSearchParams({
                customer_uuid: r.customer_uuid,
                as_of: f.asOf,
                target_currency: f.ccy,
              })}`
            : undefined
      : undefined;

  // SKU cost and margin: the product the history chart and calculator follow.
  // Starts on the first product with a known cost; clicking a row changes it.
  const isSku = reportId === "sku-cost-margin";
  const [sku, setSku] = useState("");
  useEffect(() => {
    if (!isSku || !data?.rows.length) return;
    if (sku && data.rows.some((r) => r.material_uuid === sku)) return;
    const first = data.rows.find((r) => r.latest_cost !== null) ?? data.rows[0];
    setSku(first.material_uuid);
  }, [isSku, data, sku]);

  const rows = useMemo(() => {
    const list = [...(data?.rows ?? [])];
    if (sort) {
      list.sort((a, b) => {
        const av = a[sort.key];
        const bv = b[sort.key];
        const as = typeof av === "object" && av ? av[lang] : av;
        const bs = typeof bv === "object" && bv ? bv[lang] : bv;
        if (as === bs) return 0;
        if (as === null || as === undefined) return 1;
        if (bs === null || bs === undefined) return -1;
        return (typeof as === "number" ? as - bs : String(as).localeCompare(String(bs))) * sort.dir;
      });
    }
    return list;
  }, [data, sort, lang]);

  const customerName = options?.customers.find((c) => c.uuid === f.customer)?.name;
  const filterSummary = [
    spec.range ? `${t("reports.from")} ${f.from} ${t("reports.to")} ${f.to}` : `${t("reports.asOf")} ${f.asOf}`,
    customerName && `${t("reports.customer")}: ${customerName}`,
    f.category && `${t("reports.category")}: ${te(f.category)}`,
    spec.materialType && f.materialType && `${t("reports.materialType")}: ${te(f.materialType)}`,
    spec.groupBy && `${t("reports.groupBy")}: ${t(GROUP_BY_LABELS[f.groupBy])}`,
    spec.minDays && f.minDays && `${t("reports.minDays")}: ${f.minDays}`,
    `${t("reports.currency")}: ${te(f.ccy)}`,
  ]
    .filter(Boolean)
    .join(" · ");

  const notes: string[] = [];
  if (data) {
    const ccy = te(data.target_currency);
    notes.push(t(spec.range ? "reports.basisSales" : "reports.basisAsOf", { ccy }));
    if (reportId === "aging-receivables" || reportId === "open-receivables") notes.push(t("reports.basisAging"));
    if (isSku) notes.push(t("reports.basisSkuCost"));
    if (reportId === "sales-summary") notes.push(t("reports.basisCost"));
    const byCcy = data.totals?.open_by_currency as Record<string, number> | undefined;
    if (byCcy && Object.keys(byCcy).length) {
      const detail = Object.entries(byCcy).map(([k, v]) => `${fmtMoney(v)} ${te(k)}`).join(", ");
      notes.push(t("reports.openByCurrency", { detail }));
    }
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
      const res = await fetch(
        `${API_BASE_URL}/dashboard/reports/${reportId}?${params}&format=xlsx&lang=${lang}`,
        {
          headers: {
            "ngrok-skip-browser-warning": "true",
            ...(token ? { Authorization: `Bearer ${token}` } : {}),
          },
        },
      );
      if (!res.ok) throw new Error(`${res.status}: ${(await res.text()) || res.statusText}`);
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${reportId}-${spec.range ? f.to : f.asOf}.xlsx`;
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

  // PDF goes through the browser's print dialog ("Save as PDF"): it lays out
  // Arabic and RTL correctly with the fonts already on the page, which no
  // server-side PDF library here does without extra font setup. The print view
  // is a portal on <body>; the `printing-report` class hides the app around it.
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
  const ready = !!data && !forbidden && !error;

  return (
    <DashboardShell>
      <div className="flex items-start justify-between flex-wrap gap-3">
        <div>
          <Link href="/dashboards" className="inline-flex items-center gap-1 text-xs text-gray-500 hover:text-gray-900">
            <Back className="w-3.5 h-3.5" />
            {t("reports.backToAll")}
          </Link>
          <h2 className="text-2xl font-bold text-gray-900 mt-1">{t(entry.titleKey)}</h2>
          <p className="text-sm text-gray-600">{t(entry.descKey)}</p>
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
                {spec.range ? (
                  <>
                    <Field label={t("reports.from")}>
                      <Input type="date" value={f.from} max={f.to} onChange={(e) => e.target.value && set("from", e.target.value)} className="w-40" data-testid="report-from" />
                    </Field>
                    <Field label={t("reports.to")}>
                      <Input type="date" value={f.to} min={f.from} onChange={(e) => e.target.value && set("to", e.target.value)} className="w-40" data-testid="report-to" />
                    </Field>
                  </>
                ) : (
                  <Field label={t("reports.asOf")}>
                    <Input type="date" value={f.asOf} onChange={(e) => e.target.value && set("asOf", e.target.value)} className="w-40" data-testid="report-as-of" />
                  </Field>
                )}

                <Field label={t("reports.customer")}>
                  <CustomerPicker
                    customers={options?.customers ?? []}
                    value={f.customer}
                    onChange={(v) => set("customer", v)}
                  />
                </Field>

                <Field label={t("reports.category")}>
                  <Select value={f.category || ALL} onValueChange={(v) => set("category", v === ALL ? "" : v)}>
                    <SelectTrigger className="w-44" data-testid="report-category"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value={ALL}>{t("reports.allCategories")}</SelectItem>
                      {(options?.categories ?? []).map((c) => (
                        <SelectItem key={c} value={c}>{te(c)}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </Field>

                {spec.materialType && (
                  <Field label={t("reports.materialType")}>
                    <Select value={f.materialType || ALL} onValueChange={(v) => set("materialType", v === ALL ? "" : v)}>
                      <SelectTrigger className="w-44" data-testid="report-material-type"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        <SelectItem value={ALL}>{t("reports.allTypes")}</SelectItem>
                        {(options?.material_types ?? []).map((m) => (
                          <SelectItem key={m} value={m}>{te(m)}</SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </Field>
                )}

                {spec.groupBy && (
                  <Field label={t("reports.groupBy")}>
                    <Select value={f.groupBy} onValueChange={(v) => set("groupBy", v)}>
                      <SelectTrigger className="w-48" data-testid="report-group-by"><SelectValue /></SelectTrigger>
                      <SelectContent>
                        {Object.entries(GROUP_BY_LABELS).map(([v, key]) => (
                          <SelectItem key={v} value={v}>{t(key)}</SelectItem>
                        ))}
                      </SelectContent>
                    </Select>
                  </Field>
                )}

                {spec.minDays && (
                  <Field label={t("reports.minDays")}>
                    <Input type="number" min={0} step={1} value={f.minDays} onChange={(e) => set("minDays", e.target.value.replace(/\D/g, ""))} className="w-28" data-testid="report-min-days" />
                  </Field>
                )}

                <Field label={t("reports.currency")}>
                  <Select value={f.ccy} onValueChange={(v) => set("ccy", v)}>
                    <SelectTrigger className="w-28" data-testid="report-currency"><SelectValue /></SelectTrigger>
                    <SelectContent>
                      {(options?.currencies ?? ["USD", "SYP"]).map((c) => (
                        <SelectItem key={c} value={c}>{te(c)}</SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </Field>

                {spec.zero && (
                  <label className="flex items-center gap-2 text-sm text-gray-700 h-9">
                    <Checkbox checked={f.includeZero} onCheckedChange={(v) => set("includeZero", v === true)} data-testid="report-include-zero" />
                    {t("reports.includeZero")}
                  </label>
                )}

                <Button variant="ghost" size="sm" onClick={() => setF(defaults)} className="h-9">
                  {t("reports.reset")}
                </Button>
                {isFetching && <Loader2 className="w-4 h-4 animate-spin text-gray-400 mb-2.5" />}
              </div>
            </CardContent>
          </Card>

          <Card>
            <CardContent className="p-0">
              {isLoading ? (
                <div className="h-64 m-4 rounded-lg bg-gray-50 animate-pulse" />
              ) : error ? (
                <div className="p-6 text-sm text-red-600">{t("reports.loadFailed")} {apiErrorMessage(error)}</div>
              ) : data && rows.length === 0 ? (
                <div className="p-6 text-sm text-gray-500">{t("reports.noRows")}</div>
              ) : data ? (
                <div className="overflow-auto max-h-[65vh]">
                  <ReportTable
                    data={data}
                    rows={rows}
                    lang={lang}
                    totalLabel={t("reports.total")}
                    sort={sort}
                    onSort={(key) =>
                      setSort((s) => (s?.key === key ? (s.dir === 1 ? { key, dir: -1 } : null) : { key, dir: 1 }))
                    }
                    selectedKey={isSku ? sku : undefined}
                    linkFor={linkFor}
                    onRowClick={isSku ? (r) => setSku(r.material_uuid) : undefined}
                  />
                </div>
              ) : null}
            </CardContent>
          </Card>

          {data && (
            <div className="space-y-1 text-xs text-gray-500">
              <p>{t("reports.rows", { count: rows.length })}</p>
              {notes.map((n) => (
                <p key={n}>{n}</p>
              ))}
            </div>
          )}

          {isSku && data && data.rows.length > 0 && (
            <SkuCostPanel rows={data.rows as SkuRow[]} selected={sku} onSelect={setSku} ccy={data.target_currency} />
          )}
        </>
      )}

      {printing && data &&
        createPortal(
          <div className="report-print-view" dir={lang === "ar" ? "rtl" : "ltr"}>
            <h1>{t(entry.titleKey)}</h1>
            <p className="report-print-meta">{filterSummary}</p>
            <p className="report-print-meta">{t("reports.generated", { date: new Date().toLocaleString() })}</p>
            <ReportTable data={data} rows={rows} lang={lang} totalLabel={t("reports.total")} print />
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

function CustomerPicker({
  customers,
  value,
  onChange,
}: {
  customers: FilterOptions["customers"];
  value: string;
  onChange: (v: string) => void;
}) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  const selected = customers.find((c) => c.uuid === value);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="outline" role="combobox" aria-expanded={open} className="w-64 justify-between font-normal" data-testid="report-customer">
          <span className="truncate">{selected ? selected.name : t("reports.allCustomers")}</span>
          <ChevronsUpDown className="w-4 h-4 opacity-50 shrink-0" />
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-72 p-0" align="start">
        <Command>
          <CommandInput placeholder={t("reports.searchCustomer")} />
          <CommandList>
            <CommandEmpty>{t("reports.noCustomerFound")}</CommandEmpty>
            <CommandGroup>
              <CommandItem
                value={`__all ${t("reports.allCustomers")}`}
                onSelect={() => {
                  onChange("");
                  setOpen(false);
                }}
              >
                <Check className={`w-4 h-4 me-2 ${value ? "opacity-0" : "opacity-100"}`} />
                {t("reports.allCustomers")}
              </CommandItem>
              {customers.map((c) => (
                <CommandItem
                  key={c.uuid}
                  value={`${c.name} ${c.uuid}`}
                  onSelect={() => {
                    onChange(c.uuid);
                    setOpen(false);
                  }}
                >
                  <Check className={`w-4 h-4 me-2 ${value === c.uuid ? "opacity-100" : "opacity-0"}`} />
                  <span className="truncate">{c.name}</span>
                </CommandItem>
              ))}
            </CommandGroup>
          </CommandList>
        </Command>
      </PopoverContent>
    </Popover>
  );
}

function ReportTable({
  data,
  rows,
  lang,
  totalLabel,
  sort,
  onSort,
  print = false,
  selectedKey,
  onRowClick,
  linkFor,
}: {
  data: Payload;
  rows: Record<string, any>[];
  lang: "en" | "ar";
  totalLabel: string;
  sort?: { key: string; dir: 1 | -1 } | null;
  onSort?: (key: string) => void;
  print?: boolean;
  /** material_uuid of the highlighted row, for reports whose rows drive a panel */
  selectedKey?: string;
  onRowClick?: (row: Record<string, any>) => void;
  /** a cell that opens another page (e.g. a customer's open items) */
  linkFor?: (row: Record<string, any>, key: string) => string | undefined;
}) {
  const hasTotals = Object.keys(data.totals ?? {}).length > 0;
  const cols = data.columns;
  const head = print ? "" : "sticky top-0 z-10 bg-gray-50";
  const foot = print ? "" : "sticky bottom-0 bg-gray-100";
  return (
    <table className="w-full text-sm border-collapse">
      <thead>
        <tr>
          {cols.map((c) => (
            <th
              key={c.key}
              className={`${head} px-3 py-2 font-semibold text-gray-700 border-b whitespace-nowrap ${
                isNumeric(c.kind) ? "text-end" : "text-start"
              } ${onSort ? "cursor-pointer select-none hover:text-gray-900" : ""}`}
              onClick={onSort ? () => onSort(c.key) : undefined}
            >
              <span className="inline-flex items-center gap-1">
                {c.label[lang]}
                {sort?.key === c.key &&
                  (sort.dir === 1 ? <ArrowUp className="w-3 h-3" /> : <ArrowDown className="w-3 h-3" />)}
              </span>
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map((r, i) => (
          <tr
            key={r.uuid ?? r.customer_uuid ?? (r.category_key !== undefined ? `${r.category_key}|${r.material_uuid ?? ""}` : r.material_uuid) ?? i}
            className={`border-b last:border-b-0 hover:bg-gray-50 ${onRowClick ? "cursor-pointer" : ""} ${
              selectedKey && r.material_uuid === selectedKey ? "bg-indigo-50 hover:bg-indigo-50" : ""
            }`}
            onClick={onRowClick ? () => onRowClick(r) : undefined}
          >
            {cols.map((c, ci) => (
              <td
                key={c.key}
                className={`px-3 py-1.5 ${ci === 0 && !print ? "min-w-[14rem]" : ""} ${
                  isNumeric(c.kind)
                    ? "text-end tabular-nums whitespace-nowrap"
                    : ci === 0
                      ? "text-start"
                      : c.wrap
                        ? "text-start min-w-[12rem] max-w-[22rem] whitespace-normal"
                        : "text-start whitespace-nowrap"
                } ${c.kind === "money" && Number(r[c.key]) < 0 ? "text-red-600" : "text-gray-800"}`}
              >
                {isNumeric(c.kind) ? (
                  // numbers stay left-to-right in Arabic, or -10.00 reads as 10.00-
                  <span dir="ltr">{formatCell(c, r[c.key], lang)}</span>
                ) : (() => {
                  const href = !print && linkFor ? linkFor(r, c.key) : undefined;
                  return href ? (
                    <Link href={href} className="text-blue-700 hover:underline" data-testid={`report-link-${c.key}`}>
                      {formatCell(c, r[c.key], lang)}
                    </Link>
                  ) : (
                    formatCell(c, r[c.key], lang)
                  );
                })()}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
      {hasTotals && (
        <tfoot>
          <tr>
            {cols.map((c, i) => {
              const v = data.totals?.[c.key];
              return (
                <td
                  key={c.key}
                  className={`${foot} px-3 py-2 font-semibold text-gray-900 border-t-2 ${
                    isNumeric(c.kind) ? "text-end tabular-nums whitespace-nowrap" : "text-start"
                  }`}
                >
                  {i === 0 ? totalLabel : isNumeric(c.kind) && typeof v === "number" ? <span dir="ltr">{formatCell(c, v, lang)}</span> : ""}
                </td>
              );
            })}
          </tr>
        </tfoot>
      )}
    </table>
  );
}
