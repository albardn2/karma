import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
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
import { useLanguage } from "@/contexts/LanguageContext";
import { BRAND, fmtMoney } from "@/components/analytics/shared";

/** One row of the sku-cost-margin report (the fields this panel reads). */
export interface SkuRow {
  material_uuid: string;
  material: string;
  sku: string;
  unit: string | null;
  latest_cost: number | null;
  avg_price: number | null;
}

type Label = { en: string; ar: string };
interface Lot {
  inventory_uuid: string;
  lot_id: string;
  date: string;
  cost: number | null;
  quantity: number;
  source_label: Label;
}
interface History {
  material: string;
  unit: string | null;
  target_currency: string;
  lots: Lot[];
  sales: { month: string; avg_price: number; quantity: number }[];
}

const COST = BRAND;
const PRICE = "#10b981";

/** Margin is profit as a share of the PRICE; markup is profit as a share of the COST. */
export function marginMath(cost: number | null, price: number | null) {
  if (cost === null || price === null || !(price > 0)) return null;
  const profit = price - cost;
  return {
    profit,
    margin: (profit / price) * 100,
    markup: cost > 0 ? (profit / cost) * 100 : null,
  };
}

/** Selling price that gives `marginPct` on `cost`; null when the margin cannot be reached. */
export function priceForMargin(cost: number | null, marginPct: number | null) {
  if (cost === null || marginPct === null || marginPct >= 100) return null;
  return cost / (1 - marginPct / 100);
}

function num(v: string): number | null {
  if (v.trim() === "") return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

const pct = (v: number | null | undefined) => (v === null || v === undefined ? "—" : `${v.toFixed(1)}%`);

export function SkuCostPanel({
  rows,
  selected,
  onSelect,
  ccy,
}: {
  rows: SkuRow[];
  selected: string;
  onSelect: (uuid: string) => void;
  ccy: string;
}) {
  const { t, te, lang } = useLanguage();
  const row = rows.find((r) => r.material_uuid === selected);

  const { data: history, isLoading, error } = useQuery<History>({
    queryKey: ["/dashboard/reports/sku-cost-margin/history", selected, ccy],
    queryFn: () =>
      apiRequest(
        `/dashboard/reports/sku-cost-margin/history?material_uuid=${encodeURIComponent(selected)}&target_currency=${ccy}`,
      ),
    enabled: !!selected,
    retry: false,
  });

  // One point per month: the last costed lot made that month, and that month's
  // average selling price. Lines connect across months with no lot or no sale.
  const chart = useMemo(() => {
    if (!history) return [];
    const byMonth = new Map<string, { month: string; cost?: number; price?: number }>();
    const at = (m: string) => byMonth.get(m) ?? byMonth.set(m, { month: m }).get(m)!;
    for (const lot of history.lots) {
      if (lot.cost !== null) at(lot.date.slice(0, 7)).cost = lot.cost;
    }
    for (const s of history.sales) at(s.month).price = s.avg_price;
    return Array.from(byMonth.values()).sort((a, b) => a.month.localeCompare(b.month));
  }, [history]);

  const seriesName = (key: string) => (key === "cost" ? t("reports.skuCostPerUnit") : t("reports.skuAvgPrice"));
  const unit = row?.unit ? te(row.unit) : "";

  return (
    <div className="grid gap-4 lg:grid-cols-3">
      <Card className="lg:col-span-2">
        <CardHeader className="pb-2 flex flex-row items-center justify-between gap-3 space-y-0 flex-wrap">
          <CardTitle className="text-base">{t("reports.skuHistory")}</CardTitle>
          <SkuSelect rows={rows} value={selected} onChange={onSelect} testId="sku-history-select" />
        </CardHeader>
        <CardContent>
          {!selected ? (
            <p className="text-sm text-gray-500">{t("reports.skuPickOne")}</p>
          ) : isLoading ? (
            <div className="h-64 rounded-lg bg-gray-50 animate-pulse" />
          ) : error ? (
            <p className="text-sm text-red-600">{t("reports.loadFailed")} {apiErrorMessage(error)}</p>
          ) : !history || chart.length === 0 ? (
            <p className="text-sm text-gray-500">{t("reports.skuNoHistory")}</p>
          ) : (
            <>
              <div className="h-64" dir="ltr" data-testid="sku-history-chart">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={chart} margin={{ top: 8, right: 12, bottom: 4, left: 4 }}>
                    <CartesianGrid strokeDasharray="3 3" vertical={false} />
                    <XAxis dataKey="month" tick={{ fontSize: 12 }} />
                    <YAxis tick={{ fontSize: 12 }} width={56} tickFormatter={(v: number) => fmtMoney(v)} />
                    <Tooltip
                      formatter={(v: number, key: string) => [`${fmtMoney(v)} ${te(ccy)}`, seriesName(key)]}
                    />
                    <Legend formatter={(key: string) => seriesName(key)} />
                    <Line type="monotone" dataKey="cost" stroke={COST} strokeWidth={2} dot={{ r: 3 }} connectNulls isAnimationActive={false} />
                    <Line type="monotone" dataKey="price" stroke={PRICE} strokeWidth={2} dot={{ r: 3 }} connectNulls isAnimationActive={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
              <p className="mt-2 text-xs text-gray-500">{t("reports.skuHistoryNote")}</p>
              {history.lots.length > 0 && (
                <div className="mt-3 overflow-auto max-h-56 border rounded-md">
                  <table className="w-full text-sm" data-testid="sku-lots-table">
                    <thead className="bg-gray-50 sticky top-0">
                      <tr>
                        <th className="px-3 py-1.5 text-start font-medium text-gray-700">{t("reports.skuLotDate")}</th>
                        <th className="px-3 py-1.5 text-start font-medium text-gray-700">{t("reports.skuLotId")}</th>
                        <th className="px-3 py-1.5 text-start font-medium text-gray-700">{t("reports.skuCostFrom")}</th>
                        <th className="px-3 py-1.5 text-end font-medium text-gray-700">{t("reports.skuLotQty")}</th>
                        <th className="px-3 py-1.5 text-end font-medium text-gray-700">{t("reports.skuCostPerUnit")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {[...history.lots].reverse().map((lot) => (
                        <tr key={lot.inventory_uuid} className="border-t">
                          <td className="px-3 py-1.5 whitespace-nowrap">{lot.date}</td>
                          <td className="px-3 py-1.5 whitespace-nowrap font-mono text-xs">{lot.lot_id}</td>
                          <td className="px-3 py-1.5">{lot.source_label[lang]}</td>
                          <td className="px-3 py-1.5 text-end tabular-nums"><span dir="ltr">{lot.quantity.toLocaleString()} {unit}</span></td>
                          <td className="px-3 py-1.5 text-end tabular-nums">
                            <span dir="ltr">{lot.cost === null ? t("reports.skuCostUnknown") : fmtMoney(lot.cost)}</span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>

      <MarginCalculator rows={rows} selected={selected} onSelect={onSelect} ccy={ccy} />
    </div>
  );
}

function SkuSelect({
  rows,
  value,
  onChange,
  testId,
}: {
  rows: SkuRow[];
  value: string;
  onChange: (v: string) => void;
  testId: string;
}) {
  const { t } = useLanguage();
  return (
    <Select value={value || undefined} onValueChange={onChange}>
      <SelectTrigger className="w-64" data-testid={testId}>
        <SelectValue placeholder={t("reports.skuPickOne")} />
      </SelectTrigger>
      <SelectContent>
        {rows.map((r) => (
          <SelectItem key={r.material_uuid} value={r.material_uuid}>
            {r.material}
            {r.sku && r.sku !== r.material ? ` · ${r.sku}` : ""}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

function MarginCalculator({
  rows,
  selected,
  onSelect,
  ccy,
}: {
  rows: SkuRow[];
  selected: string;
  onSelect: (uuid: string) => void;
  ccy: string;
}) {
  const { t, te } = useLanguage();
  const row = rows.find((r) => r.material_uuid === selected);
  const [cost, setCost] = useState("");
  const [price, setPrice] = useState("");
  const [target, setTarget] = useState("");

  // a new SKU (or a new currency) starts from that SKU's latest lot cost
  useEffect(() => {
    setCost(row?.latest_cost !== null && row?.latest_cost !== undefined ? String(row.latest_cost) : "");
    setPrice("");
  }, [row?.material_uuid, row?.latest_cost]);

  const c = num(cost);
  const result = marginMath(c, num(price));
  const suggested = priceForMargin(c, num(target));
  const money = (v: number) => `${fmtMoney(v)} ${te(ccy)}`;

  return (
    <Card data-testid="margin-calculator">
      <CardHeader className="pb-2">
        <CardTitle className="text-base">{t("reports.calcTitle")}</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <SkuSelect rows={rows} value={selected} onChange={onSelect} testId="calc-sku-select" />

        <label className="block space-y-1">
          <span className="text-xs text-gray-500">{t("reports.calcCost", { ccy: te(ccy) })}</span>
          <Input type="number" inputMode="decimal" min={0} step="any" value={cost} onChange={(e) => setCost(e.target.value)} data-testid="calc-cost" />
          {row && row.latest_cost === null && <span className="text-xs text-amber-600">{t("reports.calcNoCost")}</span>}
        </label>

        <label className="block space-y-1">
          <span className="text-xs text-gray-500">{t("reports.calcPrice", { ccy: te(ccy) })}</span>
          <Input type="number" inputMode="decimal" min={0} step="any" value={price} onChange={(e) => setPrice(e.target.value)} data-testid="calc-price" />
        </label>
        {row && row.avg_price !== null && (
          <Button type="button" variant="outline" size="sm" onClick={() => setPrice(String(row.avg_price))}>
            {t("reports.calcUseAvg")} <span dir="ltr" className="ms-1">{fmtMoney(row.avg_price)}</span>
          </Button>
        )}

        <div className="rounded-lg bg-gray-50 p-3 space-y-1.5 text-sm" data-testid="calc-result">
          <ResultLine label={t("reports.calcMargin")} value={result ? pct(result.margin) : "—"} tone={result ? (result.margin < 0 ? "bad" : "good") : undefined} big />
          <ResultLine label={t("reports.calcMarkup")} value={result ? pct(result.markup) : "—"} />
          <ResultLine label={t("reports.calcProfit")} value={result ? money(result.profit) : "—"} tone={result && result.profit < 0 ? "bad" : undefined} />
        </div>

        <div className="border-t pt-3 space-y-1">
          <span className="text-xs text-gray-500">{t("reports.calcTarget")}</span>
          <div className="flex items-center gap-2">
            <Input type="number" inputMode="decimal" max={99.9} step="any" value={target} onChange={(e) => setTarget(e.target.value)} className="w-28" data-testid="calc-target" />
            <span className="text-sm text-gray-600">%</span>
            <span className="text-sm text-gray-700 ms-auto" data-testid="calc-target-price">
              {suggested === null ? "—" : <span dir="ltr">{money(suggested)}</span>}
            </span>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}

function ResultLine({ label, value, tone, big }: { label: string; value: string; tone?: "good" | "bad"; big?: boolean }) {
  const colour = tone === "bad" ? "text-red-600" : tone === "good" ? "text-emerald-700" : "text-gray-900";
  return (
    <div className="flex items-baseline justify-between gap-3">
      <span className="text-gray-600">{label}</span>
      <span dir="ltr" className={`tabular-nums font-semibold ${big ? "text-lg" : ""} ${colour}`}>{value}</span>
    </div>
  );
}
