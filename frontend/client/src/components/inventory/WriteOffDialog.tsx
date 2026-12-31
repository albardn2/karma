import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useLanguage } from "@/contexts/LanguageContext";
import { toast } from "@/hooks/use-toast";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { fmtQty, refreshStock, STOCK_REASONS } from "@/lib/stock";

interface Lot {
  uuid: string;
  lot_id?: string | null;
  current_quantity?: number | null;
  unit?: string | null;
}

/** Writes off what is left of a lot. The amount is read by the server from the
 *  lot itself, so a stale page cannot write off the wrong quantity. */
export function WriteOffDialog({ lot, onClose }: { lot: Lot; onClose: () => void }) {
  const { t, te } = useLanguage();
  const [reason, setReason] = useState("");
  const [notes, setNotes] = useState("");
  const save = useMutation({
    mutationFn: () =>
      apiRequest(`/inventory/${lot.uuid}/zero-out`, {
        method: "POST",
        body: { reason, ...(notes.trim() ? { notes: notes.trim() } : {}) },
      }),
    onSuccess: (res: any) => {
      refreshStock();
      toast({ title: t("writeOff.done"), description: `${res.lot_id ?? ""} · ${fmtQty(res.previous_quantity)} → 0` });
      onClose();
    },
    onError: (e) => toast({ title: t("writeOff.failed"), description: apiErrorMessage(e), variant: "destructive" }),
  });
  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("writeOff.title")}</DialogTitle>
          <DialogDescription>
            {t("writeOff.body", {
              lot: lot.lot_id || lot.uuid.slice(0, 8),
              qty: fmtQty(lot.current_quantity ?? 0),
              unit: te(lot.unit),
            })}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label>{t("stockCount.reason")} *</Label>
            <Select value={reason} onValueChange={setReason}>
              <SelectTrigger data-testid="write-off-reason">
                <SelectValue placeholder={t("stockCount.chooseReason")} />
              </SelectTrigger>
              <SelectContent>
                {STOCK_REASONS.map((r) => (
                  <SelectItem key={r} value={r}>{t(`stockReason.${r}`)}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-1.5">
            <Label>{t("inventory.notesOptional")}</Label>
            <Textarea rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>{t("common.cancel")}</Button>
          <Button variant="destructive" disabled={!reason || save.isPending} onClick={() => save.mutate()} data-testid="confirm-write-off">
            {t("writeOff.action")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
