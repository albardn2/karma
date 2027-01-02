import { useEffect, useRef, useState } from "react";
import { useIsMutating, useMutation, useQuery } from "@tanstack/react-query";
import { Link, useParams } from "wouter";
import { ArrowLeft, Check, Loader2, RotateCcw } from "lucide-react";
import { AppLayout } from "@/components/layout/AppLayout";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { CostCurrencyToggle, type CostCurrency } from "@/components/inventory/CostCurrencyToggle";
import { useLanguage } from "@/contexts/LanguageContext";
import { useCan } from "@/hooks/use-can";
import { toast } from "@/hooks/use-toast";
import { apiErrorMessage, apiRequest, queryClient } from "@/lib/queryClient";
import { CURRENCIES, fmtMoney, fmtQty, parseQty, refreshStock, STOCK_REASONS } from "@/lib/stock";
import { StockCountStatusBadge, type StockCountHead } from "@/pages/StockCounts";
import { cn } from "@/lib/utils";

interface CountLine {
  uuid: string;
  material_uuid: string;
  material_name: string | null;
  sku: string | null;
  unit: string | null;
  counted_quantity: number | null;
  counted_at: string | null;
  is_skipped: boolean;
  also_in_warehouses: string[];
}

interface ReviewLine extends CountLine {
  vehicle_quantity: number | null;
  expected_quantity: number | null;
  difference: number | null;
  value: number | null;
  reason: string | null;
  entered_cost_per_unit: number | null;
  entered_currency: string | null;
  problems: string[];
  estimated_process_uuids: string[];
}

interface Review extends StockCountHead {
  lines: ReviewLine[];
  cost_currency: string;
  total_value: number;
  uncosted_lines: number;
  can_post: boolean;
}

export default function StockCountDetail() {
  const { uuid } = useParams<{ uuid: string }>();
  const { t } = useLanguage();
  const can = useCan();
  const { data: count, error } = useQuery<StockCountHead & { lines: CountLine[] }>({
    queryKey: ["/stock-count/", uuid],
    queryFn: () => apiRequest(`/stock-count/${uuid}`),
  });

  const cancel = useMutation({
    mutationFn: () => apiRequest(`/stock-count/${uuid}/cancel`, { method: "PUT" }),
    onSuccess: refreshStock,
    onError: (e) => toast({ title: t("common.error"), description: apiErrorMessage(e), variant: "destructive" }),
  });

  if (error) return <AppLayout><p className="p-6 text-sm text-destructive">{apiErrorMessage(error)}</p></AppLayout>;
  if (!count) return <AppLayout><div className="m-6 h-64 animate-pulse rounded-lg bg-muted" /></AppLayout>;

  const open = count.status === "open";
  const canReview = can("stock_count_posting", "read");

  return (
    <AppLayout>
      <div className="space-y-5 p-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <Link href="/stock-counts">
              <Button variant="outline" size="icon" aria-label={t("nav.stockCounts")}><ArrowLeft className="h-4 w-4 rtl:rotate-180" /></Button>
            </Link>
            <div>
              <h1 className="flex items-center gap-3 text-2xl font-bold">
                {count.warehouse_name}
                <StockCountStatusBadge status={count.status} />
              </h1>
              <p className="text-sm text-muted-foreground">
                {/* bdi: Arabic text around them would reorder the digits */}
                <bdi>{new Date(count.created_at).toLocaleString()}</bdi>
                {count.created_by_name && <> · <bdi>{count.created_by_name}</bdi></>}
                {" · "}
                <bdi>{t("stockCount.progress", { counted: count.counted_lines, total: count.total_lines })}</bdi>
              </p>
              {count.posted_at && (
                <p className="text-sm text-muted-foreground">
                  {t("stockCount.postedOn")} <bdi>{new Date(count.posted_at).toLocaleString()}</bdi>
                  {count.posted_by_name && <> · <bdi>{count.posted_by_name}</bdi></>}
                </p>
              )}
            </div>
          </div>
          {open && can("stock_count", "update") && (
            <Confirm
              title={t("stockCount.cancelTitle")}
              body={t("stockCount.cancelBody")}
              action={t("stockCount.cancel")}
              onConfirm={() => cancel.mutate()}
              testId="cancel-count"
              variant="outline"
            />
          )}
        </div>

        {open && canReview ? (
          <Tabs defaultValue="count">
            <TabsList>
              <TabsTrigger value="count" data-testid="tab-count">{t("stockCount.tabCount")}</TabsTrigger>
              <TabsTrigger value="review" data-testid="tab-review">{t("stockCount.tabReview")}</TabsTrigger>
            </TabsList>
            <TabsContent value="count"><CountSheet uuid={uuid!} lines={count.lines} open /></TabsContent>
            <TabsContent value="review"><ReviewSheet uuid={uuid!} /></TabsContent>
          </Tabs>
        ) : canReview && count.status !== "cancelled" ? (
          <ReviewSheet uuid={uuid!} />
        ) : (
          <CountSheet uuid={uuid!} lines={count.lines} open={open && can("stock_count", "update")} />
        )}
      </div>
    </AppLayout>
  );
}

function Confirm({ title, body, action, onConfirm, testId, variant = "default", disabled }: {
  title: string; body: string; action: string; onConfirm: () => void; testId: string;
  variant?: "default" | "outline" | "destructive"; disabled?: boolean;
}) {
  const { t } = useLanguage();
  return (
    <AlertDialog>
      <AlertDialogTrigger asChild>
        <Button variant={variant} disabled={disabled} data-testid={testId}>{action}</Button>
      </AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>{title}</AlertDialogTitle>
          <AlertDialogDescription>{body}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>{t("stockCount.goBack")}</AlertDialogCancel>
          <AlertDialogAction onClick={onConfirm} data-testid={`${testId}-confirm`}>{action}</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  );
}

function CountSheet({ uuid, lines, open }: { uuid: string; lines: CountLine[]; open: boolean }) {
  const { t } = useLanguage();
  return (
    <div className="space-y-3">
      {open && <p className="text-sm text-muted-foreground">{t("stockCount.countHint")}</p>}
      <div className="divide-y rounded-lg border">
        {lines.map((l) => <CountRow key={l.uuid} countUuid={uuid} line={l} open={open} />)}
      </div>
    </div>
  );
}

/** Marks the saves of one count, so posting can wait for them. */
const saveKey = (countUuid: string) => ["stock-count-save", countUuid];

/** Saves as soon as the field is left: the books are read at that moment, so the
 *  closer it is to the counting, the fewer sales fall in between. */
function CountRow({ countUuid, line, open }: { countUuid: string; line: CountLine; open: boolean }) {
  const { t, te } = useLanguage();
  const saved = line.counted_quantity == null ? "" : String(line.counted_quantity);
  const [draft, setDraft] = useState<string | null>(null);
  const value = draft ?? saved;
  // the draft being saved, so leaving the page does not send it a second time
  const sending = useRef<string | null>(null);

  const save = useMutation({
    mutationKey: saveKey(countUuid),
    mutationFn: (quantity: number | null) =>
      apiRequest(`/stock-count/${countUuid}/lines`, {
        method: "PUT",
        body: { lines: [{ line_uuid: line.uuid, counted_quantity: quantity }] },
      }),
    onSuccess: (count, quantity) => {
      // from the answer, so the field does not flash its old value until a refetch
      queryClient.setQueryData(["/stock-count/", countUuid], count);
      refreshStock();
      setDraft((d) => (d == null || quantity === null || parseQty(d) === quantity ? null : d));
    },
    onError: (e) => toast({ title: t("stockCount.notSaved"), description: apiErrorMessage(e), variant: "destructive" }),
    onSettled: () => {
      sending.current = null;
    },
  });

  const commit = () => {
    if (draft == null || draft === saved) return setDraft(null);
    const n = parseQty(draft);
    if (draft.trim() !== "" && (n == null || n < 0)) {
      toast({ title: t("stockCount.badQuantity"), variant: "destructive" });
      return;
    }
    sending.current = draft;
    save.mutate(n);
  };

  // Opening the review tab removes the field before it loses focus, so blur never
  // fires: a typed count was dropped, and a corrected one left the old number to post.
  const leave = useRef(() => {});
  leave.current = () => {
    if (draft !== sending.current) commit();
  };
  useEffect(() => () => leave.current(), []);

  return (
    <div className="flex flex-wrap items-center gap-3 p-3" data-testid={`count-row-${line.material_uuid}`}>
      <div className="min-w-40 flex-1">
        <p className="font-medium">{line.material_name}</p>
        {line.sku && <p className="text-xs text-muted-foreground"><span dir="ltr">{line.sku}</span></p>}
        {line.also_in_warehouses.length > 0 && (
          <p className="text-xs text-amber-700">{t("stockCount.alsoIn", { names: line.also_in_warehouses.join(", ") })}</p>
        )}
      </div>
      {open ? (
        <div className="flex items-center gap-2">
          <Input
            type="number"
            inputMode="decimal"
            min={0}
            step="any"
            className="w-32 text-end"
            placeholder={t("stockCount.notCounted")}
            aria-label={line.material_name ?? undefined}
            value={value}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commit}
            onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
            data-testid={`input-count-${line.material_uuid}`}
          />
          <span className="w-10 text-sm text-muted-foreground">{te(line.unit)}</span>
          <span className="w-5">
            {save.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : line.counted_at && draft == null ? <Check className="h-4 w-4 text-green-600" /> : null}
          </span>
          {line.counted_at && (
            <Button variant="ghost" size="icon" title={t("stockCount.recount")} aria-label={t("stockCount.recount")} onClick={() => save.mutate(null)} disabled={save.isPending}>
              <RotateCcw className="h-4 w-4" />
            </Button>
          )}
        </div>
      ) : (
        <span className="tabular-nums">
          {line.counted_quantity == null ? t("stockCount.notCounted") : `${fmtQty(line.counted_quantity)} ${te(line.unit)}`}
        </span>
      )}
    </div>
  );
}

function ReviewSheet({ uuid }: { uuid: string }) {
  const { t, te } = useLanguage();
  const can = useCan();
  const [currency, setCurrency] = useState<CostCurrency>("SYP");
  // the last count may still be saving when this tab opens
  const savingCount = useIsMutating({ mutationKey: saveKey(uuid) }) > 0;
  const { data, error } = useQuery<Review>({
    queryKey: ["/stock-count-posting/", uuid, currency],
    queryFn: () => apiRequest(`/stock-count-posting/${uuid}?cost_currency=${currency}`),
  });
  const onError = (e: unknown) => toast({ title: t("common.error"), description: apiErrorMessage(e), variant: "destructive" });
  const annotate = useMutation({
    mutationFn: (line: Record<string, unknown>) =>
      apiRequest(`/stock-count-posting/${uuid}/lines`, { method: "PUT", body: { lines: [line] } }),
    onSuccess: refreshStock,
    onError,
  });
  const act = useMutation({
    mutationFn: (what: "post" | "reverse") => apiRequest(`/stock-count-posting/${uuid}/${what}`, { method: "POST" }),
    onSuccess: (_r, what) => {
      refreshStock();
      toast({ title: t(what === "post" ? "stockCount.posted" : "stockCount.reversed") });
    },
    onError,
  });

  if (error) return <p className="text-sm text-destructive">{apiErrorMessage(error)}</p>;
  if (!data) return <div className="h-40 animate-pulse rounded-lg bg-muted" />;

  const open = data.status === "open";
  const edit = open && can("stock_count_posting", "update");
  const lines = data.lines.filter((l) => l.counted_quantity != null);
  const blank = data.lines.length - lines.length;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="text-sm">
          <span className="text-muted-foreground">{t("stockCount.totalValue")}: </span>
          <b className={cn("tabular-nums", data.total_value < 0 && "text-red-700")} data-testid="count-total-value">
            <span dir="ltr">{fmtMoney(data.total_value)}</span> {te(data.cost_currency)}
          </b>
          {data.uncosted_lines > 0 && <span className="ms-2 text-amber-700">{t("stockCount.uncosted", { count: data.uncosted_lines })}</span>}
        </div>
        <CostCurrencyToggle value={currency} onChange={setCurrency} />
      </div>
      {lines.length === 0 ? (
        <p className="rounded-lg border py-8 text-center text-sm text-muted-foreground">{t("stockCount.nothingCounted")}</p>
      ) : (
        <div className="overflow-x-auto rounded-lg border">
          <table className="w-full text-sm">
            <thead className="bg-muted/50 text-xs text-muted-foreground">
              <tr>
                <th className="p-3 text-start">{t("inventory.colMaterial")}</th>
                <th className="p-3 text-end">{t("stockCount.expected")}</th>
                <th className="p-3 text-end">{t("stockCount.countedQty")}</th>
                <th className="p-3 text-end">{t("stockCount.difference")}</th>
                <th className="p-3 text-end">{t("inventory.colValue")}</th>
                <th className="p-3 text-start">{t("stockCount.reason")}</th>
                {open && <th className="p-3 text-start">{t("stockCount.skip")}</th>}
              </tr>
            </thead>
            <tbody>
              {lines.map((l) => (
                <tr key={l.uuid} className={cn("border-t align-top", l.is_skipped && "opacity-50")} data-testid={`review-row-${l.material_uuid}`}>
                  <td className="p-3">
                    <p className="font-medium">{l.material_name}</p>
                    {l.problems.map((p) => (
                      <p key={p} className="text-xs text-amber-700" data-testid={`problem-${p}`}>
                        {t(`stockCount.problem.${p}`)}
                        {p === "estimated_batch" && l.estimated_process_uuids.map((u, i) => (
                          <Link key={u} href={`/processes/${u}`} className="ms-1 underline">{t("stockCount.openBatch", { n: i + 1 })}</Link>
                        ))}
                      </p>
                    ))}
                    {l.problems.includes("needs_cost") && edit && (
                      <CostEntry onSave={(cost_per_unit, cur) => annotate.mutate({ line_uuid: l.uuid, cost_per_unit, currency: cur })} />
                    )}
                    {l.entered_cost_per_unit != null && (
                      <p className="text-xs text-muted-foreground">{t("stockCount.enteredCost", { cost: fmtMoney(l.entered_cost_per_unit), currency: te(l.entered_currency) })}</p>
                    )}
                  </td>
                  <td className="p-3 text-end tabular-nums">
                    {fmtQty(l.expected_quantity)} {te(l.unit)}
                    {!!l.vehicle_quantity && <p className="text-xs text-muted-foreground">{t("stockCount.onVans", { qty: fmtQty(l.vehicle_quantity) })}</p>}
                  </td>
                  <td className="p-3 text-end tabular-nums">{fmtQty(l.counted_quantity)}</td>
                  <td className={cn("p-3 text-end font-medium tabular-nums", (l.difference ?? 0) < 0 && "text-red-700", (l.difference ?? 0) > 0 && "text-green-700")}>
                    <span dir="ltr">{(l.difference ?? 0) > 0 && "+"}{fmtQty(l.difference)}</span>
                  </td>
                  <td className="p-3 text-end tabular-nums"><span dir="ltr">{fmtMoney(l.value)}</span></td>
                  <td className="p-3">
                    {edit && !l.is_skipped ? (
                      <Select value={l.reason ?? ""} onValueChange={(reason) => annotate.mutate({ line_uuid: l.uuid, reason })}>
                        <SelectTrigger className="w-44" data-testid={`reason-${l.material_uuid}`}><SelectValue placeholder={t("stockCount.chooseReason")} /></SelectTrigger>
                        <SelectContent>
                          {STOCK_REASONS.map((r) => <SelectItem key={r} value={r}>{t(`stockReason.${r}`)}</SelectItem>)}
                        </SelectContent>
                      </Select>
                    ) : l.reason ? t(`stockReason.${l.reason}`) : "—"}
                  </td>
                  {open && (
                    <td className="p-3">
                      <Checkbox
                        checked={l.is_skipped}
                        disabled={!edit}
                        onCheckedChange={(v) => annotate.mutate({ line_uuid: l.uuid, is_skipped: v === true })}
                        aria-label={t("stockCount.skip")}
                        data-testid={`skip-${l.material_uuid}`}
                      />
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {open && blank > 0 && <p className="text-sm text-muted-foreground">{t("stockCount.blankNote", { count: blank })}</p>}
      <div className="flex justify-end">
        {open && can("stock_count_posting", "create") && (
          <Confirm
            title={t("stockCount.postTitle")}
            body={t("stockCount.postBody")}
            action={t("stockCount.post")}
            onConfirm={() => act.mutate("post")}
            disabled={!data.can_post || savingCount || act.isPending}
            testId="post-count"
          />
        )}
        {data.status === "posted" && can("stock_count_posting", "create") && (
          <Confirm
            title={t("stockCount.reverseTitle")}
            body={t("stockCount.reverseBody")}
            action={t("stockCount.reverse")}
            onConfirm={() => act.mutate("reverse")}
            disabled={act.isPending}
            testId="reverse-count"
            variant="outline"
          />
        )}
      </div>
    </div>
  );
}

function CostEntry({ onSave }: { onSave: (cost: number, currency: string) => void }) {
  const { t, te } = useLanguage();
  const [cost, setCost] = useState("");
  const [currency, setCurrency] = useState("");
  const n = parseQty(cost);
  return (
    <div className="mt-2 flex items-center gap-2">
      <Input type="number" min={0} step="any" className="h-8 w-28" placeholder={t("inventory.costPerUnit")} value={cost} onChange={(e) => setCost(e.target.value)} data-testid="found-cost" />
      <Select value={currency} onValueChange={setCurrency}>
        <SelectTrigger className="h-8 w-24" data-testid="found-currency"><SelectValue placeholder={t("common.currency")} /></SelectTrigger>
        <SelectContent>{CURRENCIES.map((c) => <SelectItem key={c} value={c}>{te(c)}</SelectItem>)}</SelectContent>
      </Select>
      <Button size="sm" variant="outline" className="h-8" disabled={n == null || n < 0 || !currency} onClick={() => onSave(n!, currency)} data-testid="save-found-cost">
        {t("common.save")}
      </Button>
    </div>
  );
}
