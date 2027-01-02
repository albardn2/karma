import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useLocation } from "wouter";
import { AlertTriangle, ClipboardCheck, Plus } from "lucide-react";
import { AppLayout } from "@/components/layout/AppLayout";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useLanguage } from "@/contexts/LanguageContext";
import { useCan } from "@/hooks/use-can";
import { toast } from "@/hooks/use-toast";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { refreshStock } from "@/lib/stock";

export interface StockCountHead {
  uuid: string;
  created_at: string;
  created_by_name: string | null;
  warehouse_name: string | null;
  status: "open" | "posted" | "reversed" | "cancelled";
  notes: string | null;
  posted_at: string | null;
  posted_by_name: string | null;
  reversed_at: string | null;
  total_lines: number;
  counted_lines: number;
}

const STATUS_STYLE: Record<StockCountHead["status"], string> = {
  open: "bg-blue-100 text-blue-800 hover:bg-blue-100",
  posted: "bg-green-100 text-green-800 hover:bg-green-100",
  reversed: "bg-amber-100 text-amber-800 hover:bg-amber-100",
  cancelled: "bg-gray-100 text-gray-700 hover:bg-gray-100",
};

export function StockCountStatusBadge({ status }: { status: StockCountHead["status"] }) {
  const { t } = useLanguage();
  return <Badge className={STATUS_STYLE[status]}>{t(`stockCount.status.${status}`)}</Badge>;
}

export default function StockCounts() {
  const { t } = useLanguage();
  const can = useCan();
  const [page, setPage] = useState(1);
  const [starting, setStarting] = useState(false);
  const { data, isLoading, error } = useQuery<{ stock_counts: StockCountHead[]; pages: number }>({
    queryKey: ["/stock-count/", "list", page],
    queryFn: () => apiRequest(`/stock-count/?page=${page}&per_page=20`),
  });
  const counts = data?.stock_counts ?? [];
  const [, go] = useLocation();

  return (
    <AppLayout>
      <div className="space-y-5 p-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-3xl font-bold tracking-tight">{t("nav.stockCounts")}</h1>
            <p className="text-muted-foreground mt-1">{t("stockCount.subtitle")}</p>
          </div>
          {can("stock_count", "create") && (
            <Button onClick={() => setStarting(true)} data-testid="start-count">
              <Plus className="h-4 w-4 me-2" />
              {t("stockCount.start")}
            </Button>
          )}
        </div>

        {error ? (
          <p className="text-sm text-destructive">{apiErrorMessage(error)}</p>
        ) : isLoading ? (
          <div className="h-40 animate-pulse rounded-lg bg-muted" />
        ) : counts.length === 0 ? (
          <div className="rounded-lg border py-12 text-center">
            <ClipboardCheck className="mx-auto mb-3 h-10 w-10 text-muted-foreground" />
            <p className="text-muted-foreground">{t("stockCount.empty")}</p>
          </div>
        ) : (
          <div className="overflow-x-auto rounded-lg border">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="text-start">{t("stockCount.started")}</TableHead>
                  <TableHead className="text-start">{t("inventory.warehouse")}</TableHead>
                  <TableHead className="text-start">{t("common.status")}</TableHead>
                  <TableHead className="text-start">{t("stockCount.counted")}</TableHead>
                  <TableHead className="text-start">{t("stockCount.by")}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {counts.map((c) => (
                  <TableRow key={c.uuid} className="cursor-pointer" onClick={() => go(`/stock-counts/${c.uuid}`)} data-testid={`count-${c.uuid}`}>
                    <TableCell>
                      <Link href={`/stock-counts/${c.uuid}`} className="hover:underline">{new Date(c.created_at).toLocaleString()}</Link>
                    </TableCell>
                    <TableCell>{c.warehouse_name}</TableCell>
                    <TableCell><StockCountStatusBadge status={c.status} /></TableCell>
                    <TableCell>{t("stockCount.progress", { counted: c.counted_lines, total: c.total_lines })}</TableCell>
                    <TableCell>{c.created_by_name ?? "—"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
        {(data?.pages ?? 1) > 1 && (
          <div className="flex justify-end gap-2">
            <Button variant="outline" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>{t("common.previous")}</Button>
            <Button variant="outline" size="sm" disabled={page >= data!.pages} onClick={() => setPage(page + 1)}>{t("common.next")}</Button>
          </div>
        )}
      </div>
      {starting && <StartDialog onClose={() => setStarting(false)} />}
    </AppLayout>
  );
}

type Scope = "all" | "type" | "pick";
const TYPES = ["raw_material", "prepared", "product"];

function StartDialog({ onClose }: { onClose: () => void }) {
  const { t } = useLanguage();
  const [, go] = useLocation();
  const [warehouse, setWarehouse] = useState("");
  const [scope, setScope] = useState<Scope>("all");
  const [types, setTypes] = useState<string[]>([]);
  const [picked, setPicked] = useState<string[]>([]);
  const [search, setSearch] = useState("");

  const { data: warehouses } = useQuery<any>({
    queryKey: ["/warehouse/", "for-count"],
    queryFn: () => apiRequest("/warehouse/?per_page=100"),
  });
  const { data: materials } = useQuery<any>({
    // searched on the server: a company can have more materials than one page holds
    queryKey: ["/material/", "for-count", search.trim()],
    queryFn: () => apiRequest(`/material/?per_page=100${search.trim() ? `&name=${encodeURIComponent(search.trim())}` : ""}`),
    enabled: scope === "pick",
    placeholderData: (previous: any) => previous,
  });
  const { data: open } = useQuery<any>({
    queryKey: ["/stock-count/", "open-orders"],
    queryFn: () => apiRequest("/stock-count/open-orders"),
  });

  const shown = (materials?.materials ?? []).filter((m: any) => TYPES.includes(m.type));

  const start = useMutation({
    mutationFn: () =>
      apiRequest("/stock-count/", {
        method: "POST",
        body: {
          warehouse_uuid: warehouse,
          ...(scope === "type" ? { material_types: types } : {}),
          ...(scope === "pick" ? { material_uuids: picked } : {}),
        },
      }),
    onSuccess: (c: any) => {
      refreshStock();
      go(`/stock-counts/${c.uuid}`);
    },
    onError: (e) => toast({ title: t("common.error"), description: apiErrorMessage(e), variant: "destructive" }),
  });

  const toggle = (list: string[], set: (v: string[]) => void, v: string) =>
    set(list.includes(v) ? list.filter((x) => x !== v) : [...list, v]);
  const chosen = scope === "all" || (scope === "type" ? types.length > 0 : picked.length > 0);

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-lg max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t("stockCount.start")}</DialogTitle>
          <DialogDescription>{t("stockCount.startHint")}</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label>{t("inventory.warehouse")} *</Label>
            <Select value={warehouse} onValueChange={setWarehouse}>
              <SelectTrigger data-testid="count-warehouse"><SelectValue placeholder={t("stockCount.chooseWarehouse")} /></SelectTrigger>
              <SelectContent>
                {(warehouses?.warehouses ?? []).map((w: any) => (
                  <SelectItem key={w.uuid} value={w.uuid}>{w.name}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-2">
            <Label>{t("stockCount.what")}</Label>
            <div className="flex flex-wrap gap-2">
              {(["all", "type", "pick"] as Scope[]).map((s) => (
                <Button key={s} type="button" size="sm" variant={scope === s ? "default" : "outline"} onClick={() => setScope(s)} data-testid={`count-scope-${s}`}>
                  {t(`stockCount.scope.${s}`)}
                </Button>
              ))}
            </div>
            {scope === "type" && TYPES.map((type) => (
              <label key={type} className="flex items-center gap-2 text-sm">
                <Checkbox checked={types.includes(type)} onCheckedChange={() => toggle(types, setTypes, type)} data-testid={`count-type-${type}`} />
                {t(`inventory.typeTab.${type}`)}
              </label>
            ))}
            {scope === "pick" && (
              <>
                <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("inventory.searchMaterial")} />
                <div className="max-h-48 space-y-1 overflow-y-auto rounded border p-2">
                  {shown.map((m: any) => (
                    <label key={m.uuid} className="flex items-center gap-2 text-sm">
                      <Checkbox checked={picked.includes(m.uuid)} onCheckedChange={() => toggle(picked, setPicked, m.uuid)} data-testid={`count-pick-${m.uuid}`} />
                      {m.name}
                    </label>
                  ))}
                </div>
              </>
            )}
          </div>
          {open && (open.customer_orders.count > 0 || open.purchase_orders.count > 0) && (
            <div className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900" data-testid="open-orders">
              <p className="flex items-center gap-2 font-medium"><AlertTriangle className="h-4 w-4" />{t("stockCount.openOrdersTitle")}</p>
              <OpenList label={t("stockCount.openCustomer", { count: open.customer_orders.count })} rows={open.customer_orders} href="/customer-orders" />
              <OpenList label={t("stockCount.openPurchase", { count: open.purchase_orders.count })} rows={open.purchase_orders} href="/purchase-orders" />
            </div>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>{t("common.cancel")}</Button>
          <Button disabled={!warehouse || !chosen || start.isPending} onClick={() => start.mutate()} data-testid="confirm-start-count">
            {t("stockCount.start")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function OpenList({ label, rows, href }: { label: string; rows: { count: number; oldest: { uuid: string; created_at: string }[] }; href: string }) {
  if (!rows.count) return null;
  return (
    <div className="mt-2">
      {label}
      <div className="flex flex-wrap gap-x-3">
        {rows.oldest.map((o) => (
          <Link key={o.uuid} href={`${href}/${o.uuid}`} className="underline">{new Date(o.created_at).toLocaleDateString()}</Link>
        ))}
        {rows.count > rows.oldest.length && <span>…</span>}
      </div>
    </div>
  );
}
