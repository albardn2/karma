import { useEffect, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { useLanguage } from "@/contexts/LanguageContext";
import { useToast } from "@/hooks/use-toast";
import { apiRequest, queryClient } from "@/lib/queryClient";
import {
  type InvoiceLanguage,
  type InvoiceTemplate,
  type InvoiceTemplateFields,
  type PaperWidth,
  emptyTestInvoice,
  PRINTABLE_DOTS,
  receiptCopies,
  type TestInvoice,
  testReceipt,
} from "@/lib/invoiceReceipt";
import { InvoiceReceiptPreview } from "./InvoiceReceiptPreview";
import { TestInvoiceForm } from "./TestInvoiceForm";

export const TEMPLATES_QUERY_KEY = ["/invoice-template/"];

const EMPTY: InvoiceTemplateFields = {
  name: "",
  is_default: false,
  paper_width_mm: 58,
  language: "both",
  company_name: "",
  company_name_ar: "",
  address: "",
  address_ar: "",
  phone: "",
  tax_id: "",
  commercial_register: "",
  industrial_register: "",
  industrial_decision: "",
  footer_text: "",
  footer_text_ar: "",
  show_customer: true,
  show_due_date: false,
  show_amount_due: true,
  show_notes: false,
  show_signature: false,
  print_merchant_copy: false,
};

const TEXT_FIELDS = [
  "company_name",
  "company_name_ar",
  "address",
  "address_ar",
  "phone",
  "tax_id",
  "commercial_register",
  "industrial_register",
  "industrial_decision",
  "footer_text",
  "footer_text_ar",
] as const;
const SWITCHES = [
  "show_customer",
  "show_due_date",
  "show_amount_due",
  "show_notes",
  "show_signature",
  "print_merchant_copy",
] as const;

function fieldsOf(template: InvoiceTemplate | null, companyName: string): InvoiceTemplateFields {
  if (!template) return { ...EMPTY, company_name: companyName };
  // Only the editable fields: the API rejects read-only ones such as created_at.
  const keys = Object.keys(EMPTY) as (keyof InvoiceTemplateFields)[];
  return Object.fromEntries(keys.map((key) => [key, template[key] ?? EMPTY[key]])) as InvoiceTemplateFields;
}

/** Blank optional text goes to the API as null, so a cleared field clears. */
function toPayload(fields: InvoiceTemplateFields) {
  const payload: Record<string, unknown> = { ...fields, name: fields.name.trim() };
  for (const key of TEXT_FIELDS) {
    const value = fields[key]?.trim();
    payload[key] = value ? value : null;
  }
  return payload;
}

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** null to create a new template */
  template: InvoiceTemplate | null;
  /** pre-fills a new template's company name */
  companyName: string;
}

/** Create or edit one template, with the printed invoice previewed as you type. */
export function InvoiceTemplateDialog({ open, onOpenChange, template, companyName }: Props) {
  const { t } = useLanguage();
  const { toast } = useToast();
  const [fields, setFields] = useState<InvoiceTemplateFields>(() => fieldsOf(template, companyName));
  const [testInvoice, setTestInvoice] = useState<TestInvoice>(emptyTestInvoice);

  useEffect(() => {
    if (open) setFields(fieldsOf(template, companyName));
  }, [open, template, companyName]);

  const set = <K extends keyof InvoiceTemplateFields>(key: K, value: InvoiceTemplateFields[K]) =>
    setFields((prev) => ({ ...prev, [key]: value }));

  const save = useMutation({
    mutationFn: () =>
      template?.uuid
        ? apiRequest(`/invoice-template/${template.uuid}`, { method: "PUT", body: toPayload(fields) })
        : apiRequest("/invoice-template/", { method: "POST", body: toPayload(fields) }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: TEMPLATES_QUERY_KEY });
      toast({ title: t("invoiceTemplates.saved") });
      onOpenChange(false);
    },
    onError: (error: Error) =>
      toast({ title: t("common.error"), description: error.message, variant: "destructive" }),
  });

  const preview = testReceipt(
    {
      ...fields,
      uuid: template?.uuid ?? null,
      printable_dots: PRINTABLE_DOTS[fields.paper_width_mm],
    },
    testInvoice,
  );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-6xl max-h-[92vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>
            {template?.uuid ? t("invoiceTemplates.editTitle") : t("invoiceTemplates.newTitle")}
          </DialogTitle>
        </DialogHeader>

        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_auto]">
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-3">
              <div className="space-y-1.5 sm:col-span-3">
                <Label htmlFor="tpl-name">{t("invoiceTemplates.name")}</Label>
                <Input
                  id="tpl-name"
                  data-testid="invoice-template-name"
                  value={fields.name}
                  placeholder={t("invoiceTemplates.namePlaceholder")}
                  onChange={(e) => set("name", e.target.value)}
                />
              </div>
              <div className="space-y-1.5">
                <Label>{t("invoiceTemplates.paperWidth")}</Label>
                <Select
                  value={String(fields.paper_width_mm)}
                  onValueChange={(v) => set("paper_width_mm", Number(v) as PaperWidth)}
                >
                  <SelectTrigger data-testid="invoice-template-width">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="58">58 mm</SelectItem>
                    <SelectItem value="80">80 mm</SelectItem>
                  </SelectContent>
                </Select>
              </div>
              <div className="space-y-1.5 sm:col-span-2">
                <Label>{t("invoiceTemplates.language")}</Label>
                <Select
                  value={fields.language}
                  onValueChange={(v) => set("language", v as InvoiceLanguage)}
                >
                  <SelectTrigger data-testid="invoice-template-language">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectItem value="ar">{t("invoiceTemplates.language.ar")}</SelectItem>
                    <SelectItem value="en">{t("invoiceTemplates.language.en")}</SelectItem>
                    <SelectItem value="both">{t("invoiceTemplates.language.both")}</SelectItem>
                  </SelectContent>
                </Select>
              </div>
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <TextField label={t("invoiceTemplates.companyName")} value={fields.company_name} onChange={(v) => set("company_name", v)} dir="ltr" />
              <TextField label={t("invoiceTemplates.companyNameAr")} value={fields.company_name_ar} onChange={(v) => set("company_name_ar", v)} dir="rtl" />
              <TextField label={t("invoiceTemplates.address")} value={fields.address} onChange={(v) => set("address", v)} dir="ltr" multiline />
              <TextField label={t("invoiceTemplates.addressAr")} value={fields.address_ar} onChange={(v) => set("address_ar", v)} dir="rtl" multiline />
              <TextField label={t("invoiceTemplates.phone")} value={fields.phone} onChange={(v) => set("phone", v)} dir="ltr" />
              <TextField label={t("invoiceTemplates.taxId")} value={fields.tax_id} onChange={(v) => set("tax_id", v)} dir="ltr" />
            </div>

            <div className="grid gap-4 sm:grid-cols-3">
              <TextField label={t("invoiceTemplates.commercialRegister")} value={fields.commercial_register} onChange={(v) => set("commercial_register", v)} dir="ltr" />
              <TextField label={t("invoiceTemplates.industrialRegister")} value={fields.industrial_register} onChange={(v) => set("industrial_register", v)} dir="ltr" />
              <TextField label={t("invoiceTemplates.industrialDecision")} value={fields.industrial_decision} onChange={(v) => set("industrial_decision", v)} dir="ltr" />
            </div>

            <div className="grid gap-4 sm:grid-cols-2">
              <TextField label={t("invoiceTemplates.footer")} value={fields.footer_text} onChange={(v) => set("footer_text", v)} dir="ltr" multiline />
              <TextField label={t("invoiceTemplates.footerAr")} value={fields.footer_text_ar} onChange={(v) => set("footer_text_ar", v)} dir="rtl" multiline />
            </div>

            <div className="space-y-2">
              <Label>{t("invoiceTemplates.showOnInvoice")}</Label>
              <div className="grid gap-2 sm:grid-cols-2">
                {SWITCHES.map((key) => (
                  <label key={key} className="flex items-center justify-between gap-3 rounded-md border px-3 py-2 text-sm">
                    {t(`invoiceTemplates.${key}`)}
                    <Switch checked={fields[key]} onCheckedChange={(v) => set(key, v)} data-testid={`invoice-template-${key}`} />
                  </label>
                ))}
                <label className="flex items-center justify-between gap-3 rounded-md border px-3 py-2 text-sm">
                  {t("invoiceTemplates.isDefault")}
                  <Switch
                    checked={fields.is_default}
                    onCheckedChange={(v) => set("is_default", v)}
                    data-testid="invoice-template-is_default"
                  />
                </label>
              </div>
            </div>
          </div>

          <div className="space-y-2">
            <p className="text-sm text-gray-500">
              {t("invoiceTemplates.previewHint", { width: fields.paper_width_mm })}
            </p>
            <div className="overflow-x-auto rounded-md bg-gray-100 p-4 flex justify-center">
              <div className="space-y-6">
                {receiptCopies(fields).map((copy) => (
                  <InvoiceReceiptPreview key={copy ?? "single"} receipt={preview} copy={copy} />
                ))}
              </div>
            </div>
            <TestInvoiceForm invoice={testInvoice} onChange={setTestInvoice} template={fields} />
          </div>
        </div>

        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            {t("common.cancel")}
          </Button>
          <Button
            data-testid="invoice-template-save"
            disabled={!fields.name.trim() || save.isPending}
            onClick={() => save.mutate()}
          >
            {t("common.save")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function TextField({
  label,
  value,
  onChange,
  dir,
  multiline,
}: {
  label: string;
  value: string | null;
  onChange: (value: string) => void;
  dir: "ltr" | "rtl";
  multiline?: boolean;
}) {
  const props = { value: value ?? "", dir, onChange: (e: { target: { value: string } }) => onChange(e.target.value) };
  return (
    <div className="space-y-1.5">
      <Label>{label}</Label>
      {multiline ? <Textarea rows={2} {...props} /> : <Input {...props} />}
    </div>
  );
}
