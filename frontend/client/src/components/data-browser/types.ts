// Shapes of the read-only Data Browser API (backend/app/entrypoint/routes/data_browser).

export type ColumnCategory =
  | "text"
  | "number"
  | "date"
  | "datetime"
  | "bool"
  | "json"
  | "array"
  | "geometry";

export type FilterOp =
  | "eq"
  | "ne"
  | "contains"
  | "starts_with"
  | "gt"
  | "lt"
  | "between"
  | "in"
  | "is_empty"
  | "is_not_empty";

export interface TableSummary {
  name: string;
  label: string;
  row_count: number | null; // null = the count timed out
}

export interface ColumnMeta {
  name: string;
  category: ColumnCategory;
  filterable: boolean;
  sortable: boolean;
  operators: FilterOp[];
}

export interface TableMeta {
  name: string;
  label: string;
  primary_key: string[];
  columns: ColumnMeta[];
  page_sizes: number[];
  default_per_page: number;
  max_rows: number;
}

export interface FilterCondition {
  column: string;
  op: FilterOp;
  value?: string | boolean;
  values?: string[];
}

export interface SortItem {
  column: string;
  dir: "asc" | "desc";
}

export interface QueryResult {
  table: string;
  columns: string[];
  rows: Record<string, unknown>[];
  total: number;
  page: number;
  per_page: number;
  pages: number;
  max_rows: number;
}

export const NO_VALUE_OPS: FilterOp[] = ["is_empty", "is_not_empty"];
