import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { CheckCircle2, Hourglass, RotateCcw } from "lucide-react";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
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
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { useLanguage } from "@/contexts/LanguageContext";
import { useAuth } from "@/contexts/AuthContext";
import { useCan } from "@/hooks/use-can";
import { toast } from "@/hooks/use-toast";
import { apiErrorMessage, apiRequest } from "@/lib/queryClient";
import { fmtMoney, fmtQty, parseQty, refreshStock } from "@/lib/stock";
import type { ProcessRead } from "@/types/process";

interface OutputLine {
  material_uuid: string;
  material_name: string | null;
  unit: string | null;
  lot_id: string | null;
  estimated_quantity: number | null;
  current_output: number;
  already_left: number | null;
  new_output: number | null;
  cost_per_unit: number | null;
  new_cost_per_unit: number | null;
  cost_change_of_left: number | null;
  goes_negative: boolean;
}

interface InputLine {
  material_uuid: string;
  material_name: string | null;
  unit: string | null;
  recorded_quantity: number;
  max_quantity: number;
  new_quantity: number | null;
}

interface BatchOutput {
  outputs: OutputLine[];
  inputs: InputLine[];
  cost_currency: string;
}

export function OutputStatusBadge({ status, createdAt }: { status?: string; createdAt?: string }) {
  const { t } = useLanguage();
  if (status !== "estimated") {
    return <Badge variant="secondary">{t("batchOutput.final")}</Badge>;
  }
  const days = createdAt ? Math.floor((Date.now() - new Date(createdAt).getTime()) / 86_400_000) : 0;
  return (
    <Badge className="bg-amber-100 text-amber-800 hover:bg-amber-100" data-testid="badge-estimated">
      {t("batchOutput.estimated")}
      {days > 0 && ` · ${t("batchOutput.days", { count: days })}`}
    </Badge>
  );
}

export function BatchOutputCard({ process }: { process: ProcessRead }) {
  const { t } = useLanguage();
  const { isAdmin } = useAuth();
  const can = useCan();
  const [finalizing, setFinalizing] = useState(false);
  const estimated = process.output_status === "estimated";
  const history = process.output_history ?? [];

  const reopen = useMutation({
    mutationFn: () => apiRequest(`/batch-output/${process.uuid}/reopen`, { method: "POST" }),
    onSuccess: () => {
      refreshStock();
      toast({ title: t("batchOutput.reopened") });
    },
    onError: (e) => toast({ title: t("common.error"), description: apiErrorMessage(e), variant: "destructive" }),
  });

  return (
    <Card className={estimated ? "border-amber-300" : undefined} data-testid="batch-output-card">
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <CardTitle className="flex items-center gap-2">
            {estimated ? <Hourglass className="h-5 w-5 text-amber-600" /> : <CheckCircle2 className="h-5 w-5 text-green-600" />}
            {t("batchOutput.title")}
            <OutputStatusBadge status={process.output_status} createdAt={process.created_at} />
          </CardTitle>
          {estimated && can("batch_output", "create") && (
            <Button onClick={() => setFinalizing(true)} data-testid="button-finalize">
              {t("batchOutput.finalize")}
            </Button>
          )}
          {!estimated && isAdmin && can("batch_output", "create") && (
            <AlertDialog>
              <AlertDialogTrigger asChild>
                <Button variant="outline" size="sm" disabled={reopen.isPending} data-testid="button-reopen">
                  <RotateCcw className="h-4 w-4 me-2" />
                  {t("batchOutput.reopen")}
                </Button>
              </AlertDialogTrigger>
              <AlertDialogContent>
                <AlertDialogHeader>
                  <AlertDialogTitle>{t("batchOutput.reopenTitle")}</AlertDialogTitle>
                  <AlertDialogDescription>{t("batchOutput.reopenBody")}</AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
                  <AlertDialogAction onClick={() => reopen.mutate()} data-testid="confirm-reopen">
                    {t("batchOutput.reopen")}
                  </AlertDialogAction>
                </AlertDialogFooter>
              </AlertDialogContent>
            </AlertDialog>
          )}
        </div>
        {estimated && <CardDescription>{t("batchOutput.estimatedHint")}</CardDescription>}
      </CardHeader>
      {history.length > 0 && (
        <CardContent>
          <ul className="space-y-1 text-sm text-gray-600" data-testid="batch-output-history">
            {history.map((h, i) => (
              <li key={i}>
                <span className="font-medium text-gray-900">{t(`batchOutput.action.${h.action}`)}</span>
                {" · "}
                <span dir="ltr">{h.outputs.map((o) => fmtQty(o.quantity)).join(" / ")}</span>
                {" · "}
                <bdi>{new Date(h.at).toLocaleString()}</bdi>
                {h.by_name && <> · <bdi>{h.by_name}</bdi></>}
              </li>
            ))}
          </ul>
        </CardContent>
      )}
      {finalizing && <FinalizeDialog processUuid={process.uuid} onClose={() => setFinalizing(false)} />}
    </Card>
  );
}

type Mode = "total" | "left";

function FinalizeDialog({ processUuid, onClose }: { processUuid: string; onClose: () => void }) {
  const { t, te } = useLanguage();
  const [mode, setMode] = useState<Mode>("total");
  const [values, setValues] = useState<Record<string, string>>({});
  // ingredients start at what was recorded; only the ones changed are sent
  const [used, setUsed] = useState<Record<string, string>>({});

  const { data, error } = useQuery<BatchOutput>({
    queryKey: ["/batch-output/", processUuid],
    queryFn: () => apiRequest(`/batch-output/${processUuid}`),
  });
  const lines = data?.outputs ?? [];
  // "left now" needs a lot this batch alone filled, with something already gone from it
  const canMeasureLeft = lines.length > 0 && lines.every((l) => l.already_left != null);

  const parsed = lines.map((l) => ({ line: l, value: parseQty(values[l.material_uuid] ?? "") }));
  const outputsReady =
    parsed.length > 0 && parsed.every((p) => p.value != null && (mode === "total" ? p.value > 0 : p.value >= 0));
  const outputs = parsed.map((p) => ({
    material_uuid: p.line.material_uuid,
    [mode === "total" ? "quantity" : "left_now"]: p.value,
  }));

  const ingredients = data?.inputs ?? [];
  const usedValue = (l: InputLine) => used[l.material_uuid] ?? String(l.recorded_quantity);
  const usedParsed = ingredients.map((l) => ({ line: l, value: parseQty(usedValue(l)) }));
  const inputsReady = usedParsed.every((p) => p.value != null && p.value >= 0);
  const inputs = usedParsed
    .filter((p) => p.value != null && Math.abs(p.value - p.line.recorded_quantity) > 1e-9)
    .map((p) => ({ material_uuid: p.line.material_uuid, quantity: p.value as number }));
  const body = { outputs, inputs };
  const ready = outputsReady && inputsReady;

  // the server works out the preview, so it can never disagree with what is saved
  const preview = useQuery<BatchOutput>({
    queryKey: ["/batch-output/", processUuid, "preview", body],
    queryFn: () => apiRequest(`/batch-output/${processUuid}/preview`, { method: "POST", body }),
    enabled: ready,
    retry: false,
  });

  const save = useMutation({
    mutationFn: () => apiRequest(`/batch-output/${processUuid}/finalize`, { method: "POST", body }),
    onSuccess: () => {
      refreshStock();
      toast({ title: t("batchOutput.finalized") });
      onClose();
    },
    onError: (e) => toast({ title: t("common.error"), description: apiErrorMessage(e), variant: "destructive" }),
  });

  const currency = data ? te(data.cost_currency) : "";
  const shown = ready ? preview.data : undefined;
  const problem = error ?? (ready ? preview.error : null);

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent className="max-w-xl max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t("batchOutput.finalize")}</DialogTitle>
          <DialogDescription>{t("batchOutput.finalizeHint")}</DialogDescription>
        </DialogHeader>

        <div className="flex gap-2" role="radiogroup" aria-label={t("batchOutput.finalize")}>
          {(["total", "left"] as Mode[]).map((m) => (
            <Button
              key={m}
              type="button"
              size="sm"
              role="radio"
              aria-checked={mode === m}
              variant={mode === m ? "default" : "outline"}
              disabled={m === "left" && !canMeasureLeft}
              onClick={() => {
                setMode(m);
                setValues({});
              }}
              data-testid={`finalize-mode-${m}`}
            >
              {t(`batchOutput.mode.${m}`)}
            </Button>
          ))}
        </div>
        <p className="text-xs text-gray-500">
          {t(mode === "left" ? "batchOutput.leftHint" : canMeasureLeft || !data ? "batchOutput.totalHint" : "batchOutput.leftUnavailable")}
        </p>

        <div className="space-y-4">
          {lines.map((l) => {
            const p = shown?.outputs.find((o) => o.material_uuid === l.material_uuid);
            return (
              <div key={l.material_uuid} className="rounded-lg border p-3 space-y-3">
                <div className="flex flex-wrap justify-between gap-2 text-sm">
                  <span className="font-medium">{l.material_name}</span>
                  <span className="text-gray-500">
                    {t("batchOutput.estimatedQty")}: {fmtQty(l.estimated_quantity ?? l.current_output)} {te(l.unit)}
                    {" · "}
                    {t("batchOutput.alreadyLeft")}: {fmtQty(l.already_left)}
                  </span>
                </div>
                <div className="space-y-1.5">
                  <Label htmlFor={`out-${l.material_uuid}`}>{t(`batchOutput.mode.${mode}`)} *</Label>
                  <div className="flex items-center gap-2">
                    <Input
                      id={`out-${l.material_uuid}`}
                      type="number"
                      min={0}
                      step="any"
                      value={values[l.material_uuid] ?? ""}
                      onChange={(e) => setValues((v) => ({ ...v, [l.material_uuid]: e.target.value }))}
                      data-testid={`input-actual-${l.material_uuid}`}
                    />
                    <span className="text-sm text-gray-500">{te(l.unit)}</span>
                  </div>
                </div>
                {p && (
                  <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm" data-testid={`preview-${l.material_uuid}`}>
                    <dt className="text-gray-500">{t("batchOutput.actualTotal")}</dt>
                    <dd className="text-end tabular-nums">{fmtQty(p.new_output)}</dd>
                    <dt className="text-gray-500">{t("batchOutput.unitCost")}</dt>
                    <dd className="text-end tabular-nums" dir="ltr">
                      {fmtMoney(p.cost_per_unit)} → <b>{fmtMoney(p.new_cost_per_unit)}</b> {currency}
                    </dd>
                    <dt className="text-gray-500">{t("batchOutput.costChange")}</dt>
                    <dd className="text-end tabular-nums" dir="ltr">
                      {(p.cost_change_of_left ?? 0) > 0 && "+"}
                      {fmtMoney(p.cost_change_of_left)} {currency}
                    </dd>
                  </dl>
                )}
                {p?.goes_negative && (
                  <p className="rounded bg-amber-50 p-2 text-sm text-amber-800" data-testid="warn-negative">
                    {t("batchOutput.goesNegative")}
                  </p>
                )}
              </div>
            );
          })}
          {ingredients.length > 0 && (
            <div className="space-y-2" data-testid="batch-inputs">
              <div>
                <p className="text-sm font-medium">{t("batchOutput.inputsTitle")}</p>
                <p className="text-xs text-gray-500">{t("batchOutput.inputsHint")}</p>
              </div>
              {ingredients.map((l) => {
                const changed = inputs.some((i) => i.material_uuid === l.material_uuid);
                return (
                  <div key={l.material_uuid} className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-lg border p-3">
                    <Label htmlFor={`in-${l.material_uuid}`} className="flex-1 min-w-[8rem]">
                      {l.material_name}
                      <span className="block text-xs font-normal text-gray-500">
                        {t("batchOutput.recorded")}: {fmtQty(l.recorded_quantity)} {te(l.unit)}
                        {" · "}
                        {t("batchOutput.upTo", { max: fmtQty(l.max_quantity) })}
                      </span>
                    </Label>
                    <div className="flex items-center gap-2">
                      <Input
                        id={`in-${l.material_uuid}`}
                        type="number"
                        min={0}
                        step="any"
                        className={changed ? "w-32 border-amber-400" : "w-32"}
                        value={usedValue(l)}
                        onChange={(e) => setUsed((v) => ({ ...v, [l.material_uuid]: e.target.value }))}
                        data-testid={`input-used-${l.material_uuid}`}
                      />
                      <span className="text-sm text-gray-500">{te(l.unit)}</span>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
          {!!problem && <p className="text-sm text-red-600">{apiErrorMessage(problem)}</p>}
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={onClose}>{t("common.cancel")}</Button>
          <Button
            onClick={() => save.mutate()}
            disabled={!shown || preview.isFetching || save.isPending}
            data-testid="confirm-finalize"
          >
            {save.isPending ? t("common.saving") : t("batchOutput.finalize")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
