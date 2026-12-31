import { useMemo, useState } from "react";
import { Check, ChevronsUpDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { useLanguage } from "@/contexts/LanguageContext";
import { cn } from "@/lib/utils";

export interface Entity {
  uuid: string;
  name: string;
  sku?: string;
  measure_unit?: string;
}

/**
 * A searchable list to pick one material or warehouse from, inside a dialog.
 *
 * A plain inline dropdown: a Radix Popover/Command would be unreachable, since
 * the Dialog traps focus and blocks pointer events on portalled content.
 */
export function EntityPicker({
  kind,
  options,
  value,
  onChange,
}: {
  kind: "material" | "warehouse";
  options: Entity[];
  value: string;
  onChange: (uuid: string) => void;
}) {
  const { t, te } = useLanguage();
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const picked = options.find((o) => o.uuid === value);
  const placeholder = t(kind === "material" ? "inventory.searchMaterials" : "inventory.searchWarehouses");
  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return q ? options.filter((o) => o.name?.toLowerCase().includes(q) || o.sku?.toLowerCase().includes(q)) : options;
  }, [options, search]);

  return (
    <div className="space-y-1.5">
      <Label>{t(kind === "material" ? "materials.materialName" : "inventory.warehouse")} *</Label>
      <div className="relative">
        <Button
          variant="outline"
          type="button"
          className="w-full justify-between font-normal"
          onClick={() => setOpen((o) => !o)}
          data-testid={`${kind}-combobox`}
        >
          <span className={picked ? "" : "text-gray-500"}>{picked ? picked.name : placeholder}</span>
          <ChevronsUpDown className="ms-2 h-4 w-4 shrink-0 opacity-50" />
        </Button>
        {open && (
          <div className="absolute z-50 w-full mt-1 rounded-md border border-gray-200 bg-white shadow-lg">
            <div className="p-2">
              <Input
                autoFocus
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={placeholder}
                data-testid={`${kind}-search`}
              />
            </div>
            <div className="max-h-48 overflow-y-auto pb-1">
              {filtered.length === 0 ? (
                <p className="px-3 py-2 text-sm text-gray-400">{t("common.noResults")}</p>
              ) : (
                filtered.map((o) => (
                  <div
                    key={o.uuid}
                    role="option"
                    aria-selected={value === o.uuid}
                    className="flex items-center px-3 py-2 text-sm hover:bg-gray-100 cursor-pointer"
                    onClick={() => {
                      onChange(o.uuid);
                      setOpen(false);
                      setSearch("");
                    }}
                    data-testid={`${kind}-option-${o.uuid}`}
                  >
                    <Check className={cn("me-2 h-4 w-4 shrink-0", value === o.uuid ? "opacity-100" : "opacity-0")} />
                    <span className="truncate">{o.name}</span>
                    {o.measure_unit && <span className="ms-auto ps-2 text-xs text-gray-400">{te(o.measure_unit)}</span>}
                  </div>
                ))
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
