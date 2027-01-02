import { queryClient } from "@/lib/queryClient";

/** Why stock was lost or found (backend StockReason). */
export const STOCK_REASONS = [
  "damaged",
  "expired",
  "sample_or_gift",
  "failed_batch",
  "theft_or_missing",
  "entry_mistake",
  "unknown",
] as const;

export const CURRENCIES = ["USD", "SYP"];

export const fmtQty = (n: number | null | undefined) =>
  n == null ? "—" : n.toLocaleString(undefined, { maximumFractionDigits: 3 });

export const fmtMoney = (n: number | null | undefined) =>
  n == null ? "—" : n.toLocaleString(undefined, { maximumFractionDigits: 2 });

/** "" and anything that is not a number are null, so a blank never becomes 0. */
export const parseQty = (raw: string): number | null => {
  if (raw.trim() === "") return null;
  const n = Number(raw);
  return Number.isFinite(n) ? n : null;
};

/** A batch, count or write-off moves quantities and costs on all of these. */
export function refreshStock() {
  for (const key of ["/process/", "/batch-output/", "/inventory/", "/inventory-event/", "/material/", "/stock-count/", "/stock-count-posting/"]) {
    queryClient.invalidateQueries({ queryKey: [key] });
  }
}
