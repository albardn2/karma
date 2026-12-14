import { Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useLanguage } from "@/contexts/LanguageContext";
import {
  emptyTestInvoiceLine,
  type InvoiceTemplateFields,
  RECEIPT_CURRENCIES,
  RECEIPT_UNITS,
  type ReceiptCurrency,
  receiptUnit,
  type TestInvoice,
  type TestInvoiceLine,
} from "@/lib/invoiceReceipt";

interface Props {
  invoice: TestInvoice;
  onChange: (invoice: TestInvoice) => void;
  /** which optional parts the template prints, so only those are asked for */
  template: Pick<InvoiceTemplateFields, "show_customer" | "show_due_date" | "show_amount_due" | "show_notes">;
}

/** An invoice typed in by hand, previewed with the template being edited. Never saved. */
export function TestInvoiceForm({ invoice, onChange, template }: Props) {
  const { t, lang } = useLanguage();
  const set = <K extends keyof TestInvoice>(key: K, value: TestInvoice[K]) =>
    onChange({ ...invoice, [key]: value });
  const setLine = (index: number, patch: Partial<TestInvoiceLine>) =>
    set(
      "lines",
      invoice.lines.map((line, i) => (i === index ? { ...line, ...patch } : line)),
    );
  const removeLine = (index: number) =>
    set(
      "lines",
      invoice.lines.filter((_, i) => i !== index),
    );

  return (
    <div className="space-y-3 rounded-md border p-3" data-testid="test-invoice-form">
      <div>
        <p className="text-sm font-medium">{t("invoiceTemplates.test.title")}</p>
        <p className="text-xs text-gray-500">{t("invoiceTemplates.test.hint")}</p>
      </div>

      <div className="grid grid-cols-2 gap-2">
        <div className="space-y-1">
          <Label className="text-xs">{t("invoiceTemplates.test.currency")}</Label>
          <Select value={invoice.currency} onValueChange={(v) => set("currency", v as ReceiptCurrency)}>
            <SelectTrigger className="h-8">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {RECEIPT_CURRENCIES.map((currency) => (
                <SelectItem key={currency} value={currency}>
                  {currency}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        {template.show_customer && (
          <SmallField label={t("invoiceTemplates.test.customer")} value={invoice.customer_name} onChange={(v) => set("customer_name", v)} testId="test-invoice-customer" />
        )}
        {template.show_due_date && (
          <SmallField label={t("invoiceTemplates.test.dueDate")} value={invoice.due_date} onChange={(v) => set("due_date", v)} type="date" />
        )}
        {template.show_amount_due && (
          <SmallField label={t("invoiceTemplates.test.amountPaid")} value={invoice.amount_paid} onChange={(v) => set("amount_paid", v)} numeric testId="test-invoice-paid" />
        )}
        {template.show_notes && (
          <div className="col-span-2">
            <SmallField label={t("invoiceTemplates.test.notes")} value={invoice.notes} onChange={(v) => set("notes", v)} />
          </div>
        )}
      </div>

      <div className="space-y-2">
        <Label className="text-xs">{t("invoiceTemplates.test.items")}</Label>
        {invoice.lines.map((line, index) => (
          <div key={index} className="space-y-1.5 rounded border bg-gray-50 p-2" data-testid={`test-invoice-line-${index}`}>
            <div className="flex gap-1.5">
              <Input
                className="h-8"
                dir="auto"
                placeholder={t("invoiceTemplates.test.itemName")}
                value={line.material_name}
                onChange={(e) => setLine(index, { material_name: e.target.value })}
              />
              <Button
                type="button"
                variant="ghost"
                size="icon"
                className="h-8 w-8 shrink-0"
                aria-label={t("invoiceTemplates.test.removeItem")}
                onClick={() => removeLine(index)}
              >
                <Trash2 className="h-4 w-4" />
              </Button>
            </div>
            <div className="grid grid-cols-3 gap-1.5">
              <Input
                className="h-8"
                inputMode="decimal"
                dir="ltr"
                placeholder={t("invoiceTemplates.test.quantity")}
                value={line.quantity}
                onChange={(e) => setLine(index, { quantity: e.target.value })}
              />
              <Select value={line.unit} onValueChange={(v) => setLine(index, { unit: v })}>
                <SelectTrigger className="h-8">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {RECEIPT_UNITS.map((unit) => (
                    <SelectItem key={unit} value={unit}>
                      {receiptUnit(unit, lang === "ar" ? "ar" : "en")}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Input
                className="h-8"
                inputMode="decimal"
                dir="ltr"
                placeholder={t("invoiceTemplates.test.price")}
                value={line.price_per_unit}
                onChange={(e) => setLine(index, { price_per_unit: e.target.value })}
              />
            </div>
          </div>
        ))}
        <Button
          type="button"
          variant="outline"
          size="sm"
          data-testid="test-invoice-add-line"
          onClick={() => set("lines", [...invoice.lines, emptyTestInvoiceLine()])}
        >
          <Plus className="h-4 w-4 me-1" />
          {t("invoiceTemplates.test.addItem")}
        </Button>
      </div>
    </div>
  );
}

function SmallField({
  label,
  value,
  onChange,
  type = "text",
  numeric = false,
  testId,
}: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  type?: "text" | "date";
  numeric?: boolean;
  testId?: string;
}) {
  return (
    <div className="space-y-1">
      <Label className="text-xs">{label}</Label>
      <Input
        className="h-8"
        type={type}
        dir="auto"
        inputMode={numeric ? "decimal" : undefined}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        data-testid={testId}
      />
    </div>
  );
}
