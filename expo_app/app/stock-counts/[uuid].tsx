import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Alert, RefreshControl, StyleSheet, TextInput, TouchableOpacity, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { CostCcy, CostCurrencyToggle } from '@/components/CostCurrencyToggle';
import { FilterChip } from '@/components/FilterChips';
import { KEYBOARD_DONE_BAR_ID } from '@/components/KeyboardDoneBar';
import { PlainScreen } from '@/components/PlainScreen';
import { ReasonSheet } from '@/components/ReasonSheet';
import { SheetButton } from '@/components/SheetButton';
import { StockCountHead, StockCountStatus } from '@/components/StockCountStatus';
import { ThemedText } from '@/components/ThemedText';
import { useLanguage } from '@/contexts/LanguageContext';
import { apiQueryKey, useApiQuery } from '@/hooks/useApiQuery';
import { useHasEndpoint } from '@/hooks/useModuleAccess';
import { usePullToRefresh } from '@/hooks/usePullToRefresh';
import { apiCall, apiErrorText, isOk } from '@/utils/api';
import { formatMonthDayTime, parseTs } from '@/utils/date';
import { formatAmount } from '@/utils/money';
import { queryClient } from '@/utils/queryClient';
import { countEdit, fmtQty, parseQty } from '@/utils/stock';

interface CountLine {
  uuid: string;
  material_uuid: string;
  material_name: string | null;
  sku: string | null;
  unit: string | null;
  counted_quantity: number | null;
  counted_at: string | null;
  is_skipped: boolean;
  also_in_warehouses: string[];
}

interface ReviewLine extends CountLine {
  vehicle_quantity: number | null;
  expected_quantity: number | null;
  difference: number | null;
  value: number | null;
  reason: string | null;
  entered_cost_per_unit: number | null;
  entered_currency: string | null;
  problems: string[];
  estimated_process_uuids: string[];
}

type Count = StockCountHead & { lines: CountLine[] };

interface Review extends StockCountHead {
  lines: ReviewLine[];
  cost_currency: string;
  total_value: number;
  uncosted_lines: number;
  can_post: boolean;
}

/**
 * One stock count: enter what is on the shelf, then review the differences and post.
 *
 * The count itself never shows the expected quantity, and the server does not send it:
 * someone who sees it tends to count until they reach it. Only people who may review
 * get the second tab.
 */
export default function StockCountScreen() {
  const { uuid } = useLocalSearchParams<{ uuid: string }>();
  const { t } = useLanguage();
  const canEnter = useHasEndpoint('stock_count', 'update');
  const canReview = useHasEndpoint('stock_count_posting', 'read');
  const [tab, setTab] = useState<'count' | 'review'>('count');
  const path = `/stock-count/${uuid}`;
  const query = useApiQuery<Count>(path);
  const refetch = useCallback(
    () => queryClient.refetchQueries({ queryKey: ['api'], type: 'active' }),
    [],
  );
  const { refreshing, onRefresh } = usePullToRefresh(refetch);
  const count = query.data;

  const cancel = () =>
    Alert.alert(t('stockCount.cancelTitle'), t('stockCount.cancelBody'), [
      { text: t('stockCount.goBack'), style: 'cancel' },
      {
        text: t('stockCount.cancel'),
        style: 'destructive',
        onPress: async () => {
          const res = await apiCall(`${path}/cancel`, { method: 'PUT' });
          if (!isOk(res.status)) Alert.alert(t('form.saveFailed'), apiErrorText(res.error, t('form.tryAgain')));
        },
      },
    ]);

  const open = count?.status === 'open';
  const showReview = !!count && canReview && count.status !== 'cancelled' && (!open || tab === 'review');

  return (
    <PlainScreen
      module="stock-counts"
      title={t('menu.stockCounts')}
      refreshControl={<RefreshControl refreshing={refreshing} onRefresh={onRefresh} />}
    >
      {!count ? (
        query.isError ? (
          <ThemedText style={styles.error}>{t('moduleDetail.failed')}</ThemedText>
        ) : (
          <ActivityIndicator size="large" color="#5469D4" style={styles.loading} />
        )
      ) : (
        <>
          <ThemedText style={styles.heading}>{count.warehouse_name}</ThemedText>
          <StockCountStatus status={count.status} />
          <ThemedText style={styles.meta}>
            {[formatMonthDayTime(parseTs(count.created_at)), count.created_by_name].filter(Boolean).join(' · ')}
          </ThemedText>
          <ThemedText style={styles.meta} testID="count-progress">
            {t('stockCount.progress', { counted: count.counted_lines, total: count.total_lines })}
          </ThemedText>
          {!!count.posted_at && (
            <ThemedText style={styles.meta}>
              {t('stockCount.postedOn')}{' '}
              {[formatMonthDayTime(parseTs(count.posted_at)), count.posted_by_name].filter(Boolean).join(' · ')}
            </ThemedText>
          )}

          {open && canReview && (
            <View style={styles.tabs}>
              <FilterChip label={t('stockCount.tabCount')} active={tab === 'count'} onPress={() => setTab('count')} testID="tab-count" />
              <FilterChip label={t('stockCount.tabReview')} active={tab === 'review'} onPress={() => setTab('review')} testID="tab-review" />
            </View>
          )}

          {showReview ? (
            <ReviewSheet uuid={count.uuid} />
          ) : (
            <>
              {open && canEnter && <ThemedText style={styles.hint}>{t('stockCount.countHint')}</ThemedText>}
              {count.lines.map((l) => (
                <CountRow key={l.uuid} path={path} line={l} open={open && canEnter} />
              ))}
            </>
          )}

          {open && canEnter && (
            <TouchableOpacity onPress={cancel} style={styles.cancel} testID="count-cancel">
              <ThemedText style={styles.cancelText}>{t('stockCount.cancel')}</ThemedText>
            </TouchableOpacity>
          )}
        </>
      )}
    </PlainScreen>
  );
}

/**
 * Saves as soon as the field is left: the books are read at that moment, so the closer
 * it is to the counting, the fewer sales fall in between.
 */
function CountRow({ path, line, open }: { path: string; line: CountLine; open: boolean }) {
  const { t, te } = useLanguage();
  // null: not being edited, so the saved quantity shows
  const [draft, setDraft] = useState<string | null>(null);
  const [state, setState] = useState<'idle' | 'saving' | 'failed'>('idle');
  const mounted = useRef(true);
  // what was typed and not sent yet, readable while the row is being removed
  const unsent = useRef<string | null>(null);

  const save = async (quantity: number | null, typed: string | null) => {
    unsent.current = null;
    setState('saving');
    const res = await apiCall<Count>(`${path}/lines`, {
      method: 'PUT',
      body: JSON.stringify({ lines: [{ line_uuid: line.uuid, counted_quantity: quantity }] }),
    });
    if (isOk(res.status) && res.data) {
      // shown from the answer, so the field does not flash its old value until a refetch
      queryClient.setQueryData(apiQueryKey(path), res.data);
      if (!mounted.current) return;
      setState('idle');
      setDraft((d) => (d === typed ? null : d));
      return;
    }
    if (mounted.current) setState('failed');
    Alert.alert(
      `${t('stockCount.notSaved')}: ${line.material_name ?? ''}`,
      apiErrorText(res.error, t('form.tryAgain')),
    );
  };

  const commit = () => {
    const typed = unsent.current;
    const edit = countEdit(typed, line.counted_quantity);
    if (edit.kind === 'none') {
      unsent.current = null;
      // keep a failed entry on screen: it is still not saved
      if (mounted.current && state === 'idle') setDraft(null);
    } else if (edit.kind === 'bad') {
      Alert.alert(`${t('stockCount.notSaved')}: ${line.material_name ?? ''}`, t('stockCount.badQuantity'));
    } else {
      save(edit.quantity, typed);
    }
  };

  // Going back or to the review tab removes the field without it losing focus first,
  // which would drop the last quantity typed.
  const commitRef = useRef(commit);
  commitRef.current = commit;
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (unsent.current !== null) commitRef.current();
    };
  }, []);

  const saved = line.counted_quantity == null ? '' : String(line.counted_quantity);

  return (
    <View style={styles.card} testID={`count-row-${line.material_uuid}`}>
      <View style={styles.row}>
        <View style={styles.flex}>
          <ThemedText style={styles.name}>{line.material_name}</ThemedText>
          {!!line.sku && <ThemedText style={styles.meta}>{line.sku}</ThemedText>}
        </View>
        {open ? (
          <TextInput
            style={[styles.input, state === 'failed' && styles.inputFailed]}
            value={draft ?? saved}
            onChangeText={(v) => {
              unsent.current = v;
              setDraft(v);
            }}
            onBlur={commit}
            placeholder={t('stockCount.notCounted')}
            placeholderTextColor="#9ca3af"
            accessibilityLabel={line.material_name ?? undefined}
            keyboardType="decimal-pad"
            inputAccessoryViewID={KEYBOARD_DONE_BAR_ID}
            selectTextOnFocus
            testID={`count-input-${line.material_uuid}`}
          />
        ) : (
          <ThemedText style={styles.value}>
            {line.counted_quantity == null ? t('stockCount.notCounted') : fmtQty(line.counted_quantity)}
          </ThemedText>
        )}
        <ThemedText style={styles.unit}>{te(line.unit)}</ThemedText>
      </View>
      {line.also_in_warehouses.length > 0 && (
        <ThemedText style={styles.amber}>
          {t('stockCount.alsoIn', { names: line.also_in_warehouses.join(', ') })}
        </ThemedText>
      )}
      {open && (state !== 'idle' || !!line.counted_at) && (
        <View style={styles.row}>
          <ThemedText style={[styles.flex, state === 'failed' ? styles.error : styles.saved]} testID={`count-state-${line.material_uuid}`}>
            {state === 'saving' ? '…' : state === 'failed' ? t('stockCount.notSaved') : draft === null ? `✓ ${t('stockCount.savedMark')}` : ''}
          </ThemedText>
          {state === 'failed' ? (
            <TouchableOpacity
              onPress={() => {
                unsent.current = draft;
                commit();
              }}
              hitSlop={10}
            >
              <ThemedText style={styles.link}>{t('moduleList.retry')}</ThemedText>
            </TouchableOpacity>
          ) : (
            !!line.counted_at && (
              <TouchableOpacity onPress={() => save(null, draft)} disabled={state === 'saving'} hitSlop={10} testID={`count-clear-${line.material_uuid}`}>
                <ThemedText style={styles.link}>{t('stockCount.recount')}</ThemedText>
              </TouchableOpacity>
            )
          )}
        </View>
      )}
    </View>
  );
}

function ReviewSheet({ uuid }: { uuid: string }) {
  const { t, tef } = useLanguage();
  const canEdit = useHasEndpoint('stock_count_posting', 'update');
  const canPost = useHasEndpoint('stock_count_posting', 'create');
  const [ccy, setCcy] = useState<CostCcy>('SYP');
  const [picking, setPicking] = useState<ReviewLine | null>(null);
  const [busy, setBusy] = useState(false);
  const base = `/stock-count-posting/${uuid}`;
  const { data, isError } = useApiQuery<Review>(`${base}?cost_currency=${ccy}`);

  // a write refreshes the review by itself; only a refusal needs saying
  const send = async (path: string, method: 'PUT' | 'POST', body?: object) => {
    setBusy(true);
    const res = await apiCall(path, { method, ...(body ? { body: JSON.stringify(body) } : {}) });
    setBusy(false);
    if (!isOk(res.status)) Alert.alert(t('form.saveFailed'), apiErrorText(res.error, t('form.tryAgain')));
  };
  const annotate = (line: { line_uuid: string } & Record<string, unknown>) =>
    send(`${base}/lines`, 'PUT', { lines: [line] });
  const ask = (what: 'post' | 'reverse') =>
    Alert.alert(t(`stockCount.${what}Title`), t(`stockCount.${what}Body`), [
      { text: t('stockCount.goBack'), style: 'cancel' },
      { text: t(`stockCount.${what}`), style: 'destructive', onPress: () => send(`${base}/${what}`, 'POST') },
    ]);

  if (!data) {
    return isError ? (
      <ThemedText style={styles.error}>{t('moduleDetail.failed')}</ThemedText>
    ) : (
      <ActivityIndicator color="#5469D4" style={styles.loading} />
    );
  }

  const open = data.status === 'open';
  const lines = data.lines.filter((l) => l.counted_quantity != null);
  const blank = data.lines.length - lines.length;

  return (
    <>
      <View style={styles.total}>
        <CostCurrencyToggle value={ccy} onChange={setCcy} testIDPrefix="count" />
        <View style={styles.row}>
          <ThemedText style={[styles.flex, styles.name]}>{t('stockCount.totalValue')}</ThemedText>
          <ThemedText style={[styles.value, data.total_value < 0 && styles.red]} testID="count-total-value">
            {formatAmount(data.total_value)} {tef(data.cost_currency)}
          </ThemedText>
        </View>
        {data.uncosted_lines > 0 && (
          <ThemedText style={styles.amber}>{t('stockCount.uncosted', { count: data.uncosted_lines })}</ThemedText>
        )}
      </View>

      {lines.length === 0 && <ThemedText style={styles.hint}>{t('stockCount.nothingCounted')}</ThemedText>}
      {lines.map((l) => (
        <ReviewCard
          key={l.uuid}
          line={l}
          currency={tef(data.cost_currency)}
          edit={open && canEdit}
          busy={busy}
          onReason={() => setPicking(l)}
          onChange={(change) => annotate({ line_uuid: l.uuid, ...change })}
        />
      ))}
      {open && blank > 0 && <ThemedText style={styles.hint}>{t('stockCount.blankNote', { count: blank })}</ThemedText>}

      {open && canPost && (
        <SheetButton label={t('stockCount.post')} onPress={() => ask('post')} disabled={!data.can_post} busy={busy} testID="count-post" />
      )}
      {data.status === 'posted' && canPost && (
        <SheetButton label={t('stockCount.reverse')} onPress={() => ask('reverse')} busy={busy} destructive testID="count-reverse" />
      )}

      {picking && (
        <ReasonSheet
          title={picking.material_name ?? t('stockCount.chooseReason')}
          value={picking.reason}
          onClose={() => setPicking(null)}
          onPick={(reason) => {
            setPicking(null);
            annotate({ line_uuid: picking.uuid, reason });
          }}
        />
      )}
    </>
  );
}

function ReviewCard({
  line: l,
  currency,
  edit,
  busy,
  onReason,
  onChange,
}: {
  line: ReviewLine;
  currency: string;
  edit: boolean;
  busy: boolean;
  onReason: () => void;
  onChange: (change: Record<string, unknown>) => void;
}) {
  const router = useRouter();
  const { t, te, tef } = useLanguage();
  const diff = l.difference ?? 0;
  return (
    <View style={[styles.card, l.is_skipped && styles.skipped]} testID={`review-row-${l.material_uuid}`}>
      <View style={styles.row}>
        <ThemedText style={[styles.flex, styles.name]}>{l.material_name}</ThemedText>
        <ThemedText style={[styles.value, diff < 0 && styles.red, diff > 0 && styles.green]}>
          {diff > 0 ? '+' : ''}
          {fmtQty(l.difference)} {te(l.unit)}
        </ThemedText>
      </View>
      <Pair
        label={t('stockCount.expected')}
        value={`${fmtQty(l.expected_quantity)}${l.vehicle_quantity ? ` (${t('stockCount.onVans', { qty: fmtQty(l.vehicle_quantity) })})` : ''}`}
      />
      <Pair label={t('stockCount.countedQty')} value={fmtQty(l.counted_quantity)} />
      <Pair label={t('stockCount.value')} value={l.value == null ? '—' : `${formatAmount(l.value)} ${currency}`} />
      {l.entered_cost_per_unit != null && (
        <ThemedText style={styles.meta}>
          {t('stockCount.enteredCost', { cost: formatAmount(l.entered_cost_per_unit), currency: tef(l.entered_currency) })}
        </ThemedText>
      )}

      {l.problems.map((p) => (
        <View key={p}>
          <ThemedText style={styles.amber} testID={`problem-${p}`}>
            {t(`stockCount.problem.${p}`)}
          </ThemedText>
          {p === 'estimated_batch' &&
            l.estimated_process_uuids.map((u, i) => (
              <TouchableOpacity key={u} onPress={() => router.push(`/processes/${u}`)} hitSlop={6}>
                <ThemedText style={styles.link}>{t('stockCount.openBatch', { n: i + 1 })}</ThemedText>
              </TouchableOpacity>
            ))}
        </View>
      ))}
      {edit && l.problems.includes('needs_cost') && <CostEntry busy={busy} onSave={onChange} />}

      <View style={styles.row}>
        {edit && !l.is_skipped ? (
          <TouchableOpacity onPress={onReason} style={styles.flex} disabled={busy} hitSlop={8} testID={`reason-open-${l.material_uuid}`}>
            <ThemedText style={styles.link}>
              {l.reason ? `${t('stockCount.reason')}: ${t(`stockReason.${l.reason}`)}` : t('stockCount.chooseReason')}
            </ThemedText>
          </TouchableOpacity>
        ) : (
          <ThemedText style={[styles.flex, styles.meta]}>{l.reason ? t(`stockReason.${l.reason}`) : ''}</ThemedText>
        )}
        {edit ? (
          <FilterChip
            label={t('stockCount.skip')}
            active={l.is_skipped}
            onPress={() => !busy && onChange({ is_skipped: !l.is_skipped })}
            testID={`skip-${l.material_uuid}`}
          />
        ) : (
          l.is_skipped && <ThemedText style={styles.meta}>{t('stockCount.skipped')}</ThemedText>
        )}
      </View>
    </View>
  );
}

/** Stock was found and no lot of it has a cost, so the person posting supplies one. */
function CostEntry({ busy, onSave }: { busy: boolean; onSave: (change: Record<string, unknown>) => void }) {
  const { t, tef } = useLanguage();
  const [cost, setCost] = useState('');
  const [currency, setCurrency] = useState('');
  const n = parseQty(cost);
  return (
    <View style={styles.costEntry}>
      <TextInput
        style={[styles.input, styles.flex]}
        value={cost}
        onChangeText={setCost}
        placeholder={t('inventory.costPerUnit')}
        placeholderTextColor="#9ca3af"
        keyboardType="decimal-pad"
        inputAccessoryViewID={KEYBOARD_DONE_BAR_ID}
        testID="found-cost"
      />
      {['USD', 'SYP'].map((c) => (
        <FilterChip key={c} label={tef(c)} active={currency === c} onPress={() => setCurrency(c)} testID={`found-currency-${c}`} />
      ))}
      <TouchableOpacity
        disabled={busy || n === null || n < 0 || !currency}
        onPress={() => onSave({ cost_per_unit: n, currency })}
        hitSlop={8}
        testID="found-cost-save"
      >
        <ThemedText style={[styles.link, (n === null || n < 0 || !currency) && styles.skipped]}>{t('form.save')}</ThemedText>
      </TouchableOpacity>
    </View>
  );
}

function Pair({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.row}>
      <ThemedText style={[styles.flex, styles.meta]}>{label}</ThemedText>
      <ThemedText style={styles.pairValue}>{value}</ThemedText>
    </View>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  loading: { marginTop: 40 },
  heading: { fontSize: 22, lineHeight: 29, fontWeight: '700', color: '#1f2937', marginBottom: 6 },
  meta: { fontSize: 13, opacity: 0.6, marginTop: 2 },
  hint: { fontSize: 13, lineHeight: 19, opacity: 0.65, marginTop: 14 },
  tabs: { flexDirection: 'row', gap: 8, marginTop: 16 },
  card: { backgroundColor: '#fff', borderRadius: 12, padding: 14, marginTop: 10, gap: 6 },
  total: { backgroundColor: '#fff', borderRadius: 12, padding: 14, marginTop: 14, gap: 10 },
  skipped: { opacity: 0.5 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  name: { fontSize: 15, fontWeight: '600', color: '#1f2937' },
  value: { fontSize: 15, fontWeight: '700', color: '#1f2937' },
  pairValue: { fontSize: 13, fontWeight: '600', color: '#1f2937' },
  unit: { fontSize: 13, opacity: 0.6, minWidth: 28 },
  input: {
    width: 120,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: 'rgba(0,0,0,0.15)',
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 16,
    color: '#1f2937',
  },
  inputFailed: { borderColor: '#dc2626' },
  costEntry: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: 8 },
  saved: { fontSize: 12, color: '#166534' },
  error: { fontSize: 13, color: '#dc2626' },
  amber: { fontSize: 13, lineHeight: 18, color: '#92400e' },
  link: { fontSize: 14, fontWeight: '600', color: '#5469D4' },
  red: { color: '#991b1b' },
  green: { color: '#166534' },
  cancel: { alignItems: 'center', paddingVertical: 14, marginTop: 14 },
  cancelText: { fontSize: 15, fontWeight: '600', color: '#dc2626' },
});
