import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Pencil, Plus, Star, Trash2 } from "lucide-react";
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
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useLanguage } from "@/contexts/LanguageContext";
import { useToast } from "@/hooks/use-toast";
import { apiRequest, queryClient } from "@/lib/queryClient";
import type { InvoiceTemplate, InvoiceTemplatePage } from "@/lib/invoiceReceipt";
import { InvoiceTemplateDialog, TEMPLATES_QUERY_KEY } from "./InvoiceTemplateDialog";

/**
 * A company's invoice templates: how its invoices print on the drivers' portable
 * printers. Until one is saved, printing uses the company name on 58 mm paper
 * in both languages.
 */
export function InvoiceTemplatesTab({ companyName }: { companyName: string }) {
  const { t } = useLanguage();
  const { toast } = useToast();
  const [editing, setEditing] = useState<InvoiceTemplate | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [deleting, setDeleting] = useState<InvoiceTemplate | null>(null);

  const { data, isLoading, error } = useQuery<InvoiceTemplatePage>({
    queryKey: TEMPLATES_QUERY_KEY,
    queryFn: async () => await apiRequest("/invoice-template/?per_page=100"),
  });
  const templates = data?.invoice_templates ?? [];

  const onError = (err: Error) =>
    toast({ title: t("common.error"), description: err.message, variant: "destructive" });
  const refresh = () => queryClient.invalidateQueries({ queryKey: TEMPLATES_QUERY_KEY });

  const makeDefault = useMutation({
    mutationFn: (uuid: string) =>
      apiRequest(`/invoice-template/${uuid}`, { method: "PUT", body: { is_default: true } }),
    onSuccess: refresh,
    onError,
  });

  const remove = useMutation({
    mutationFn: (uuid: string) => apiRequest(`/invoice-template/${uuid}`, { method: "DELETE" }),
    onSuccess: () => {
      refresh();
      setDeleting(null);
      toast({ title: t("invoiceTemplates.deleted") });
    },
    onError,
  });

  const openEditor = (template: InvoiceTemplate | null) => {
    setEditing(template);
    setDialogOpen(true);
  };

  return (
    <Card>
      <CardHeader className="flex flex-row items-start justify-between gap-4 space-y-0">
        <div className="space-y-1">
          <CardTitle>{t("invoiceTemplates.title")}</CardTitle>
          <p className="text-sm text-gray-500">{t("invoiceTemplates.description")}</p>
        </div>
        <Button onClick={() => openEditor(null)} data-testid="invoice-template-new">
          <Plus className="h-4 w-4 me-1" />
          {t("invoiceTemplates.new")}
        </Button>
      </CardHeader>
      <CardContent>
        {isLoading ? (
          <p className="text-sm text-gray-500">{t("common.loading")}</p>
        ) : error ? (
          <p className="text-sm text-red-600">{t("invoiceTemplates.loadFailed")}</p>
        ) : templates.length === 0 ? (
          <p className="text-sm text-gray-500" data-testid="invoice-templates-empty">
            {t("invoiceTemplates.empty")}
          </p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>{t("invoiceTemplates.name")}</TableHead>
                <TableHead>{t("invoiceTemplates.paperWidth")}</TableHead>
                <TableHead>{t("invoiceTemplates.language")}</TableHead>
                <TableHead className="text-end">{t("common.actions")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {templates.map((template) => (
                <TableRow key={template.uuid} data-testid={`invoice-template-row-${template.uuid}`}>
                  <TableCell className="font-medium">
                    {template.name}
                    {template.is_default && (
                      <Badge variant="secondary" className="ms-2">
                        {t("invoiceTemplates.default")}
                      </Badge>
                    )}
                  </TableCell>
                  <TableCell>{template.paper_width_mm} mm</TableCell>
                  <TableCell>{t(`invoiceTemplates.language.${template.language}`)}</TableCell>
                  <TableCell className="text-end space-x-1 rtl:space-x-reverse whitespace-nowrap">
                    {!template.is_default && (
                      <Button
                        size="sm"
                        variant="ghost"
                        title={t("invoiceTemplates.makeDefault")}
                        disabled={makeDefault.isPending}
                        onClick={() => makeDefault.mutate(template.uuid!)}
                      >
                        <Star className="h-4 w-4" />
                      </Button>
                    )}
                    <Button size="sm" variant="ghost" title={t("common.edit")} onClick={() => openEditor(template)}>
                      <Pencil className="h-4 w-4" />
                    </Button>
                    <Button size="sm" variant="ghost" title={t("common.delete")} onClick={() => setDeleting(template)}>
                      <Trash2 className="h-4 w-4 text-red-600" />
                    </Button>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>

      <InvoiceTemplateDialog
        open={dialogOpen}
        onOpenChange={setDialogOpen}
        template={editing}
        companyName={companyName}
      />

      <AlertDialog open={!!deleting} onOpenChange={(open) => !open && setDeleting(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t("invoiceTemplates.deleteTitle", { name: deleting?.name ?? "" })}</AlertDialogTitle>
            <AlertDialogDescription>{t("invoiceTemplates.deleteBody")}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("common.cancel")}</AlertDialogCancel>
            <AlertDialogAction
              className="bg-red-600 hover:bg-red-700"
              onClick={(e) => {
                e.preventDefault();
                if (deleting?.uuid) remove.mutate(deleting.uuid);
              }}
            >
              {t("common.delete")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </Card>
  );
}
