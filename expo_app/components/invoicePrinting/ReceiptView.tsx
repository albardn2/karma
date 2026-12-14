import React, { forwardRef } from 'react';
import { StyleSheet, Text, View, type TextStyle } from 'react-native';
import {
  type InvoiceReceipt,
  localizedLines,
  receiptDate,
  receiptDirection,
  receiptLabel,
  receiptMoney,
  receiptQuantity,
  receiptUnit,
  type ReceiptCopy,
  type ReceiptLabel,
} from '@/utils/invoiceReceipt';

// Sized for the print head, as on the web preview: a 24-dot glyph is about
// 3 mm tall at 203 dpi, the smallest that stays legible on thermal paper.
const FONT_DOTS = { 58: 22, 80: 24 } as const;
const PADDING_DOTS = 8;

// First-strong isolates: a number keeps its own direction inside an Arabic line.
const isolate = (text: string) => `\u2068${text}\u2069`;

// Android sets a paragraph's direction, and so its alignment, from its first
// strong character and ignores writingDirection: a leading mark makes a line
// that starts with a name in the other language still start on the invoice's side.
const DIRECTION_MARK = { rtl: '\u200F', ltr: '\u200E' } as const;

interface Props {
  receipt: InvoiceReceipt;
  /** screen points per printer dot: 1 / PixelRatio.get() draws one pixel per dot */
  dot: number;
  /** which copy this is, when the template prints more than one */
  copy: ReceiptCopy | null;
}

/**
 * One printed invoice, black on white, laid out at the printer's width in dots.
 * The same drawing is shown on screen and snapshotted for the printer.
 */
export const ReceiptView = forwardRef<View, Props>(function ReceiptView({ receipt, dot, copy }, ref) {
  const { template, language } = receipt;
  const direction = receiptDirection(language);
  const fontSize = FONT_DOTS[template.paper_width_mm] * dot;
  const text: TextStyle = {
    color: '#000',
    fontSize,
    lineHeight: fontSize * 1.3,
    writingDirection: direction,
  };
  const bold: TextStyle = { ...text, fontWeight: '700' };
  const label = (key: ReceiptLabel) => receiptLabel(key, language);
  const money = (amount: number) => isolate(receiptMoney(amount, receipt.currency));

  const identifiers: [ReceiptLabel, string | null][] = [
    ['phone', template.phone],
    ['taxId', template.tax_id],
    ['commercialRegister', template.commercial_register],
    ['industrialRegister', template.industrial_register],
    ['industrialDecision', template.industrial_decision],
  ];
  const footer = localizedLines(template.footer_text, template.footer_text_ar, language);

  // A dashed border only draws reliably on all four sides, so the rule is the
  // top edge of a dashed box with the rest clipped away.
  const rule = (
    <View style={{ height: 2 * dot, marginVertical: 6 * dot, overflow: 'hidden' }}>
      <View style={[styles.dashes, { height: 6 * dot, borderWidth: 2 * dot }]} />
    </View>
  );
  const row = (left: string, right: string, strong = false) => (
    <View style={styles.row}>
      <Text style={[strong ? bold : text, styles.rowLabel]}>{left}</Text>
      <Text style={[strong ? bold : text, styles.rowValue]}>{right}</Text>
    </View>
  );

  return (
    <View
      ref={ref}
      collapsable={false}
      style={[
        styles.paper,
        { direction, width: template.printable_dots * dot, padding: PADDING_DOTS * dot },
      ]}
    >
      {copy && (
        <View style={[styles.copyBox, { borderWidth: 2 * dot, marginBottom: 6 * dot }]}>
          <Text style={[bold, styles.centreText]}>{label(copy)}</Text>
        </View>
      )}
      <View style={styles.centred}>
        {localizedLines(template.company_name, template.company_name_ar, language).map((line, i) => (
          <Text key={`name-${i}`} style={[bold, styles.centreText, { fontSize: fontSize * 1.15, lineHeight: fontSize * 1.5 }]}>
            {line}
          </Text>
        ))}
        {localizedLines(template.address, template.address_ar, language).map((line, i) => (
          <Text key={`address-${i}`} style={[text, styles.centreText]}>
            {line}
          </Text>
        ))}
        {identifiers.map(([key, value]) =>
          value?.trim() ? (
            <Text key={key} style={[text, styles.centreText]}>
              {`${label(key)}: ${isolate(value)}`}
            </Text>
          ) : null,
        )}
      </View>

      {rule}
      {row(label('invoice'), isolate(`#${receipt.invoice_number}`), true)}
      {row(label('date'), isolate(receiptDate(receipt.created_at)))}
      {!!receipt.customer_name && row(label('customer'), isolate(receipt.customer_name))}
      {!!receipt.due_date && row(label('dueDate'), isolate(receiptDate(receipt.due_date)))}

      {rule}
      {receipt.lines.map((line, i) => (
        <View key={i} style={{ marginBottom: 4 * dot }}>
          <Text style={[bold, styles.startText]}>
            {`${DIRECTION_MARK[direction]}${isolate(line.material_name)}`}
          </Text>
          {row(
            `${isolate(receiptQuantity(line.quantity))} ${receiptUnit(line.unit, language)} × ${money(line.price_per_unit)}`,
            money(line.total_price),
          )}
        </View>
      ))}

      {rule}
      {row(`${label('total')} (${receipt.currency})`, money(receipt.total_amount), true)}
      {receipt.total_adjusted_amount !== receipt.total_amount &&
        row(label('adjusted'), money(receipt.total_adjusted_amount))}
      {receipt.amount_paid !== null && row(label('paid'), money(receipt.amount_paid))}
      {receipt.amount_due !== null && row(label('due'), money(receipt.amount_due), true)}

      {!!receipt.notes && (
        <>
          {rule}
          <Text style={[text, styles.startText]}>{`${label('notes')}: ${isolate(receipt.notes)}`}</Text>
        </>
      )}

      {template.show_signature && (
        <>
          {rule}
          <Text style={[text, styles.startText]}>{`${label('signature')}:`}</Text>
          {/* room to sign by hand, closed by a line to sign on */}
          <View style={{ height: fontSize * 3, borderBottomWidth: 2 * dot, borderColor: '#000' }} />
        </>
      )}

      {footer.length > 0 && (
        <>
          {rule}
          {footer.map((line, i) => (
            <Text key={i} style={[text, styles.centreText]}>
              {line}
            </Text>
          ))}
        </>
      )}
    </View>
  );
});

const styles = StyleSheet.create({
  paper: { backgroundColor: '#fff' },
  centred: { alignItems: 'center' },
  copyBox: { borderColor: '#000' },
  centreText: { textAlign: 'center' },
  startText: { alignSelf: 'flex-start' },
  dashes: { borderColor: '#000', borderStyle: 'dashed' },
  row: { flexDirection: 'row', justifyContent: 'space-between', gap: 8 },
  rowLabel: { flexShrink: 1 },
  rowValue: { flexShrink: 0 },
});
