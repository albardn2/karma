import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation } from "wouter";
import { Search } from "lucide-react";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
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
import type { TableSummary } from "./types";

export function TableList() {
  const { t } = useLanguage();
  const [, setLocation] = useLocation();
  const [search, setSearch] = useState("");

  const { data, isLoading, error } = useQuery<TableSummary[]>({
    queryKey: ["/data-browser/tables"],
    queryFn: () => apiRequest("/data-browser/tables"),
    // counts change as people work; don't serve a 5-minute-old number
    staleTime: 0,
    retry: false,
  });

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!data) return [];
    if (!q) return data;
    return data.filter(
      (tbl) => tbl.name.toLowerCase().includes(q) || tbl.label.toLowerCase().includes(q)
    );
  }, [data, search]);

  if (error) {
    return (
      <Card>
        <CardContent className="py-8 text-center text-muted-foreground">
          {apiErrorMessage(error, t("dataBrowser.forbidden"))}
        </CardContent>
      </Card>
    );
  }

  return (
    <div className="space-y-4">
      <div className="relative max-w-sm">
        <Search className="absolute start-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
        <Input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder={t("dataBrowser.searchTables")}
          className="ps-9"
        />
      </div>

      <Card>
        <CardContent className="p-0">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="text-start">{t("dataBrowser.table")}</TableHead>
                <TableHead className="text-start">{t("dataBrowser.technicalName")}</TableHead>
                <TableHead className="text-end">{t("dataBrowser.rows")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {isLoading &&
                [...Array(8)].map((_, i) => (
                  <TableRow key={i}>
                    <TableCell colSpan={3}>
                      <div className="h-4 w-1/2 animate-pulse rounded bg-gray-200" />
                    </TableCell>
                  </TableRow>
                ))}
              {!isLoading && visible.length === 0 && (
                <TableRow>
                  <TableCell colSpan={3} className="py-8 text-center text-muted-foreground">
                    {t("dataBrowser.noTables")}
                  </TableCell>
                </TableRow>
              )}
              {visible.map((tbl) => (
                <TableRow
                  key={tbl.name}
                  className="cursor-pointer"
                  onClick={() => setLocation(`/data-browser/${tbl.name}`)}
                >
                  <TableCell className="font-medium">{tbl.label}</TableCell>
                  <TableCell className="font-mono text-xs text-muted-foreground" dir="ltr">
                    {tbl.name}
                  </TableCell>
                  <TableCell className="text-end tabular-nums" dir="ltr">
                    {tbl.row_count === null ? "—" : tbl.row_count}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  );
}
