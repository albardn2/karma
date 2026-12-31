import { Fragment, useEffect, useState } from "react";
import { useQuery, keepPreviousData } from "@tanstack/react-query";
import { Link } from "wouter";
import { apiRequest } from "@/lib/queryClient";
import { cn, formatCurrency } from "@/lib/utils";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { AppLayout } from "@/components/layout/AppLayout";
import { ManualAddInventoryDialog } from "@/components/inventory/ManualAddInventoryDialog";
import { CostCurrencyToggle, type CostCurrency } from "@/components/inventory/CostCurrencyToggle";
import { useLanguage } from "@/contexts/LanguageContext";
import { ArrowDown, ChevronRight, Package, Search } from "lucide-react";

interface SummaryLot {
  uuid: string;
  lot_id: string | null;
  current_quantity: number;
  original_quantity: number;
  created_at: string;
  is_active: boolean;
  cost_per_unit: number | null;
  value: number | null;
  is_next_out: boolean;
  cost_is_estimated: boolean;
}

interface MaterialSummary {
  material_uuid: string;
  material_name: string;
  sku: string | null;
  material_type: string | null;
  unit: string | null;
  on_hand: number;
  lots_in_stock: number;
  value: number | null;
  value_partial: boolean;
  lots: SummaryLot[];
}

interface SummaryPage {
  materials: MaterialSummary[];
  totals: {
    materials: number;
    materials_in_stock: number;
    lots_in_stock: number;
  };
  type_counts: Record<string, number>;
  cost_currency: string;
  total_count: number;
  page: number;
  per_page: number;
  pages: number;
}

type Sort = "name" | "quantity";
type StockFilter = "all" | "in" | "out";

// the material types a warehouse holds, finished goods first (the API lists rows in this order too)
const STOCK_TYPES = ["product", "prepared", "raw_material"] as const;

// One colour per material type, used on the row's edge and its badge, so raw
// materials and finished goods can be told apart at a glance under "All".
const TYPE_STYLE: Record<string, { edge: string; dot: string; badge: string }> = {
  raw_material: {
    edge: "border-s-amber-500",
    dot: "bg-amber-500",
    badge: "bg-amber-100 text-amber-800 dark:bg-amber-900/40 dark:text-amber-200",
  },
  prepared: {
    edge: "border-s-sky-500",
    dot: "bg-sky-500",
    badge: "bg-sky-100 text-sky-800 dark:bg-sky-900/40 dark:text-sky-200",
  },
  product: {
    edge: "border-s-emerald-500",
    dot: "bg-emerald-500",
    badge: "bg-emerald-100 text-emerald-800 dark:bg-emerald-900/40 dark:text-emerald-200",
  },
};
const OTHER_TYPE_STYLE = {
  edge: "border-s-slate-300",
  dot: "bg-slate-300",
  badge: "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-200",
};

const EPS = 1e-9;
const qtyFmt = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });

export default function Inventory() {
  const { t, te } = useLanguage();
  const [materialType, setMaterialType] = useState<string>("all");
  const [searchInput, setSearchInput] = useState("");
  const [search, setSearch] = useState("");
  const [warehouse, setWarehouse] = useState<string>("all");
  const [stock, setStock] = useState<StockFilter>("all");
  const [showEmptyLots, setShowEmptyLots] = useState(false);
  const [sort, setSort] = useState<Sort>("name");
  const [page, setPage] = useState(1);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [costCurrency, setCostCurrency] = useState<CostCurrency>("SYP");
  const perPage = 25;

  // type-as-you-go search without a request per keystroke
  useEffect(() => {
    const id = setTimeout(() => {
      setSearch(searchInput.trim());
      setPage(1);
    }, 300);
    return () => clearTimeout(id);
  }, [searchInput]);

  const { data: warehousesData } = useQuery<{ warehouses: Array<{ uuid: string; name: string }> }>({
    queryKey: ["/warehouse/", "inventory-filter"],
    queryFn: () => apiRequest("/warehouse/?page=1&per_page=100"),
  });
  const warehouses = warehousesData?.warehouses ?? [];

  const { data, isLoading, error } = useQuery<SummaryPage>({
    // keyed under "/inventory/" on purpose: adding, editing or deleting a lot
    // refreshes everything under that prefix
    queryKey: ["/inventory/", "summary", { materialType, search, warehouse, stock, sort, page, costCurrency }],
    queryFn: () => {
      const params = new URLSearchParams({
        page: String(page),
        per_page: String(perPage),
        sort,
        cost_currency: costCurrency,
      });
      if (materialType !== "all") params.set("material_type", materialType);
      if (search) params.set("search", search);
      if (warehouse !== "all") params.set("warehouse_uuid", warehouse);
      if (stock !== "all") params.set("in_stock", stock === "in" ? "true" : "false");
      return apiRequest(`/inventory/summary?${params.toString()}`);
    },
    // a filter, currency or page flip must not blank the table into skeletons
    placeholderData: keepPreviousData,
  });

  const resetPage = <T,>(set: (v: T) => void) => (v: T) => {
    set(v);
    setPage(1);
  };

  const materials = data?.materials ?? [];
  const typeCounts = data?.type_counts ?? {};
  const allCount = Object.values(typeCounts).reduce((a, b) => a + b, 0);
  const totalCount = data?.total_count ?? 0;
  const totalPages = data?.pages ?? 0;
  const allExpanded = materials.length > 0 && materials.every((m) => expanded.has(m.material_uuid));
  const filtered = materialType !== "all" || !!search || warehouse !== "all" || stock !== "all";

  const toggle = (uuid: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(uuid)) next.delete(uuid);
      else next.add(uuid);
      return next;
    });

  // the three stock types get warehouse wording ("Finished good"); anything else its enum label
  const typeLabel = (type: string | null) => (type && TYPE_STYLE[type] ? t(`inventory.kind.${type}`) : te(type));

  const money = (amount: number | null) =>
    amount == null ? t("inventory.costUnknown") : formatCurrency(amount, data?.cost_currency ?? costCurrency);

  const qty = (n: number, unit: string | null) => `${qtyFmt.format(n)}${unit ? ` ${te(unit)}` : ""}`;

  const SortHeader = ({ value, children, className }: { value: Sort; children: React.ReactNode; className?: string }) => (
    <button
      type="button"
      onClick={() => resetPage(setSort)(value)}
      className={cn(
        "inline-flex items-center gap-1 font-medium hover:text-foreground",
        sort === value ? "text-foreground" : "text-muted-foreground",
        className,
      )}
      aria-pressed={sort === value}
      data-testid={`inventory-sort-${value}`}
    >
      {children}
      {sort === value && <ArrowDown className="h-3 w-3" />}
    </button>
  );

  return (
    <AppLayout>
      <div className="space-y-5 p-6">
        {/* Title */}
        <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4">
          <div>
            <h1 className="text-3xl font-bold tracking-tight">{t("nav.inventory")}</h1>
            <p className="text-muted-foreground mt-1">{t("inventory.stockByMaterial")}</p>
          </div>
          <div className="flex items-center gap-2">
            <CostCurrencyToggle value={costCurrency} onChange={setCostCurrency} />
            <ManualAddInventoryDialog />
          </div>
        </div>

        {/* Material type tabs */}
        <div className="flex flex-wrap gap-2" role="tablist" aria-label={t("inventory.materialTypeFilter")}>
          {(["all", ...STOCK_TYPES] as const).map((type) => {
            const active = materialType === type;
            const count = type === "all" ? allCount : typeCounts[type] ?? 0;
            const dot = type === "all" ? null : TYPE_STYLE[type];
            return (
              <button
                key={type}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => resetPage(setMaterialType)(type)}
                className={cn(
                  "inline-flex items-center gap-2 rounded-full border px-3 py-1.5 text-sm transition-colors",
                  active ? "border-[#5469D4] bg-[#5469D4] text-white" : "bg-background hover:bg-muted",
                )}
                data-testid={`inventory-type-${type}`}
              >
                {dot && <span className={cn("h-2 w-2 rounded-full", dot.dot)} aria-hidden />}
                {type === "all" ? t("inventory.typeAll") : t(`inventory.typeTab.${type}`)}
                <span className={cn("text-xs tabular-nums", active ? "text-white/80" : "text-muted-foreground")}>
                  {count}
                </span>
              </button>
            );
          })}
        </div>

        {/* Filters */}
        <div className="flex flex-col lg:flex-row lg:items-center gap-3">
          <div className="relative flex-1 max-w-md">
            <Search className="absolute start-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
            <Input
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder={t("inventory.searchMaterial")}
              className="ps-9"
              data-testid="inventory-search"
            />
          </div>
          <Select value={warehouse} onValueChange={resetPage(setWarehouse)}>
            <SelectTrigger className="w-full lg:w-52" data-testid="inventory-warehouse">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t("inventory.allWarehouses")}</SelectItem>
              {warehouses.map((w) => (
                <SelectItem key={w.uuid} value={w.uuid}>
                  {w.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Select value={stock} onValueChange={(v) => resetPage(setStock)(v as StockFilter)}>
            <SelectTrigger className="w-full lg:w-44" data-testid="inventory-stock">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">{t("inventory.stockAll")}</SelectItem>
              <SelectItem value="in">{t("inventory.stockIn")}</SelectItem>
              <SelectItem value="out">{t("inventory.stockOut")}</SelectItem>
            </SelectContent>
          </Select>
          <div className="flex items-center gap-2">
            <Switch id="show-empty-lots" checked={showEmptyLots} onCheckedChange={setShowEmptyLots} />
            <Label htmlFor="show-empty-lots" className="text-sm font-normal">
              {t("inventory.showEmptyLots")}
            </Label>
          </div>
        </div>

        {/* Totals strip */}
        {data && (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <Stat label={t("inventory.kpiInStock")} value={t("inventory.kpiOf", { n: data.totals.materials_in_stock, total: data.totals.materials })} />
            <Stat label={t("inventory.kpiLots")} value={String(data.totals.lots_in_stock)} />
          </div>
        )}

        {/* Table */}
        {isLoading ? (
          <div className="space-y-2">
            {Array.from({ length: 8 }).map((_, i) => (
              <Skeleton key={i} className="h-12" />
            ))}
          </div>
        ) : error ? (
          <p className="text-sm text-destructive">{(error as Error).message}</p>
        ) : materials.length === 0 ? (
          <div className="text-center py-12 border rounded-lg">
            <div className="inline-flex items-center justify-center w-14 h-14 rounded-full bg-gradient-to-br from-[#5469D4] via-[#6B73E0] to-[#8B5CF6] mb-4">
              <Package className="h-7 w-7 text-white" />
            </div>
            <h3 className="text-lg font-semibold mb-2">{t("inventory.noItemsFound")}</h3>
            <p className="text-muted-foreground mb-6 max-w-md mx-auto">
              {filtered ? t("inventory.noMatchFilters") : t("inventory.emptyDescription")}
            </p>
            {!filtered && <ManualAddInventoryDialog />}
          </div>
        ) : (
          <div className="rounded-lg border overflow-x-auto">
            <table className="w-full text-sm" data-testid="inventory-table">
              <thead className="bg-muted/50 text-xs">
                <tr className="text-start">
                  <th className="w-10 p-2">
                    <button
                      type="button"
                      className="p-1 rounded hover:bg-muted"
                      onClick={() =>
                        setExpanded(allExpanded ? new Set() : new Set(materials.map((m) => m.material_uuid)))
                      }
                      title={allExpanded ? t("inventory.collapseAll") : t("inventory.expandAll")}
                      aria-label={allExpanded ? t("inventory.collapseAll") : t("inventory.expandAll")}
                    >
                      <ChevronRight className={cn("h-4 w-4 transition-transform rtl:rotate-180", allExpanded && "rotate-90 rtl:rotate-90")} />
                    </button>
                  </th>
                  <th className="p-3 text-start"><SortHeader value="name">{t("inventory.colMaterial")}</SortHeader></th>
                  <th className="p-3 text-end"><SortHeader value="quantity">{t("inventory.colOnHand")}</SortHeader></th>
                  <th className="p-3 text-end font-medium text-muted-foreground">{t("inventory.colLots")}</th>
                  <th className="p-3 text-end font-medium text-muted-foreground">{t("inventory.colValue")}</th>
                </tr>
              </thead>
              <tbody>
                {materials.map((m) => {
                  const open = expanded.has(m.material_uuid);
                  const style = (m.material_type && TYPE_STYLE[m.material_type]) || OTHER_TYPE_STYLE;
                  const outOfStock = m.on_hand <= EPS;
                  const lots = showEmptyLots ? m.lots : m.lots.filter((l) => Math.abs(l.current_quantity) >= EPS);
                  const hiddenLots = m.lots.length - lots.length;
                  return (
                    <Fragment key={m.material_uuid}>
                      <tr
                        className={cn(
                          "border-t border-s-4 cursor-pointer hover:bg-muted/40",
                          style.edge,
                          outOfStock && "text-muted-foreground",
                          open && "bg-muted/30",
                        )}
                        onClick={() => toggle(m.material_uuid)}
                        data-testid={`inventory-material-${m.material_uuid}`}
                      >
                        <td className="p-2 text-center">
                          <button
                            type="button"
                            className="p-1 rounded hover:bg-muted"
                            aria-expanded={open}
                            aria-label={m.material_name}
                            onClick={(e) => {
                              e.stopPropagation();
                              toggle(m.material_uuid);
                            }}
                          >
                            <ChevronRight className={cn("h-4 w-4 transition-transform rtl:rotate-180", open && "rotate-90 rtl:rotate-90")} />
                          </button>
                        </td>
                        <td className="p-3">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className={cn("font-medium", !outOfStock && "text-foreground")}>{m.material_name}</span>
                            <span className={cn("rounded-full px-2 py-0.5 text-[11px] font-medium", style.badge)}>
                              {typeLabel(m.material_type)}
                            </span>
                            {outOfStock && <Badge variant="secondary" className="text-[11px]">{t("inventory.stockOut")}</Badge>}
                          </div>
                          {/* dir: a dashed code would be reordered by the RTL layout */}
                          {m.sku && <div className="text-xs text-muted-foreground mt-0.5"><span dir="ltr">{m.sku}</span></div>}
                        </td>
                        <td className={cn("p-3 text-end tabular-nums font-semibold whitespace-nowrap", m.on_hand < -EPS && "text-red-700")}>
                          {qty(m.on_hand, m.unit)}
                        </td>
                        <td className="p-3 text-end tabular-nums">{m.lots_in_stock}</td>
                        <td className="p-3 text-end tabular-nums whitespace-nowrap">
                          {m.value == null ? (
                            <span className="text-muted-foreground">{t("inventory.costUnknown")}</span>
                          ) : (
                            <span title={m.value_partial ? t("inventory.valuePartial") : undefined}>
                              {money(m.value)}
                              {m.value_partial && <span className="text-amber-600 ms-0.5">*</span>}
                            </span>
                          )}
                        </td>
                      </tr>

                      {open && (
                        <tr className={cn("border-s-4", style.edge)}>
                          <td />
                          <td colSpan={4} className="pb-4 pe-3">
                            {lots.length === 0 ? (
                              <p className="text-sm text-muted-foreground py-2">{t("inventory.noLotsWithStock")}</p>
                            ) : (
                              <table className="w-full text-sm rounded-md border bg-background">
                                <thead className="text-xs text-muted-foreground">
                                  <tr className="border-b">
                                    <th className="p-2 text-start font-medium">{t("inventory.lotId")}</th>
                                    <th className="p-2 text-start font-medium">{t("inventory.colRemaining")}</th>
                                    <th className="p-2 text-end font-medium hidden lg:table-cell">{t("inventory.costPerUnit")}</th>
                                    <th className="p-2 text-end font-medium">{t("inventory.colValue")}</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {lots.map((l) => (
                                    <LotRow
                                      key={l.uuid}
                                      lot={l}
                                      unit={m.unit}
                                      qty={qty}
                                      money={money}
                                    />
                                  ))}
                                </tbody>
                              </table>
                            )}
                            {hiddenLots > 0 && (
                              <button
                                type="button"
                                className="mt-2 text-xs text-muted-foreground hover:text-foreground underline-offset-2 hover:underline"
                                onClick={() => setShowEmptyLots(true)}
                              >
                                {t("inventory.emptyLotsHidden", { count: hiddenLots })}
                              </button>
                            )}
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {/* Pagination */}
        {totalPages > 1 && (
          <div className="flex flex-col sm:flex-row items-center justify-between gap-4">
            <p className="text-sm text-muted-foreground">
              {t("inventory.showingMaterials", {
                from: (page - 1) * perPage + 1,
                to: Math.min(page * perPage, totalCount),
                total: totalCount,
              })}
            </p>
            <div className="flex items-center gap-2">
              <Button variant="outline" size="sm" onClick={() => setPage(page - 1)} disabled={page <= 1}>
                {t("common.previous")}
              </Button>
              <span className="text-sm">
                {t("common.page")} <span className="font-medium">{page}</span> {t("common.of")}{" "}
                <span className="font-medium">{totalPages}</span>
              </span>
              <Button variant="outline" size="sm" onClick={() => setPage(page + 1)} disabled={page >= totalPages}>
                {t("common.next")}
              </Button>
            </div>
          </div>
        )}
      </div>
    </AppLayout>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-lg border p-3">
      <p className="text-xs text-muted-foreground">{label}</p>
      <p className="text-xl font-semibold tabular-nums mt-0.5">{value}</p>
    </div>
  );
}

function LotRow({
  lot,
  unit,
  qty,
  money,
}: {
  lot: SummaryLot;
  unit: string | null;
  qty: (n: number, unit: string | null) => string;
  money: (n: number | null) => string;
}) {
  const { t, te } = useLanguage();
  const empty = Math.abs(lot.current_quantity) < EPS;
  const negative = lot.current_quantity < -EPS;
  const pct = lot.original_quantity > EPS
    ? Math.max(0, Math.min(100, (lot.current_quantity / lot.original_quantity) * 100))
    : 0;
  return (
    <tr className={cn("border-b last:border-b-0 hover:bg-muted/40", empty && "text-muted-foreground")}>
      <td className="p-2">
        <Link href={`/inventory/${lot.uuid}`} dir="ltr" className="inline-block whitespace-nowrap font-mono text-xs hover:underline" data-testid={`inventory-lot-${lot.uuid}`}>
          {lot.lot_id || "—"}
        </Link>
        <div className="flex flex-wrap gap-1 mt-1">
          {lot.is_next_out && (
            <span className="rounded-full bg-[#5469D4]/10 text-[#5469D4] px-2 py-0.5 text-[10px] font-medium">
              {t("inventory.nextOut")}
            </span>
          )}
          {lot.cost_is_estimated && (
            <span className="rounded-full bg-amber-100 text-amber-800 px-2 py-0.5 text-[10px] font-medium" title={t("batchOutput.costEstimatedHint")}>
              {t("batchOutput.costEstimated")}
            </span>
          )}
          {negative && (
            <span className="rounded-full bg-red-100 text-red-800 px-2 py-0.5 text-[10px] font-medium">{t("inventory.negative")}</span>
          )}
          {!lot.is_active && (
            <span className="rounded-full bg-slate-100 text-slate-700 px-2 py-0.5 text-[10px] font-medium">{te("inactive")}</span>
          )}
        </div>
      </td>
      <td className="p-2 min-w-[160px]">
        <div className={cn("tabular-nums", negative && "text-red-700")}>
          {t("inventory.remainingOf", { remaining: qty(lot.current_quantity, unit), original: qtyFmt.format(lot.original_quantity) })}
        </div>
        <div className="h-1.5 w-full max-w-[140px] rounded-full bg-muted mt-1 overflow-hidden">
          <div className="h-full rounded-full bg-[#5469D4]" style={{ width: `${pct}%` }} />
        </div>
      </td>
      <td className="p-2 text-end tabular-nums whitespace-nowrap hidden lg:table-cell">
        {empty ? "—" : money(lot.cost_per_unit)}
      </td>
      <td className="p-2 text-end tabular-nums whitespace-nowrap">{empty ? "—" : money(lot.value)}</td>
    </tr>
  );
}
