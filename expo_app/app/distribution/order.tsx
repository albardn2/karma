import React, { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  ScrollView,
  StyleSheet,
  Switch,
  TextInput,
  TouchableOpacity,
  View,
} from 'react-native';
import { ThemedText } from '@/components/ThemedText';
import { ThemedView } from '@/components/ThemedView';
import { Stack, useLocalSearchParams, useRouter } from 'expo-router';
import { NativeHeader } from '@/components/layout/NativeHeader';
import { BottomSheetModal } from '@/components/BottomSheetModal';
import { KEYBOARD_DONE_BAR_ID } from '@/components/KeyboardDoneBar';
import { apiCall, apiErrorText, newIdempotencyKey } from '@/utils/api';
import { useLanguage } from '@/contexts/LanguageContext';
import { useHasEndpoint } from '@/hooks/useModuleAccess';
import { formatMonthDayTime, parseTs } from '@/utils/date';

// money is DOUBLE PRECISION end to end; never render or send the raw float
const round2 = (n: number) => Math.round(Number(n) * 100) / 100;

export default function OrderActionsScreen() {
  const { t, te } = useLanguage();
  const router = useRouter();
  const { orderUuid, tripStopUuid, invoiceUuid } = useLocalSearchParams<{
    orderUuid?: string;
    tripStopUuid?: string;
    invoiceUuid?: string;
  }>();

  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  // which unfulfilled lines this submit will fulfil — all of them by default, so
  // the common case is still one tap; unticking is for the part-delivery
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [doFulfill, setDoFulfill] = useState(true);
  const [doPay, setDoPay] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  // shown for a beat on success, then the screen pops back to the stop
  const [savedBanner, setSavedBanner] = useState<string | null>(null);
  const backTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => () => {
    if (backTimer.current) clearTimeout(backTimer.current);
  }, []);

  // One key per write, kept until that write succeeds: a retry after a lost
  // response then replays the first result instead of fulfilling or paying twice.
  const fulfilKey = useRef<string | null>(null);
  const payKey = useRef<string | null>(null);

  // quiet: refresh in place after a failed submit, so what is shown matches what
  // the server now holds (items a half-done submit already delivered stop being
  // offered) without blanking the screen
  const load = async (quiet = false) => {
    if (!quiet) setLoading(true);
    setFailed(false);
    const res = await apiCall<any>(`/customer-order/with-items-and-invoice/${orderUuid}`);
    if (quiet && !res.data) return;
    setData(res.data || null);
    if (!res.data) setFailed(true);
    const its = (res.data?.customer_order?.customer_order_items || []) as any[];
    setPicked(new Set(its.filter((i) => !i.is_deleted && !i.is_fulfilled).map((i) => i.uuid)));
    setLoading(false);
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orderUuid]);

  const order = data?.customer_order;
  // a specific invoice when the caller named one (per-invoice payment from the
  // order detail); the first otherwise, as before
  const invoice = invoiceUuid
    ? (data?.invoices || []).find((i: any) => i.uuid === invoiceUuid) ?? data?.invoices?.[0]
    : data?.invoices?.[0];
  // the server returns lines in no fixed order, so sort them to keep each row in
  // place when the order reloads after an edit
  const items = (order?.customer_order_items || [])
    .filter((i: any) => !i.is_deleted)
    .sort(
      (a: any, b: any) =>
        String(a.created_at ?? '').localeCompare(String(b.created_at ?? '')) ||
        String(a.uuid).localeCompare(String(b.uuid)),
    );

  // Each line edit needs the caller's update grant and an order payment state that
  // allows it, as on the order detail screen. Price: "unpaid" or "single_payment".
  // Quantity: "unpaid" only, since on a fulfilled line it also moves stock.
  // Prices live on the INVOICE lines, so map each order item to its invoice line here.
  const priceEditState: string | undefined = data?.price_edit_state;
  const canUpdatePrice = useHasEndpoint('invoice_item', 'update');
  const canUpdateQuantity = useHasEndpoint('customer_order_item', 'update');
  const canEditPrice =
    canUpdatePrice && (priceEditState === 'unpaid' || priceEditState === 'single_payment');
  const canEditQuantity = canUpdateQuantity && priceEditState === 'unpaid';
  const invoiceItemFor = (orderItemUuid: string) => {
    for (const inv of data?.invoices || []) {
      if (inv.is_deleted) continue;
      const hit = (inv.invoice_items || []).find(
        (li: any) => !li.is_deleted && li.customer_order_item_uuid === orderItemUuid,
      );
      if (hit) return hit;
    }
    return null;
  };
  const [priceItem, setPriceItem] = useState<any>(null);
  const [priceDraft, setPriceDraft] = useState('');
  const [priceSaving, setPriceSaving] = useState(false);

  const savePrice = async () => {
    if (!priceItem) return;
    const price = parseFloat(priceDraft);
    if (isNaN(price) || price < 0) return;
    setPriceSaving(true);
    const res = await apiCall(`/invoice-item/${priceItem.uuid}/price`, {
      method: 'PUT',
      body: JSON.stringify({ price_per_unit: price }),
    });
    setPriceSaving(false);
    if (res.status === 200) {
      setPriceItem(null);
      load(true);
    } else {
      Alert.alert(t('customerOrders.editPrice'), apiErrorText(res.error, t('form.tryAgain')));
    }
  };

  const [quantityItem, setQuantityItem] = useState<any>(null);
  const [quantityDraft, setQuantityDraft] = useState('');
  const [quantitySaving, setQuantitySaving] = useState(false);

  const saveQuantity = async () => {
    if (!quantityItem) return;
    // whole units only: parseInt would quietly save "2.5" as 2
    const draft = quantityDraft.trim();
    if (!/^\d+$/.test(draft) || parseInt(draft, 10) <= 0) {
      Alert.alert(t('customerOrders.editQuantity'), t('customerOrders.quantityWholeNumber'));
      return;
    }
    setQuantitySaving(true);
    const res = await apiCall(`/customer-order-item/${quantityItem.uuid}/quantity`, {
      method: 'PUT',
      body: JSON.stringify({ quantity: parseInt(draft, 10) }),
    });
    setQuantitySaving(false);
    if (res.status === 200) {
      setQuantityItem(null);
      load(true);
    } else {
      Alert.alert(t('customerOrders.editQuantity'), apiErrorText(res.error, t('form.tryAgain')));
    }
  };
  const unfulfilled = items.filter((i: any) => !i.is_fulfilled);
  const amountDue = invoice?.net_amount_due ?? order?.net_amount_due ?? 0;
  const currency = order?.currency || '';
  const pickedCount = unfulfilled.filter((i: any) => picked.has(i.uuid)).length;
  const canFulfill = pickedCount > 0;
  // matches the backend's MONEY_TOLERANCE: a balance it already treats as
  // settled must not offer a payment the guard would refuse
  const canPay = amountDue > 0.005;

  // How much of the balance is being collected. Kept as a string so the field
  // can be cleared while typing, and seeded with the whole balance so the common
  // case is unchanged: leave it alone and Submit settles the order. Re-seeded
  // whenever the balance changes, so after one instalment the field offers the
  // NEW remainder rather than the amount already taken.
  // The balance to the cent. Everything downstream uses this one value, because
  // mixing the rounded and unrounded bases made the field reject its own prefill:
  // a 1.045 balance seeds 1.05, while 1.045 + 0.005 is 1.0499999999999998 in
  // float, so 1.05 <= that is false.
  const dueRounded = round2(amountDue);

  const [payAmount, setPayAmount] = useState('');
  useEffect(() => {
    if (canPay) setPayAmount(String(dueRounded));
  }, [dueRounded, canPay]);

  const payNumber = Number(payAmount);
  const payAmountValid =
    payAmount.trim() !== '' &&
    Number.isFinite(payNumber) &&
    payNumber > 0 &&
    // no slack needed now that the ceiling and the prefill are the same rounded
    // number; anything above it is an overpayment the backend would refuse
    payNumber <= dueRounded;
  const remainingAfter = payAmountValid ? round2(dueRounded - payNumber) : null;

  const submit = async () => {
    if (!(doFulfill && canFulfill) && !(doPay && canPay && payAmountValid)) return;
    setSubmitting(true);
    let fulfilled = false;
    try {
      if (doFulfill && canFulfill) {
        fulfilKey.current ??= newIdempotencyKey();
        const r = await apiCall('/customer-order-item/fulfill-items', {
          method: 'POST',
          idempotencyKey: fulfilKey.current,
          body: JSON.stringify({
            items: unfulfilled
              .filter((i: any) => picked.has(i.uuid))
              .map((i: any) => ({ customer_order_item_uuid: i.uuid })),
            trip_stop_uuid: tripStopUuid || null,
          }),
        });
        if (r.status !== 200 && r.status !== 201)
          throw new Error(apiErrorText(r.error, t('order.failedToFulfill')));
        fulfilled = true;
        fulfilKey.current = null;
      }
      if (doPay && canPay && payAmountValid) {
        payKey.current ??= newIdempotencyKey();
        const r = await apiCall('/payment/', {
          method: 'POST',
          idempotencyKey: payKey.current,
          body: JSON.stringify({
            invoice_uuid: invoice.uuid,
            financial_account_uuid: null,
            // the full balance by default, or less for a part payment. Rounded to
            // the cent so a float tail cannot be read as an overpayment.
            amount: round2(payNumber),
            currency,
            payment_method: 'cash',
            trip_stop_uuid: tripStopUuid || null,
          }),
        });
        if (r.status !== 200 && r.status !== 201)
          throw new Error(apiErrorText(r.error, t('order.failedToRecordPayment')));
        payKey.current = null;
      }
      // Confirm what happened, then get out of the way. Whether the payment
      // settled the order or only part of it, the next step is back at the stop —
      // and lingering on a now-stale balance invites paying twice.
      const paid = doPay && canPay && payAmountValid;
      setSavedBanner(
        paid
          ? `${t('order.paymentRecorded')} · ${round2(payNumber)} ${te(currency)}`
          : t('order.orderUpdated')
      );
      backTimer.current = setTimeout(() => {
        if (router.canGoBack()) router.back();
        else router.replace('/distribution');
      }, 1100);
    } catch (e: any) {
      const reason = e?.message || t('order.couldNotUpdateOrder');
      // the delivery went through and only the payment failed: say so, so the
      // driver records the cash instead of walking away from a delivered order
      Alert.alert(t('order.error'), fulfilled ? t('order.deliveredPaymentFailed', { reason }) : reason);
      await load(true);
    } finally {
      setSubmitting(false);
    }
  };

  const nothingSelected =
    !(doFulfill && canFulfill) && !(doPay && canPay && payAmountValid);
  // Asking to record a payment with an unusable amount must not quietly do the
  // OTHER half of the job — fulfilling the items, recording no cash, and still
  // showing a success banner.
  const payBlocked = doPay && canPay && !payAmountValid;

  const fmtDate = (s?: string) => {
    if (!s) return '';
    const d = parseTs(s);
    return isNaN(d.getTime()) ? s : formatMonthDayTime(d);
  };

  return (
    <ThemedView style={styles.container}>
      <Stack.Screen options={{ headerShown: false }} />
      <NativeHeader
        title={t('order.title')}
        onBack={() => (router.canGoBack() ? router.back() : router.replace('/distribution'))}
      />

      {loading ? (
        <View style={styles.centered}><ActivityIndicator size="large" color="#5469D4" /></View>
      ) : failed || !order ? (
        <View style={styles.centered}>
          <ThemedText style={styles.loadFailed} testID="order-load-failed">
            {t('order.loadFailed')}
          </ThemedText>
        </View>
      ) : (
        <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
          {/* header */}
          <View style={styles.headerRow}>
            <ThemedText style={styles.date}>{fmtDate(order.created_at)}</ThemedText>
            <View style={styles.badges}>
              <View style={[styles.badge, order.is_paid ? styles.badgeGreen : styles.badgeRed]}>
                <ThemedText style={styles.badgeText}>{order.is_paid ? t('order.paid') : t('order.unpaid')}</ThemedText>
              </View>
              <View style={[styles.badge, order.is_fulfilled ? styles.badgeGreen : styles.badgeGray]}>
                <ThemedText style={styles.badgeText}>{order.is_fulfilled ? t('order.fulfilled') : t('order.unfulfilled')}</ThemedText>
              </View>
            </View>
          </View>

          {/* items */}
          <View style={styles.itemsBox}>
            {priceEditState === 'single_payment' && (
              <ThemedText style={styles.priceNote}>
                {t('customerOrders.priceEditPaymentNote')}
              </ThemedText>
            )}
            {items.map((i: any) => {
              // the price lives on the matching INVOICE line, the quantity on the order line
              const li = invoiceItemFor(i.uuid);
              const showPrice = canEditPrice && !!li;
              const editRow = (showPrice || canEditQuantity) && (
                <View style={styles.editRow}>
                  {showPrice && (
                    <TouchableOpacity
                      onPress={() => {
                        setPriceDraft(String(li.price_per_unit ?? ''));
                        setPriceItem(li);
                      }}
                      hitSlop={8}
                      testID={`edit-price-${li.uuid}`}
                    >
                      <ThemedText style={styles.editPriceText}>
                        {round2(li.price_per_unit ?? 0)} {te(currency)} · {t('customerOrders.editPrice')}
                      </ThemedText>
                    </TouchableOpacity>
                  )}
                  {canEditQuantity && (
                    <TouchableOpacity
                      onPress={() => {
                        setQuantityDraft(String(i.quantity ?? ''));
                        setQuantityItem(i);
                      }}
                      hitSlop={8}
                      testID={`edit-quantity-${i.uuid}`}
                    >
                      <ThemedText style={styles.editPriceText}>
                        {t('customerOrders.editQuantity')}
                      </ThemedText>
                    </TouchableOpacity>
                  )}
                </View>
              );
              return i.is_fulfilled ? (
                <View key={i.uuid}>
                  <View style={styles.itemRow}>
                    <ThemedText style={styles.itemName}>{i.material_name} × {i.quantity} {i.unit || ''}</ThemedText>
                    <ThemedText style={[styles.itemTag, styles.tagGreen]}>
                      {t('order.itemFulfilled')}
                    </ThemedText>
                  </View>
                  {editRow}
                </View>
              ) : (
                // tappable: untick a line to leave it undelivered this time. All
                // lines start ticked, so tapping nothing keeps the old behaviour.
                <View key={i.uuid}>
                  <TouchableOpacity
                    style={styles.itemRow}
                    onPress={() =>
                      setPicked((prev) => {
                        const next = new Set(prev);
                        if (next.has(i.uuid)) next.delete(i.uuid);
                        else next.add(i.uuid);
                        return next;
                      })
                    }
                    testID={`pick-item-${i.uuid}`}
                  >
                    <ThemedText style={styles.check}>{picked.has(i.uuid) ? '☑' : '☐'}</ThemedText>
                    <ThemedText style={styles.itemName}>{i.material_name} × {i.quantity} {i.unit || ''}</ThemedText>
                    <ThemedText style={[styles.itemTag, styles.tagGray]}>
                      {t('order.itemPending')}
                    </ThemedText>
                  </TouchableOpacity>
                  {editRow}
                </View>
              );
            })}
          </View>

          {savedBanner && (
            <View style={styles.savedBanner} testID="order-saved-banner">
              <ThemedText style={styles.savedBannerText}>{savedBanner}</ThemedText>
            </View>
          )}

          {/* totals */}
          <View style={styles.totals}>
            <View style={styles.totalLine}><ThemedText style={styles.totalKey}>{t('order.total')}</ThemedText><ThemedText>{round2(invoice?.total_amount ?? order.total_adjusted_amount ?? 0)} {te(currency)}</ThemedText></View>
            <View style={styles.totalLine}><ThemedText style={styles.totalKey}>{t('order.totalPaid')}</ThemedText><ThemedText>{round2(invoice?.net_amount_paid ?? order.net_amount_paid ?? 0)} {te(currency)}</ThemedText></View>
            <View style={styles.totalLine}><ThemedText style={styles.totalKeyBold}>{t('order.due')}</ThemedText><ThemedText style={styles.totalKeyBold} testID="text-amount-due">{round2(amountDue)} {te(currency)}</ThemedText></View>
          </View>

          {invoice && (
            <TouchableOpacity
              style={styles.printBtn}
              onPress={() => router.push({ pathname: '/print-invoice/[uuid]', params: { uuid: invoice.uuid } })}
              testID="button-print-invoice"
            >
              <ThemedText style={styles.printBtnText}>{t('order.printInvoice')}</ThemedText>
            </TouchableOpacity>
          )}

          {/* actions */}
          {(canFulfill || canPay) ? (
            <View style={styles.actions}>
              {canFulfill && (
                <View style={styles.toggleRow}>
                  <ThemedText style={styles.toggleLabel}>{pickedCount > 1 ? t('order.markFulfilledMany', { count: pickedCount }) : t('order.markFulfilledOne', { count: pickedCount })}</ThemedText>
                  <Switch value={doFulfill} onValueChange={setDoFulfill} trackColor={{ true: '#5469D4' }} testID="toggle-fulfill" />
                </View>
              )}
              {canPay && (
                <View style={styles.toggleRow}>
                  <ThemedText style={styles.toggleLabel}>{t('order.recordPayment')}</ThemedText>
                  <Switch value={doPay} onValueChange={setDoPay} trackColor={{ true: '#5469D4' }} testID="toggle-pay" />
                </View>
              )}

              {/* how much of the balance is being taken — prefilled with all of
                  it, so settling the order is still one tap */}
              {canPay && doPay && (
                <View style={styles.payBlock}>
                  <View style={styles.payRow}>
                    <TextInput
                      style={styles.payInput}
                      value={payAmount}
                      onChangeText={setPayAmount}
                      keyboardType="decimal-pad"
                      selectTextOnFocus
                      accessibilityLabel={t('order.amountToPay')}
                      testID="input-pay-amount"
                    />
                    <ThemedText style={styles.payCurrency}>{te(currency)}</ThemedText>
                    <TouchableOpacity
                      style={styles.fullBtn}
                      onPress={() => setPayAmount(String(dueRounded))}
                      testID="button-pay-full"
                    >
                      <ThemedText style={styles.fullBtnText}>{t('order.payFullBalance')}</ThemedText>
                    </TouchableOpacity>
                  </View>
                  {!payAmountValid ? (
                    <ThemedText style={styles.payError} testID="text-pay-amount-error">
                      {t('order.payAmountInvalid', { amount: dueRounded, currency: te(currency) })}
                    </ThemedText>
                  ) : (
                    <ThemedText style={styles.payHint} testID="text-remaining-after">
                      {remainingAfter === 0
                        ? t('order.settlesOrder')
                        : t('order.remainingAfter', { amount: remainingAfter as number, currency: te(currency) })}
                    </ThemedText>
                  )}
                </View>
              )}
              <TouchableOpacity
                style={[styles.submit, (nothingSelected || payBlocked || submitting) && styles.submitDisabled]}
                onPress={submit}
                disabled={nothingSelected || payBlocked || submitting || !!savedBanner}
                testID="button-submit-order-actions"
              >
                {submitting ? <ActivityIndicator color="#fff" /> : <ThemedText style={styles.submitText}>{t('order.submit')}</ThemedText>}
              </TouchableOpacity>
            </View>
          ) : (
            <ThemedText style={styles.settled}>{t('order.fullySettled')}</ThemedText>
          )}
        </ScrollView>
      )}

      <BottomSheetModal
        visible={!!priceItem}
        onClose={() => setPriceItem(null)}
        busy={priceSaving}
        title={`${t('customerOrders.editPrice')}${priceItem?.material_name ? ` — ${priceItem.material_name}` : ''}`}
      >
        <TextInput
          style={styles.priceInput}
          value={priceDraft}
          onChangeText={setPriceDraft}
          keyboardType="decimal-pad"
          inputAccessoryViewID={KEYBOARD_DONE_BAR_ID}
          placeholder={t('customerOrders.newPricePerUnit')}
          placeholderTextColor="#9ca3af"
          autoFocus
          testID="order-price-input"
        />
        <View style={styles.modalRow}>
          <TouchableOpacity
            style={styles.modalCancel}
            onPress={() => setPriceItem(null)}
            disabled={priceSaving}
          >
            <ThemedText style={styles.modalCancelText}>{t('common.cancel')}</ThemedText>
          </TouchableOpacity>
          <TouchableOpacity
            style={[styles.modalSave, priceSaving && styles.modalSaveOff]}
            onPress={savePrice}
            disabled={priceSaving}
            testID="order-price-save"
          >
            <ThemedText style={styles.modalSaveText}>
              {priceSaving ? t('custdetail.saving') : t('form.save')}
            </ThemedText>
          </TouchableOpacity>
        </View>
      </BottomSheetModal>

      <BottomSheetModal
        visible={!!quantityItem}
        onClose={() => setQuantityItem(null)}
        busy={quantitySaving}
        title={`${t('customerOrders.editQuantity')}${quantityItem?.material_name ? ` — ${quantityItem.material_name}` : ''}`}
      >
        <TextInput
          style={styles.priceInput}
          value={quantityDraft}
          onChangeText={setQuantityDraft}
          keyboardType="number-pad"
          inputAccessoryViewID={KEYBOARD_DONE_BAR_ID}
          placeholder={t('customerOrders.newQuantity')}
          placeholderTextColor="#9ca3af"
          autoFocus
          testID="order-quantity-input"
        />
        <View style={styles.modalRow}>
          <TouchableOpacity
            style={styles.modalCancel}
            onPress={() => setQuantityItem(null)}
            disabled={quantitySaving}
          >
            <ThemedText style={styles.modalCancelText}>{t('common.cancel')}</ThemedText>
          </TouchableOpacity>
          <TouchableOpacity
            style={[styles.modalSave, quantitySaving && styles.modalSaveOff]}
            onPress={saveQuantity}
            disabled={quantitySaving}
            testID="order-quantity-save"
          >
            <ThemedText style={styles.modalSaveText}>
              {quantitySaving ? t('custdetail.saving') : t('form.save')}
            </ThemedText>
          </TouchableOpacity>
        </View>
      </BottomSheetModal>
    </ThemedView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  centered: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 24 },
  content: { padding: 16, paddingBottom: 40 },
  headerRow: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 14 },
  date: { fontSize: 13, opacity: 0.6 },
  badges: { flexDirection: 'row', gap: 8 },
  badge: { paddingHorizontal: 10, paddingVertical: 4, borderRadius: 12 },
  badgeGreen: { backgroundColor: '#D1FAE5' },
  badgeRed: { backgroundColor: '#FEE2E2' },
  badgeGray: { backgroundColor: '#E5E7EB' },
  badgeText: { fontSize: 12, fontWeight: '600', color: '#374151' },
  itemsBox: { borderWidth: 1, borderColor: 'rgba(0,0,0,0.1)', borderRadius: 10, marginBottom: 16 },
  itemRow: {
    flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center',
    paddingHorizontal: 12, paddingVertical: 10,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: 'rgba(0,0,0,0.08)',
  },
  itemName: { fontSize: 14, flex: 1, marginRight: 8 },
  check: { fontSize: 17, marginRight: 8, color: '#5469D4' },
  loadFailed: { fontSize: 14, opacity: 0.65, textAlign: 'center', lineHeight: 20 },
  itemTag: { fontSize: 11, fontWeight: '600', paddingHorizontal: 8, paddingVertical: 2, borderRadius: 8, overflow: 'hidden' },
  tagGreen: { backgroundColor: '#D1FAE5', color: '#047857' },
  tagGray: { backgroundColor: '#E5E7EB', color: '#4B5563' },
  priceNote: {
    fontSize: 11, color: '#B45309', lineHeight: 15,
    paddingHorizontal: 12, paddingTop: 8,
  },
  editRow: {
    flexDirection: 'row', gap: 16,
    paddingHorizontal: 12, paddingBottom: 8, marginTop: -4,
  },
  editPriceText: { fontSize: 12, fontWeight: '700', color: '#5469D4' },
  priceInput: {
    borderWidth: 1, borderColor: 'rgba(0,0,0,0.15)', borderRadius: 8,
    backgroundColor: '#fff', paddingHorizontal: 10, paddingVertical: 10,
    fontSize: 16, color: '#111827',
  },
  modalRow: { flexDirection: 'row', justifyContent: 'flex-end', gap: 10, marginTop: 12 },
  modalCancel: { paddingHorizontal: 14, paddingVertical: 10 },
  modalCancelText: { color: '#6b7280', fontWeight: '600' },
  modalSave: { backgroundColor: '#5469D4', borderRadius: 10, paddingHorizontal: 18, paddingVertical: 10 },
  modalSaveOff: { opacity: 0.6 },
  modalSaveText: { color: '#fff', fontWeight: '700' },
  // same green as the stop screen's completed banner, so success reads the same
  // way everywhere in the app
  savedBanner: { backgroundColor: '#D1FAE5', borderRadius: 12, paddingVertical: 14, alignItems: 'center', marginBottom: 14 },
  savedBannerText: { color: '#047857', fontSize: 15, fontWeight: '700' },
  totals: { marginBottom: 16 },
  printBtn: { borderWidth: 1, borderColor: '#5469D4', borderRadius: 10, paddingVertical: 12, alignItems: 'center', marginBottom: 16 },
  printBtnText: { color: '#5469D4', fontWeight: '600', fontSize: 15 },
  totalLine: { flexDirection: 'row', justifyContent: 'space-between', paddingVertical: 3 },
  totalKey: { opacity: 0.6 },
  totalKeyBold: { fontWeight: '700' },
  actions: { borderTopWidth: 1, borderTopColor: 'rgba(0,0,0,0.1)', paddingTop: 12 },
  toggleRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', paddingVertical: 8 },
  toggleLabel: { fontSize: 15 },
  payBlock: { paddingBottom: 4 },
  payRow: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  payInput: {
    borderWidth: 1, borderColor: '#D1D5DB', borderRadius: 10,
    paddingHorizontal: 12, paddingVertical: 10, fontSize: 16,
    minWidth: 120, color: '#111827', backgroundColor: '#fff',
  },
  payCurrency: { fontSize: 14, opacity: 0.6 },
  fullBtn: {
    borderWidth: 1, borderColor: '#5469D4', borderRadius: 10,
    paddingHorizontal: 12, paddingVertical: 9,
  },
  fullBtnText: { color: '#5469D4', fontSize: 13, fontWeight: '700' },
  payError: { fontSize: 12, color: '#DC2626', paddingTop: 6 },
  payHint: { fontSize: 12, opacity: 0.6, paddingTop: 6 },
  submit: { marginTop: 12, backgroundColor: '#5469D4', borderRadius: 12, paddingVertical: 15, alignItems: 'center' },
  submitDisabled: { opacity: 0.5 },
  submitText: { color: '#fff', fontSize: 16, fontWeight: '700' },
  settled: { textAlign: 'center', opacity: 0.6, paddingVertical: 16 },
});
