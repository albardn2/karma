import { num } from '@/utils/fifo';

/** Why stock was lost or found (backend StockReason). */
export const STOCK_REASONS = [
  'damaged',
  'expired',
  'sample_or_gift',
  'failed_batch',
  'theft_or_missing',
  'entry_mistake',
  'unknown',
] as const;

const QTY = new Intl.NumberFormat('en-US', { maximumFractionDigits: 3 });

export const fmtQty = (n?: number | null): string => (n == null ? '—' : QTY.format(n));

/** "" and anything that is not a number are null, so a blank never becomes 0. */
export const parseQty = (raw: string): number | null => {
  if (!raw.trim()) return null;
  const n = num(raw);
  return Number.isFinite(n) ? n : null;
};

/** Whole days since a batch was recorded, for the age on its Estimated badge. */
export const daysSince = (from: Date, now: Date = new Date()): number =>
  Math.max(0, Math.floor((now.getTime() - from.getTime()) / 86_400_000));

/**
 * What leaving a count field should do: nothing if it was not changed, refuse a value
 * that is not a quantity, otherwise save. Clearing the field saves null, "not counted",
 * which is not the same as 0.
 */
export type CountEdit = { kind: 'none' } | { kind: 'bad' } | { kind: 'save'; quantity: number | null };

export const countEdit = (draft: string | null, saved: number | null): CountEdit => {
  if (draft === null) return { kind: 'none' };
  const n = parseQty(draft);
  if (n === null && draft.trim()) return { kind: 'bad' };
  if (n !== null && n < 0) return { kind: 'bad' };
  return n === saved ? { kind: 'none' } : { kind: 'save', quantity: n };
};

export type OutputMode = 'total' | 'left';

export interface OutputEntry {
  material_uuid: string;
  quantity?: number;
  left_now?: number;
}

/** The finalize request body, or null while a line is empty or not allowed. */
export const outputEntries = (
  materialUuids: string[],
  values: Record<string, string>,
  mode: OutputMode,
): OutputEntry[] | null => {
  const out: OutputEntry[] = [];
  for (const material_uuid of materialUuids) {
    const n = parseQty(values[material_uuid] ?? '');
    // a batch cannot have produced nothing, but there can be nothing left of it
    if (n === null || (mode === 'total' ? n <= 0 : n < 0)) return null;
    out.push(mode === 'total' ? { material_uuid, quantity: n } : { material_uuid, left_now: n });
  }
  return out.length ? out : null;
};

export interface InputEntry {
  material_uuid: string;
  quantity: number;
}

/**
 * The ingredients a batch really used that differ from what was recorded, or null
 * while a field is blank or not a quantity. An untouched field means "as recorded";
 * 0 is a real answer: the ingredient was not used at all.
 */
export const inputEntries = (
  lines: { material_uuid: string; recorded_quantity: number }[],
  values: Record<string, string>,
): InputEntry[] | null => {
  const out: InputEntry[] = [];
  for (const l of lines) {
    const raw = values[l.material_uuid];
    if (raw === undefined) continue;
    const n = parseQty(raw);
    if (n === null || n < 0) return null;
    if (Math.abs(n - l.recorded_quantity) > 1e-9) out.push({ material_uuid: l.material_uuid, quantity: n });
  }
  return out;
};
