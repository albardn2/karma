import { useMemo, useState } from "react";
import { Filter, Plus, X } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useLanguage } from "@/contexts/LanguageContext";
import { NO_VALUE_OPS, type ColumnMeta, type FilterCondition, type FilterOp } from "./types";

interface FilterBarProps {
  columns: ColumnMeta[];
  filters: FilterCondition[];
  onChange: (filters: FilterCondition[]) => void;
}

function inputType(category: ColumnMeta["category"]) {
  if (category === "number") return "number";
  // timestamps are filtered by day: the server reads a date-only value on a
  // timestamp column as the whole day
  if (category === "date" || category === "datetime") return "date";
  return "text";
}

export function describeFilter(f: FilterCondition, t: (k: string) => string) {
  const op = t(`dataBrowser.op.${f.op}`);
  if (NO_VALUE_OPS.includes(f.op)) return `${f.column} ${op}`;
  if (f.op === "between") return `${f.column} ${op} ${f.values?.[0]} … ${f.values?.[1]}`;
  if (f.op === "in") return `${f.column} ${op} (${(f.values ?? []).join(", ")})`;
  return `${f.column} ${op} ${String(f.value)}`;
}

export function FilterBar({ columns, filters, onChange }: FilterBarProps) {
  const { t } = useLanguage();
  const filterable = useMemo(() => columns.filter((c) => c.filterable), [columns]);

  const [open, setOpen] = useState(false);
  const [column, setColumn] = useState<string>("");
  const [op, setOp] = useState<FilterOp | "">("");
  const [value, setValue] = useState("");
  const [value2, setValue2] = useState("");

  const col = filterable.find((c) => c.name === column);

  const reset = () => {
    setColumn("");
    setOp("");
    setValue("");
    setValue2("");
  };

  const canApply = (() => {
    if (!col || !op) return false;
    if (NO_VALUE_OPS.includes(op)) return true;
    if (op === "between") return value.trim() !== "" && value2.trim() !== "";
    return value.trim() !== "";
  })();

  const apply = () => {
    if (!col || !op || !canApply) return;
    let cond: FilterCondition = { column: col.name, op };
    if (op === "between") cond.values = [value.trim(), value2.trim()];
    else if (op === "in")
      cond.values = value.split(",").map((v) => v.trim()).filter(Boolean);
    else if (!NO_VALUE_OPS.includes(op))
      cond.value = col.category === "bool" ? value === "true" : value;
    onChange([...filters, cond]);
    reset();
    setOpen(false);
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Popover
          open={open}
          onOpenChange={(o) => {
            setOpen(o);
            if (!o) reset();
          }}
        >
          <PopoverTrigger asChild>
            <Button variant="outline" size="sm" className="gap-1">
              <Plus className="h-4 w-4" />
              {t("dataBrowser.addFilter")}
            </Button>
          </PopoverTrigger>
          <PopoverContent className="w-80 space-y-3" align="start">
            <div className="space-y-1">
              <Label>{t("dataBrowser.field")}</Label>
              <Select
                value={column}
                onValueChange={(v) => {
                  setColumn(v);
                  setOp("");
                  setValue("");
                  setValue2("");
                }}
              >
                <SelectTrigger>
                  <SelectValue placeholder={t("dataBrowser.field")} />
                </SelectTrigger>
                <SelectContent>
                  {filterable.map((c) => (
                    <SelectItem key={c.name} value={c.name}>
                      <span dir="ltr">{c.name}</span>
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>

            {col && (
              <div className="space-y-1">
                <Label>{t("dataBrowser.operator")}</Label>
                <Select value={op} onValueChange={(v) => setOp(v as FilterOp)}>
                  <SelectTrigger>
                    <SelectValue placeholder={t("dataBrowser.operator")} />
                  </SelectTrigger>
                  <SelectContent>
                    {col.operators.map((o) => (
                      <SelectItem key={o} value={o}>
                        {t(`dataBrowser.op.${o}`)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              </div>
            )}

            {col && op && !NO_VALUE_OPS.includes(op) && (
              <div className="space-y-1">
                {col.category === "bool" ? (
                  <>
                    <Label>{t("dataBrowser.value")}</Label>
                    <Select value={value} onValueChange={setValue}>
                      <SelectTrigger>
                        <SelectValue placeholder={t("dataBrowser.value")} />
                      </SelectTrigger>
                      <SelectContent>
                        <SelectItem value="true">{t("dataBrowser.true")}</SelectItem>
                        <SelectItem value="false">{t("dataBrowser.false")}</SelectItem>
                      </SelectContent>
                    </Select>
                  </>
                ) : op === "between" ? (
                  <div className="grid grid-cols-2 gap-2">
                    <div className="space-y-1">
                      <Label>{t("dataBrowser.from")}</Label>
                      <Input type={inputType(col.category)} value={value} onChange={(e) => setValue(e.target.value)} dir="ltr" />
                    </div>
                    <div className="space-y-1">
                      <Label>{t("dataBrowser.to")}</Label>
                      <Input type={inputType(col.category)} value={value2} onChange={(e) => setValue2(e.target.value)} dir="ltr" />
                    </div>
                  </div>
                ) : (
                  <>
                    <Label>{t("dataBrowser.value")}</Label>
                    <Input
                      // a comma-separated list is free text whatever the column type
                      type={op === "in" ? "text" : inputType(col.category)}
                      value={value}
                      onChange={(e) => setValue(e.target.value)}
                      onKeyDown={(e) => e.key === "Enter" && apply()}
                      placeholder={op === "in" ? t("dataBrowser.listHint") : undefined}
                      dir="ltr"
                    />
                  </>
                )}
              </div>
            )}

            <Button className="w-full" size="sm" disabled={!canApply} onClick={apply}>
              {t("dataBrowser.apply")}
            </Button>
          </PopoverContent>
        </Popover>

        {filters.length > 0 && (
          <Button variant="ghost" size="sm" onClick={() => onChange([])}>
            {t("common.clearFilters")}
          </Button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <Filter className="h-4 w-4 text-muted-foreground" />
        {filters.length === 0 ? (
          <span className="text-muted-foreground">{t("dataBrowser.noFilters")}</span>
        ) : (
          filters.map((f, i) => (
            <Badge key={`${f.column}-${i}`} variant="secondary" className="gap-1 font-normal">
              <span dir="ltr">{describeFilter(f, t)}</span>
              <button
                type="button"
                aria-label={t("dataBrowser.removeFilter")}
                className="rounded-sm opacity-70 hover:opacity-100"
                onClick={() => onChange(filters.filter((_, j) => j !== i))}
              >
                <X className="h-3 w-3" />
              </button>
            </Badge>
          ))
        )}
      </div>
    </div>
  );
}
