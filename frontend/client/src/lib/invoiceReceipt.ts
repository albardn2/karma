/**
 * The printed invoice: its data shapes (as /invoice/<uuid>/receipt and
 * /invoice-template/ return them) and how its text is worded and formatted.
 *
 * The printed language is the TEMPLATE's, not the signed-in user's: an Arabic
 * invoice prints in Arabic even when an English-speaking admin previews it. So
 * these labels live here, apart from the UI translations.
 *
 * The Expo app prints with this same module (expo_app/utils/invoiceReceipt.ts),
 * so it must stay free of web-only imports, and a change here reaches drivers'
 * phones only with the next app store build.
 */

export type PaperWidth = 58 | 80;
export type InvoiceLanguage = "ar" | "en" | "both";

export interface InvoiceTemplate {
  uuid: string | null;
  name: string;
  is_default: boolean;
  paper_width_mm: PaperWidth;
  language: InvoiceLanguage;
  company_name: string | null;
  company_name_ar: string | null;
  address: string | null;
  address_ar: string | null;
  phone: string | null;
  tax_id: string | null;
  commercial_register: string | null;
  industrial_register: string | null;
  industrial_decision: string | null;
  footer_text: string | null;
  footer_text_ar: string | null;
  show_customer: boolean;
  show_due_date: boolean;
  show_amount_due: boolean;
  show_notes: boolean;
  show_signature: boolean;
  print_merchant_copy: boolean;
  printable_dots: number;
}

export type InvoiceTemplateFields = Omit<InvoiceTemplate, "uuid" | "printable_dots">;

export interface InvoiceTemplatePage {
  invoice_templates: InvoiceTemplate[];
  total_count: number;
}

export interface InvoiceReceiptLine {
  material_name: string;
  quantity: number;
  unit: string;
  price_per_unit: number;
  total_price: number;
}

export interface InvoiceReceipt {
  template: InvoiceTemplate;
  language: InvoiceLanguage;
  invoice_uuid: string;
  invoice_number: number;
  created_at: string;
  currency: string;
  customer_name: string | null;
  due_date: string | null;
  notes: string | null;
  lines: InvoiceReceiptLine[];
  total_amount: number;
  total_adjusted_amount: number;
  amount_paid: number | null;
  amount_due: number | null;
}

/** Printable width in dots at 203 dpi; the receipt is laid out at exactly this. */
export const PRINTABLE_DOTS: Record<PaperWidth, number> = { 58: 384, 80: 576 };

const LABELS = {
  invoice: { en: "Invoice", ar: "فاتورة" },
  date: { en: "Date", ar: "التاريخ" },
  customer: { en: "Customer", ar: "العميل" },
  dueDate: { en: "Due", ar: "الاستحقاق" },
  phone: { en: "Tel", ar: "هاتف" },
  taxId: { en: "Tax No.", ar: "الرقم الضريبي" },
  commercialRegister: { en: "Commercial Reg.", ar: "سجل تجاري" },
  industrialRegister: { en: "Industrial Reg.", ar: "سجل صناعي" },
  industrialDecision: { en: "Industrial Decision", ar: "قرار صناعي" },
  item: { en: "Item", ar: "المادة" },
  qty: { en: "Qty", ar: "الكمية" },
  price: { en: "Price", ar: "السعر" },
  lineTotal: { en: "Total", ar: "المجموع" },
  total: { en: "TOTAL", ar: "الإجمالي" },
  adjusted: { en: "After notes", ar: "بعد الإشعارات" },
  paid: { en: "Paid", ar: "المدفوع" },
  due: { en: "Due", ar: "المتبقي" },
  notes: { en: "Notes", ar: "ملاحظات" },
  signature: { en: "Signature", ar: "التوقيع" },
  original: { en: "Original", ar: "النسخة الأصلية" },
  merchant: { en: "Merchant copy", ar: "نسخة التاجر" },
} as const;

export type ReceiptLabel = keyof typeof LABELS;

const UNITS: Record<string, { en: string; ar: string }> = {
  pcs: { en: "pcs", ar: "قطعة" },
  kg: { en: "kg", ar: "كغ" },
  liters: { en: "L", ar: "لتر" },
  meters: { en: "m", ar: "متر" },
};

/** Which copy a printout is, when the template prints more than one. */
export type ReceiptCopy = "original" | "merchant";

/**
 * The copies one print run produces, in order: the customer's original then the
 * merchant's copy, or a single unlabelled invoice.
 */
export function receiptCopies(template: Pick<InvoiceTemplate, "print_merchant_copy">): (ReceiptCopy | null)[] {
  return template.print_merchant_copy ? ["original", "merchant"] : [null];
}

/** "Total", "المجموع", or for a bilingual invoice "المجموع / Total". */
export function receiptLabel(key: ReceiptLabel, language: InvoiceLanguage): string {
  const { en, ar } = LABELS[key];
  if (language === "en") return en;
  if (language === "ar") return ar;
  return `${ar} / ${en}`;
}

export function receiptUnit(unit: string, language: InvoiceLanguage): string {
  const names = UNITS[unit];
  if (!names) return unit;
  return language === "en" ? names.en : names.ar;
}

/** Arabic and bilingual invoices read right to left. */
export function receiptDirection(language: InvoiceLanguage): "rtl" | "ltr" {
  return language === "en" ? "ltr" : "rtl";
}

/** The header and footer lines in the template's language, both for a bilingual one. */
export function localizedLines(
  english: string | null,
  arabic: string | null,
  language: InvoiceLanguage,
): string[] {
  const picked =
    language === "en" ? [english] : language === "ar" ? [arabic ?? english] : [arabic, english];
  return picked.filter((line): line is string => !!line && line.trim().length > 0);
}

// SYP has no minor unit in use, so it prints whole; everything else with cents.
const WHOLE_CURRENCIES = new Set(["SYP"]);

/** Western digits on purpose: they print legibly on a 203 dpi head in any language. */
export function receiptMoney(amount: number, currency: string): string {
  const digits = WHOLE_CURRENCIES.has(currency) ? 0 : 2;
  return amount.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function receiptQuantity(quantity: number): string {
  return Number.isInteger(quantity) ? String(quantity) : quantity.toFixed(2).replace(/0+$/, "");
}

/** yyyy-mm-dd from an ISO timestamp, without a timezone moving the day. */
export function receiptDate(iso: string): string {
  return iso.slice(0, 10);
}

export const RECEIPT_UNITS = Object.keys(UNITS);
export const RECEIPT_CURRENCIES = ["USD", "SYP"] as const;
export type ReceiptCurrency = (typeof RECEIPT_CURRENCIES)[number];

/** One line of a test invoice, as typed into the form: numbers stay text until previewed. */
export interface TestInvoiceLine {
  material_name: string;
  quantity: string;
  unit: string;
  price_per_unit: string;
}

/** An invoice typed in by hand to try a template on before printing real ones. */
export interface TestInvoice {
  currency: ReceiptCurrency;
  customer_name: string;
  due_date: string;
  notes: string;
  amount_paid: string;
  lines: TestInvoiceLine[];
}

export function emptyTestInvoiceLine(): TestInvoiceLine {
  return { material_name: "", quantity: "", unit: "pcs", price_per_unit: "" };
}

export function emptyTestInvoice(): TestInvoice {
  return {
    currency: "USD",
    customer_name: "",
    due_date: "",
    notes: "",
    amount_paid: "",
    lines: [emptyTestInvoiceLine()],
  };
}

function amount(text: string): number {
  const value = Number(text);
  return Number.isFinite(value) ? value : 0;
}

function isBlankLine(line: TestInvoiceLine): boolean {
  return !line.material_name.trim() && !line.quantity.trim() && !line.price_per_unit.trim();
}

/** The test invoice as the printer would get it, with the template's switches applied. */
export function testReceipt(template: InvoiceTemplate, invoice: TestInvoice): InvoiceReceipt {
  const lines: InvoiceReceiptLine[] = invoice.lines
    .filter((line) => !isBlankLine(line))
    .map((line) => {
      const quantity = amount(line.quantity);
      const price = amount(line.price_per_unit);
      return {
        material_name: line.material_name.trim(),
        quantity,
        unit: line.unit,
        price_per_unit: price,
        total_price: quantity * price,
      };
    });
  const total = lines.reduce((sum, line) => sum + line.total_price, 0);
  const paid = amount(invoice.amount_paid);
  const optional = (shown: boolean, text: string) => (shown && text.trim() ? text.trim() : null);
  return {
    template,
    language: template.language,
    invoice_uuid: "test",
    invoice_number: 1,
    // today on the local calendar: yyyy-mm-dd, the only part a receipt prints
    created_at: new Date().toLocaleDateString("en-CA"),
    currency: invoice.currency,
    customer_name: optional(template.show_customer, invoice.customer_name),
    due_date: optional(template.show_due_date, invoice.due_date),
    notes: optional(template.show_notes, invoice.notes),
    lines,
    total_amount: total,
    total_adjusted_amount: total,
    amount_paid: template.show_amount_due ? paid : null,
    amount_due: template.show_amount_due ? total - paid : null,
  };
}
