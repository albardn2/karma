import { useEffect, useState } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link } from "wouter";
import { ArrowDown, ArrowLeft, ArrowUp, ArrowUpDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { useLanguage } from "@/contexts/LanguageContext";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { ColumnChooser } from "./ColumnChooser";
import { FilterBar } from "./FilterBar";
import type { FilterCondition, QueryResult, SortItem, TableMeta } from "./types";

function formatCell(value: unknown): { text: string; empty: boolean } {
  if (value === null || value === undefined) return { text: "—", empty: true };
  if (typeof value === "boolean") return { text: String(value), empty: false };
  if (typeof value === "object") return { text: JSON.stringify(value), empty: false };
  return { text: String(value), empty: false };
}

/**
 * Header-click sorting, always run by the server:
 *  - click: sort by this column only (asc → desc → off)
 *  - Shift+click: add this column as a further sort key, or flip / drop it
 */
export function nextSort(sort: SortItem[], column: string, additive: boolean): SortItem[] {
  const current = sort.find((s) => s.column === column);
  if (!additive) {
    if (sort.length === 1 && current) {
      return current.dir === "asc" ? [{ column, dir: "desc" }] : [];
    }
    return [{ column, dir: "asc" }];
  }
  if (!current) return [...sort, { column, dir: "asc" }];
  if (current.dir === "asc") return sort.map((s) => (s.column === column ? { column, dir: "desc" } : s));
  return sort.filter((s) => s.column !== column);
}

export function RecordsView({ table }: { table: string }) {
  const { t } = useLanguage();

  const metaQuery = useQuery<TableMeta>({
    queryKey: ["/data-browser/tables", table],
    queryFn: () => apiRequest(`/data-browser/tables/${encodeURIComponent(table)}`),
    retry: false,
  });
  const meta = metaQuery.data;

  const [visible, setVisible] = useState<string[]>([]);
  const [filters, setFilters] = useState<FilterCondition[]>([]);
  const [sort, setSort] = useState<SortItem[]>([]);
  const [page, setPage] = useState(1);
  const [perPage, setPerPage] = useState<number | null>(null);

  // The parent renders this with key={table}, so another table always starts
  // from a fresh selection instead of briefly querying it with this one's columns.
  useEffect(() => {
    if (meta && visible.length === 0) setVisible(meta.columns.map((c) => c.name));
    if (meta && perPage === null) setPerPage(meta.default_per_page);
  }, [meta, visible.length, perPage]);

  const body = { columns: visible, filters, sort, page, per_page: perPage };
  const rowsQuery = useQuery<QueryResult>({
    queryKey: ["/data-browser/query", table, body],
    queryFn: () =>
      apiRequest(`/data-browser/tables/${encodeURIComponent(table)}/query`, {
        method: "POST",
        body,
      }),
    enabled: !!meta && visible.length > 0 && perPage !== null,
    placeholderData: keepPreviousData,
    staleTime: 0,
    retry: false,
  });
  const result = rowsQuery.data;

  // every change to the selection goes back to the first page
  const changeFilters = (f: FilterCondition[]) => {
    setFilters(f);
    setPage(1);
  };
  const changeSort = (s: SortItem[]) => {
    setSort(s);
    setPage(1);
  };

  if (metaQuery.error) {
    return (
      <Card>
        <CardContent className="py-8 text-center text-muted-foreground">
          {apiErrorMessage(metaQuery.error, t("dataBrowser.forbidden"))}
        </CardContent>
      </Card>
    );
  }
  if (!meta) {
    return <div className="h-64 animate-pulse rounded-lg bg-gray-100" />;
  }

  const colMeta = Object.fromEntries(meta.columns.map((c) => [c.name, c]));
  // render the server's column order; fall back to the selection while loading
  const shown = result?.columns ?? visible;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <Link href="/data-browser">
            <Button variant="ghost" size="sm" className="gap-1">
              <ArrowLeft className="h-4 w-4 rtl:rotate-180" />
              {t("dataBrowser.back")}
            </Button>
          </Link>
          <div>
            <h2 className="text-lg font-semibold">{meta.label}</h2>
            <p className="font-mono text-xs text-muted-foreground" dir="ltr">{meta.name}</p>
          </div>
        </div>
        <div className="text-sm font-medium">
          {t("dataBrowser.numberOfEntries", { count: result ? String(result.total) : "…" })}
        </div>
      </div>

      <Card>
        <CardContent className="space-y-3 pt-4">
          <FilterBar columns={meta.columns} filters={filters} onChange={changeFilters} />
          <div className="flex flex-wrap items-center gap-2">
            <ColumnChooser columns={meta.columns} visible={visible} onChange={setVisible} />
            <div className="flex items-center gap-2 text-sm">
              <span className="text-muted-foreground">{t("dataBrowser.rowsPerPage")}</span>
              <Select
                value={String(perPage ?? meta.default_per_page)}
                onValueChange={(v) => {
                  setPerPage(Number(v));
                  setPage(1);
                }}
              >
                <SelectTrigger className="h-8 w-24">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {meta.page_sizes.map((n) => (
                    <SelectItem key={n} value={String(n)}>
                      {n}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <span className="text-xs text-muted-foreground">
                {t("dataBrowser.maxRows", { max: String(meta.max_rows) })}
              </span>
            </div>
            {sort.length > 0 && (
              <Button variant="ghost" size="sm" onClick={() => changeSort([])}>
                {t("dataBrowser.clearSort")}
              </Button>
            )}
          </div>
          <p className="text-xs text-muted-foreground">{t("dataBrowser.sortHint")}</p>
        </CardContent>
      </Card>

      {rowsQuery.error && (
        <Card>
          <CardContent className="py-4 text-sm text-destructive">
            {apiErrorMessage(rowsQuery.error, t("common.error"))}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardContent className="p-0">
          <div className={rowsQuery.isFetching ? "opacity-60 transition-opacity" : undefined}>
            <Table>
              <TableHeader>
                <TableRow>
                  {shown.map((name) => {
                    const c = colMeta[name];
                    const position = sort.findIndex((s) => s.column === name);
                    const active = position >= 0 ? sort[position] : null;
                    return (
                      <TableHead key={name} className="whitespace-nowrap text-start">
                        {c?.sortable ? (
                          <button
                            type="button"
                            className="inline-flex items-center gap-1 font-mono text-xs hover:text-foreground"
                            onClick={(e) => changeSort(nextSort(sort, name, e.shiftKey))}
                            dir="ltr"
                          >
                            {name}
                            {active ? (
                              active.dir === "asc" ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />
                            ) : (
                              <ArrowUpDown className="h-3 w-3 opacity-40" />
                            )}
                            {active && sort.length > 1 && (
                              <span className="text-[10px] text-muted-foreground">{position + 1}</span>
                            )}
                          </button>
                        ) : (
                          <span className="font-mono text-xs" dir="ltr">{name}</span>
                        )}
                      </TableHead>
                    );
                  })}
                </TableRow>
              </TableHeader>
              <TableBody>
                {result && result.rows.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={shown.length || 1} className="py-8 text-center text-muted-foreground">
                      {t("dataBrowser.noRows")}
                    </TableCell>
                  </TableRow>
                )}
                {result?.rows.map((row, i) => (
                  <TableRow key={i}>
                    {shown.map((name) => {
                      const { text, empty } = formatCell(row[name]);
                      return (
                        <TableCell
                          key={name}
                          className={`max-w-xs truncate whitespace-nowrap py-1.5 font-mono text-xs ${empty ? "text-muted-foreground" : ""}`}
                          title={empty ? undefined : text}
                          dir="auto"
                        >
                          {text}
                        </TableCell>
                      );
                    })}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        </CardContent>
      </Card>

      {result && result.pages > 1 && (
        <div className="flex items-center justify-center gap-4">
          <Button variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            {t("common.previous")}
          </Button>
          <span className="text-sm text-gray-600">
            {t("dataBrowser.pageOf", { page: String(page), total: String(result.pages) })}
          </span>
          <Button variant="outline" disabled={page >= result.pages} onClick={() => setPage(page + 1)}>
            {t("common.next")}
          </Button>
        </div>
      )}
    </div>
  );
}
