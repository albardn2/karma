import type { ReactNode } from "react";
import {
  type InvoiceReceipt,
  localizedLines,
  type ReceiptCopy,
  receiptDate,
  receiptDirection,
  receiptLabel,
  receiptMoney,
  receiptQuantity,
  receiptUnit,
  type ReceiptLabel,
} from "@/lib/invoiceReceipt";

// Sized for the print head, not the screen: a 203 dpi head prints a 24-dot
// glyph about 3 mm tall, the smallest that stays legible on thermal paper.
const FONT_PX = { 58: 22, 80: 24 } as const;

function Rule() {
  return <div className="my-2 border-t-2 border-dashed border-black" />;
}

function Row({ label, value, bold }: { label: ReactNode; value: ReactNode; bold?: boolean }) {
  return (
    <div className={`flex justify-between gap-3 ${bold ? "font-bold" : ""}`}>
      <span>{label}</span>
      <span className="whitespace-nowrap" dir="ltr">
        {value}
      </span>
    </div>
  );
}

/**
 * One printed invoice, drawn at the printer's exact width in dots, black on
 * white, so a template can be judged as it will come out of the printer.
 */
export function InvoiceReceiptPreview({
  receipt,
  copy,
}: {
  receipt: InvoiceReceipt;
  /** which copy this is, when the template prints more than one */
  copy: ReceiptCopy | null;
}) {
  const { template, language } = receipt;
  const label = (key: Parameters<typeof receiptLabel>[0]) => receiptLabel(key, language);
  const money = (amount: number) => receiptMoney(amount, receipt.currency);
  const header = [
    ...localizedLines(template.company_name, template.company_name_ar, language).map((text) => ({
      text,
      strong: true,
    })),
    ...localizedLines(template.address, template.address_ar, language).map((text) => ({
      text,
      strong: false,
    })),
  ];
  // phone, then the tax and registration numbers, each only when set
  const identifiers = (
    [
      ["phone", template.phone],
      ["taxId", template.tax_id],
      ["commercialRegister", template.commercial_register],
      ["industrialRegister", template.industrial_register],
      ["industrialDecision", template.industrial_decision],
    ] as const
  ).filter((entry): entry is readonly [ReceiptLabel, string] => !!entry[1]?.trim());
  const footer = localizedLines(template.footer_text, template.footer_text_ar, language);

  return (
    <div
      dir={receiptDirection(language)}
      data-testid="invoice-receipt-preview"
      className="bg-white text-black leading-snug shadow-md ring-1 ring-gray-200 px-2 py-4"
      style={{ width: template.printable_dots, fontSize: FONT_PX[template.paper_width_mm] }}
    >
      {copy && (
        <div className="mb-2 border-2 border-black py-0.5 text-center font-bold" data-testid={`receipt-copy-${copy}`}>
          {label(copy)}
        </div>
      )}
      <div className="text-center space-y-0.5">
        {header.map(({ text, strong }, i) => (
          <div key={i} className={strong ? "font-bold text-[1.15em]" : ""}>
            {text}
          </div>
        ))}
        {identifiers.map(([key, value]) => (
          <div key={key}>
            {label(key)}: <span dir="ltr">{value}</span>
          </div>
        ))}
      </div>

      <Rule />
      <Row label={label("invoice")} value={`#${receipt.invoice_number}`} bold />
      <Row label={label("date")} value={receiptDate(receipt.created_at)} />
      {receipt.customer_name && <Row label={label("customer")} value={<span dir="auto">{receipt.customer_name}</span>} />}
      {receipt.due_date && <Row label={label("dueDate")} value={receiptDate(receipt.due_date)} />}

      <Rule />
      {receipt.lines.map((line, i) => (
        <div key={i} className="mb-1.5">
          {/* starts on the invoice's side whatever the name's language; the
              isolate keeps the name's own word order */}
          <div className="font-semibold text-start" data-testid="receipt-line-name">
            <bdi>{line.material_name}</bdi>
          </div>
          <Row
            label={
              // numbers isolated, words in the invoice's direction: reads
              // "10 قطعة × 2.50" from the right, "10 pcs × 2.50" from the left
              <span>
                <bdi>{receiptQuantity(line.quantity)}</bdi> {receiptUnit(line.unit, language)} ×{" "}
                <bdi>{money(line.price_per_unit)}</bdi>
              </span>
            }
            value={money(line.total_price)}
          />
        </div>
      ))}

      <Rule />
      <Row
        label={`${label("total")} (${receipt.currency})`}
        value={money(receipt.total_amount)}
        bold
      />
      {receipt.total_adjusted_amount !== receipt.total_amount && (
        <Row label={label("adjusted")} value={money(receipt.total_adjusted_amount)} />
      )}
      {receipt.amount_paid !== null && <Row label={label("paid")} value={money(receipt.amount_paid)} />}
      {receipt.amount_due !== null && <Row label={label("due")} value={money(receipt.amount_due)} bold />}

      {receipt.notes && (
        <>
          <Rule />
          <div>
            {label("notes")}: <span dir="auto">{receipt.notes}</span>
          </div>
        </>
      )}

      {template.show_signature && (
        <>
          <Rule />
          <div>{label("signature")}:</div>
          {/* room to sign by hand, closed by a line to sign on */}
          <div className="h-[3em] border-b-2 border-black" data-testid="receipt-signature" />
        </>
      )}

      {footer.length > 0 && (
        <>
          <Rule />
          <div className="text-center space-y-0.5">
            {footer.map((text, i) => (
              <div key={i}>{text}</div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
