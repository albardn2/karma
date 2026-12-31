import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { EntityPicker, type Entity } from "@/components/inventory/EntityPicker";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { CURRENCIES, parseQty, refreshStock } from "@/lib/stock";
import { useLanguage } from "@/contexts/LanguageContext";
import { useCan } from "@/hooks/use-can";
import { toast } from "@/hooks/use-toast";

/**
 * Add opening stock: a lot, its quantity and its cost in one request. The one
 * form for stock that no purchase order or batch brought in.
 *
 * Opened from a warehouse or a material page, that side is fixed and the other
 * is picked; from the inventory page both are picked.
 */
export function ManualAddInventoryDialog({
  warehouseUuid: fixedWarehouseUuid,
  warehouseName,
  materialUuid: fixedMaterialUuid,
  materialName,
  materialUnit,
}: {
  warehouseUuid?: string;
  warehouseName?: string;
  materialUuid?: string;
  materialName?: string;
  materialUnit?: string;
}) {
  const { t, te } = useLanguage();
  const can = useCan();
  const [open, setOpen] = useState(false);
  const [materialUuid, setMaterialUuid] = useState(fixedMaterialUuid ?? "");
  const [warehouseUuid, setWarehouseUuid] = useState(fixedWarehouseUuid ?? "");
  const [quantity, setQuantity] = useState("");
  const [costPerUnit, setCostPerUnit] = useState("");
  const [currency, setCurrency] = useState("");
  const [lotId, setLotId] = useState("");
  const [expiration, setExpiration] = useState("");
  const [notes, setNotes] = useState("");

  // only a side that is not fixed needs a list to choose from
  const { data: materialData } = useQuery<any>({
    queryKey: ["/material/", "for-manual-add"],
    queryFn: () => apiRequest("/material/?per_page=100"),
    enabled: open && !fixedMaterialUuid,
  });
  const { data: warehouseData } = useQuery<any>({
    queryKey: ["/warehouse/", "for-manual-add"],
    queryFn: () => apiRequest("/warehouse/?per_page=100"),
    enabled: open && !fixedWarehouseUuid,
  });
  const materials: Entity[] = materialData?.materials ?? [];
  const warehouses: Entity[] = warehouseData?.warehouses ?? [];
  const material = materials.find((m) => m.uuid === materialUuid);

  // the unit always comes from the material, never from a free choice
  const unit = fixedMaterialUuid ? materialUnit : material?.measure_unit;

  const reset = () => {
    setMaterialUuid(fixedMaterialUuid ?? "");
    setWarehouseUuid(fixedWarehouseUuid ?? "");
    setQuantity("");
    setCostPerUnit("");
    setCurrency("");
    setLotId("");
    setExpiration("");
    setNotes("");
  };

  const qtyNumber = parseQty(quantity);
  const qtyValid = qtyNumber != null && qtyNumber > 0;
  const cost = parseQty(costPerUnit);
  const canSubmit = !!materialUuid && !!warehouseUuid && qtyValid && cost != null && cost >= 0 && !!currency;

  const addStock = useMutation({
    mutationFn: () =>
      apiRequest("/inventory/manual-add", {
        method: "POST",
        body: {
          material_uuid: materialUuid,
          warehouse_uuid: warehouseUuid,
          quantity: qtyNumber,
          ...(notes ? { notes } : {}),
          ...(lotId ? { lot_id: lotId } : {}),
          ...(expiration ? { expiration_date: `${expiration}T00:00:00` } : {}),
          cost_per_unit: cost,
          currency,
        },
      }),
    onSuccess: () => {
      refreshStock();
      toast({
        title: t("warehouses.stockAdded"),
        description: `${qtyNumber} ${unit ? te(unit) : ""} · ${materialName ?? material?.name ?? ""}`,
      });
      reset();
      setOpen(false);
    },
    onError: (e: any) =>
      toast({
        title: t("warehouses.addStockFailed"),
        description: apiErrorMessage(e),
        variant: "destructive",
      }),
  });

  if (!can("inventory", "create")) return null;

  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o);
        if (!o) reset();
      }}
    >
      <DialogTrigger asChild>
        <Button size="sm" className="brand-gradient gap-1" data-testid="add-inventory-button">
          <Plus className="h-4 w-4" />
          {t("openingStock.add")}
        </Button>
      </DialogTrigger>
      <DialogContent className="max-w-lg max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>
            {t("openingStock.add")}
            {(warehouseName ?? materialName) ? ` — ${warehouseName ?? materialName}` : ""}
          </DialogTitle>
          <DialogDescription>{t("openingStock.hint")}</DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          {!fixedMaterialUuid && (
            <EntityPicker kind="material" options={materials} value={materialUuid} onChange={setMaterialUuid} />
          )}
          {!fixedWarehouseUuid && (
            <EntityPicker kind="warehouse" options={warehouses} value={warehouseUuid} onChange={setWarehouseUuid} />
          )}

          {/* the fixed side, read-only */}
          {fixedMaterialUuid && (
            <div className="space-y-1.5">
              <Label>{t("materials.materialName")}</Label>
              <p
                className="rounded-md border border-gray-200 bg-gray-50 px-3 py-2 text-sm"
                data-testid="fixed-material"
              >
                {materialName ?? "—"}
                {materialUnit && (
                  <span className="ms-2 text-xs text-gray-500">{te(materialUnit)}</span>
                )}
              </p>
            </div>
          )}

          {/* quantity — unit comes from the material, it is not a free choice */}
          <div className="space-y-1.5">
            <Label>{t("warehouses.quantity")} *</Label>
            <div className="flex items-center gap-2">
              <Input
                type="number"
                min={0}
                step="any"
                value={quantity}
                onChange={(e) => setQuantity(e.target.value)}
                placeholder="0"
                data-testid="quantity-input"
              />
              <span className="text-sm text-gray-500 whitespace-nowrap min-w-14">
                {unit ? te(unit) : "—"}
              </span>
            </div>
            {quantity !== "" && !qtyValid && (
              <p className="text-xs text-red-600">{t("warehouses.quantityPositive")}</p>
            )}
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label>{t("inventory.costPerUnit")} *</Label>
              <Input
                type="number"
                min={0}
                step="any"
                value={costPerUnit}
                onChange={(e) => setCostPerUnit(e.target.value)}
                placeholder="0.00"
                data-testid="cost-input"
              />
              <p className="text-xs text-gray-500">{t("openingStock.costHint")}</p>
            </div>
            <div className="space-y-1.5">
              <Label>{t("common.currency")} *</Label>
              <Select value={currency} onValueChange={setCurrency}>
                <SelectTrigger data-testid="currency-select">
                  <SelectValue placeholder="—" />
                </SelectTrigger>
                <SelectContent>
                  {CURRENCIES.map((c) => (
                    <SelectItem key={c} value={c}>
                      {te(c)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>

          {/* optional lot + expiry */}
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-1.5">
              <Label>{t("inventory.lotIdOptional")}</Label>
              <Input
                value={lotId}
                onChange={(e) => setLotId(e.target.value)}
                placeholder={t("warehouses.lotAutoGenerated")}
                data-testid="lot-input"
              />
            </div>
            <div className="space-y-1.5">
              <Label>{t("inventory.expirationDateOptional")}</Label>
              <Input
                type="date"
                value={expiration}
                onChange={(e) => setExpiration(e.target.value)}
                data-testid="expiration-input"
              />
            </div>
          </div>

          <div className="space-y-1.5">
            <Label>{t("inventory.notesOptional")}</Label>
            <Textarea
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder={t("inventory.enterNotes")}
              rows={2}
              data-testid="notes-input"
            />
          </div>

          <p className="text-xs text-gray-500">{t("openingStock.lotHint")}</p>
        </div>

        <div className="flex justify-end gap-2 pt-2">
          <Button variant="outline" onClick={() => setOpen(false)}>
            {t("common.cancel")}
          </Button>
          <Button
            className="brand-gradient"
            disabled={!canSubmit || addStock.isPending}
            onClick={() => addStock.mutate()}
            data-testid="submit-add-inventory"
          >
            {addStock.isPending ? t("common.loading") : t("openingStock.add")}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
