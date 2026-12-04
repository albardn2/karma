import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Loader2, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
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
} from "@/components/ui/alert-dialog";
import { useLanguage } from "@/contexts/LanguageContext";
import { useToast } from "@/hooks/use-toast";
import { apiErrorMessage, apiRequest, queryClient } from "@/lib/queryClient";

interface RemoveStopResult {
  task_execution_uuid: string;
  current_task_execution_uuid: string | null;
  customer_tagged: boolean;
}

/** Takes an upcoming or current stop off a trip under way
 * (POST /workflow-execution/<uuid>/remove-stop), optionally tagging its
 * customer skip_distribution. */
export function RemoveStopButton({
  workflowExecutionUuid,
  taskExecutionUuid,
  onRemoved,
}: {
  workflowExecutionUuid: string;
  taskExecutionUuid: string;
  // the step that is current now, when removing the current stop started one
  onRemoved: (currentTaskExecutionUuid: string | null) => void;
}) {
  const { t } = useLanguage();
  const { toast } = useToast();
  const [open, setOpen] = useState(false);
  const [skipCustomer, setSkipCustomer] = useState(false);

  const removeMutation = useMutation({
    mutationFn: async (): Promise<RemoveStopResult> =>
      apiRequest(`/workflow-execution/${workflowExecutionUuid}/remove-stop`, {
        method: "POST",
        body: { task_execution_uuid: taskExecutionUuid, skip_customer: skipCustomer },
      }),
    onSuccess: async (data) => {
      // the run's chain, the stop and possibly the customer's tags changed
      await queryClient.invalidateQueries({
        predicate: (q) => {
          const key = String(q.queryKey[0] ?? "");
          return (
            key.startsWith("/workflow-execution") ||
            key.startsWith("/task-execution") ||
            key.startsWith("/trip") ||
            key.startsWith("/customer") ||
            (key.startsWith("/dashboard/") && key.includes("trip-stops"))
          );
        },
      });
      await queryClient.refetchQueries({ queryKey: ["/workflow-execution/", workflowExecutionUuid] });
      setOpen(false);
      setSkipCustomer(false);
      onRemoved(data.current_task_execution_uuid);
      toast({
        title: t("workflows.stopRemoved"),
        description: data.customer_tagged ? t("workflows.stopRemovedTagged") : undefined,
      });
    },
    onError: (error: unknown) => {
      toast({
        title: t("common.error"),
        description: apiErrorMessage(error, t("workflows.removeStopFailed")),
        variant: "destructive",
      });
    },
  });

  return (
    <>
      <Button
        variant="outline"
        size="sm"
        className="text-red-600 border-red-200 hover:bg-red-50"
        onClick={() => setOpen(true)}
        data-testid="button-remove-stop"
      >
        <Trash2 className="me-2 h-4 w-4" />
        {t("workflows.removeStop")}
      </Button>
      <AlertDialog open={open} onOpenChange={(next) => !removeMutation.isPending && setOpen(next)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("workflows.removeStopTitle")}</AlertDialogTitle>
            <AlertDialogDescription>{t("workflows.removeStopDesc")}</AlertDialogDescription>
          </AlertDialogHeader>
          <div className="flex items-start gap-3 rounded-md border p-3">
            <Checkbox
              id="remove-stop-skip-customer"
              checked={skipCustomer}
              onCheckedChange={(v) => setSkipCustomer(v === true)}
              data-testid="checkbox-remove-stop-skip-customer"
            />
            <div className="space-y-1">
              <Label htmlFor="remove-stop-skip-customer">{t("workflows.removeStopSkipCustomer")}</Label>
              <p className="text-xs text-gray-500">{t("workflows.removeStopSkipCustomerHint")}</p>
            </div>
          </div>
          <AlertDialogFooter>
            <AlertDialogCancel disabled={removeMutation.isPending} data-testid="button-cancel-remove-stop">
              {t("common.cancel")}
            </AlertDialogCancel>
            <AlertDialogAction
              onClick={(e) => {
                // stay open until the request settles, so a failure is shown here
                e.preventDefault();
                removeMutation.mutate();
              }}
              disabled={removeMutation.isPending}
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              data-testid="button-confirm-remove-stop"
            >
              {removeMutation.isPending && <Loader2 className="me-2 h-4 w-4 animate-spin" />}
              {t("workflows.removeStopConfirm")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  );
}
