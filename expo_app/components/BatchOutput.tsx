import React, { useEffect, useState } from 'react';
import { Alert, StyleSheet, TextInput, View } from 'react-native';
import { BottomSheetModal } from '@/components/BottomSheetModal';
import { FilterChip } from '@/components/FilterChips';
import { KEYBOARD_DONE_BAR_ID } from '@/components/KeyboardDoneBar';
import { SheetButton } from '@/components/SheetButton';
import { ThemedText } from '@/components/ThemedText';
import { useLanguage } from '@/contexts/LanguageContext';
import { useApiQuery } from '@/hooks/useApiQuery';
import { apiCall, apiErrorText, isOk } from '@/utils/api';
import { formatMonthDayTime, parseTs } from '@/utils/date';
import { formatAmount } from '@/utils/money';
import { daysSince, fmtQty, inputEntries, outputEntries, OutputMode } from '@/utils/stock';

export interface OutputHistoryEntry {
  action: 'created' | 'finalized' | 'reopened';
  at: string;
  by_name?: string | null;
  outputs: Array<{ material_uuid: string; quantity: number }>;
}

interface OutputLine {
  material_uuid: string;
  material_name: string | null;
  unit: string | null;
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
}

interface BatchOutputRead {
  outputs: OutputLine[];
  inputs?: InputLine[];
  cost_currency: string;
}

/** Estimated (with its age) or Final. */
export function OutputStatusBadge({ status, createdAt }: { status?: string | null; createdAt?: string | null }) {
  const { t } = useLanguage();
  const estimated = status === 'estimated';
  const days = estimated && createdAt ? daysSince(parseTs(createdAt)) : 0;
  return (
    <ThemedText style={[styles.badge, estimated && styles.badgeEstimated]} testID="output-status">
      {t(estimated ? 'batchOutput.estimated' : 'batchOutput.final')}
      {days > 0 ? ` · ${t('batchOutput.days', { count: days })}` : ''}
    </ThemedText>
  );
}

/** Who entered, finalized or reopened the output, and what it was each time. */
export function OutputHistory({ history }: { history?: OutputHistoryEntry[] | null }) {
  const { t } = useLanguage();
  return (
    <>
      {(history ?? []).map((h, i) => (
        <View key={i} style={styles.historyRow}>
          <View style={styles.flex}>
            <ThemedText style={styles.historyAction}>{t(`batchOutput.action.${h.action}`)}</ThemedText>
            <ThemedText style={styles.meta}>
              {[formatMonthDayTime(parseTs(h.at)), h.by_name].filter(Boolean).join(' · ')}
            </ThemedText>
          </View>
          <ThemedText style={styles.historyQty}>{h.outputs.map((o) => fmtQty(o.quantity)).join(' / ')}</ThemedText>
        </View>
      ))}
    </>
  );
}

/**
 * Enter what a batch really produced.
 *
 * Every figure in the preview is worked out by the server, so it cannot disagree with
 * what gets saved.
 */
export function FinalizeSheet({ processUuid, onClose }: { processUuid: string; onClose: () => void }) {
  const { t, te, tef } = useLanguage();
  const [mode, setMode] = useState<OutputMode>('total');
  const [values, setValues] = useState<Record<string, string>>({});
  // ingredients start at what was recorded; only the ones changed are sent
  const [used, setUsed] = useState<Record<string, string>>({});
  // `key` says which entries the answer is for: one for older entries is never shown
  const [answer, setAnswer] = useState<{ key: string; lines?: OutputLine[]; error?: string } | null>(null);
  const [saving, setSaving] = useState(false);

  const query = useApiQuery<BatchOutputRead>(`/batch-output/${processUuid}`);
  const lines = query.data?.outputs ?? [];
  const currency = tef(query.data?.cost_currency);
  // null when the lot also holds stock from elsewhere, so what is left says nothing
  const canMeasureLeft = lines.length > 0 && lines.every((l) => l.already_left != null);

  const ingredients = query.data?.inputs ?? [];
  const entries = outputEntries(lines.map((l) => l.material_uuid), values, mode);
  const inputs = inputEntries(ingredients, used);
  const body = entries && inputs ? JSON.stringify({ outputs: entries, inputs }) : null;

  useEffect(() => {
    if (!body) return;
    let stale = false;
    const timer = setTimeout(async () => {
      const res = await apiCall<BatchOutputRead>(`/batch-output/${processUuid}/preview`, {
        method: 'POST',
        body,
        readOnly: true,
      });
      if (stale) return;
      setAnswer(
        isOk(res.status)
          ? { key: body, lines: res.data?.outputs }
          : { key: body, error: apiErrorText(res.error, t('form.tryAgain')) },
      );
    }, 350);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
  }, [body, processUuid, t]);

  const current = body && answer?.key === body ? answer : null;

  const save = async () => {
    if (!body) return;
    setSaving(true);
    const res = await apiCall(`/batch-output/${processUuid}/finalize`, { method: 'POST', body });
    setSaving(false);
    if (isOk(res.status)) onClose();
    else Alert.alert(t('form.saveFailed'), apiErrorText(res.error, t('form.tryAgain')));
  };

  return (
    <BottomSheetModal visible onClose={onClose} busy={saving} title={t('batchOutput.finalize')}>
      <ThemedText style={styles.hint}>{t('batchOutput.finalizeHint')}</ThemedText>
      {canMeasureLeft && (
        <View style={styles.modes}>
          {(['total', 'left'] as const).map((m) => (
            <FilterChip
              key={m}
              label={t(`batchOutput.mode.${m}`)}
              active={mode === m}
              onPress={() => {
                setMode(m);
                setValues({});
              }}
              testID={`finalize-mode-${m}`}
            />
          ))}
        </View>
      )}
      <ThemedText style={styles.hint}>
        {t(
          mode === 'left'
            ? 'batchOutput.leftHint'
            : canMeasureLeft || !lines.length
              ? 'batchOutput.totalHint'
              : 'batchOutput.leftUnavailable',
        )}
      </ThemedText>
      {query.isError && !query.data && <ThemedText style={styles.error}>{t('moduleDetail.failed')}</ThemedText>}

      {lines.map((l) => {
        const p = current?.lines?.find((o) => o.material_uuid === l.material_uuid);
        return (
          <View key={l.material_uuid} style={styles.card}>
            <ThemedText style={styles.name}>{l.material_name}</ThemedText>
            <Row label={t('batchOutput.estimatedQty')} value={`${fmtQty(l.estimated_quantity ?? l.current_output)} ${te(l.unit)}`} />
            <Row label={t('batchOutput.alreadyLeft')} value={l.already_left == null ? '—' : `${fmtQty(l.already_left)} ${te(l.unit)}`} />
            <View style={styles.inputRow}>
              <TextInput
                style={[styles.input, styles.flex]}
                value={values[l.material_uuid] ?? ''}
                onChangeText={(v) => setValues((prev) => ({ ...prev, [l.material_uuid]: v }))}
                placeholder={t(`batchOutput.mode.${mode}`)}
                placeholderTextColor="#9ca3af"
                accessibilityLabel={`${l.material_name ?? ''} ${t(`batchOutput.mode.${mode}`)}`}
                keyboardType="decimal-pad"
                inputAccessoryViewID={KEYBOARD_DONE_BAR_ID}
                testID={`actual-${l.material_uuid}`}
              />
              <ThemedText style={styles.meta}>{te(l.unit)}</ThemedText>
            </View>
            {p && (
              <>
                <Row label={t('batchOutput.actualTotal')} value={`${fmtQty(p.new_output)} ${te(l.unit)}`} />
                <Row label={t('batchOutput.unitCostNow')} value={cost(p.cost_per_unit, currency)} />
                <Row label={t('batchOutput.unitCostNew')} value={cost(p.new_cost_per_unit, currency)} strong />
                <Row
                  label={t('batchOutput.costChange')}
                  value={`${(p.cost_change_of_left ?? 0) > 0 ? '+' : ''}${cost(p.cost_change_of_left, currency)}`}
                />
              </>
            )}
            {p?.goes_negative && (
              <ThemedText style={styles.warning} testID="warn-negative">
                {t('batchOutput.goesNegative')}
              </ThemedText>
            )}
          </View>
        );
      })}
      {ingredients.length > 0 && (
        <View style={styles.inputs} testID="batch-inputs">
          <ThemedText style={styles.name}>{t('batchOutput.inputsTitle')}</ThemedText>
          <ThemedText style={styles.hint}>{t('batchOutput.inputsHint')}</ThemedText>
          {ingredients.map((l) => {
            const value = used[l.material_uuid] ?? String(l.recorded_quantity);
            const changed = inputs?.some((i) => i.material_uuid === l.material_uuid);
            return (
              <View key={l.material_uuid} style={styles.card}>
                <ThemedText style={styles.value}>{l.material_name}</ThemedText>
                <ThemedText style={styles.meta}>
                  {`${t('batchOutput.recorded')}: ${fmtQty(l.recorded_quantity)} ${te(l.unit)} · ${t('batchOutput.upTo', { max: fmtQty(l.max_quantity) })}`}
                </ThemedText>
                <View style={styles.inputRow}>
                  <TextInput
                    style={[styles.input, styles.flex, changed && styles.inputChanged]}
                    value={value}
                    onChangeText={(v) => setUsed((prev) => ({ ...prev, [l.material_uuid]: v }))}
                    accessibilityLabel={`${l.material_name ?? ''} ${t('batchOutput.inputsTitle')}`}
                    keyboardType="decimal-pad"
                    inputAccessoryViewID={KEYBOARD_DONE_BAR_ID}
                    testID={`used-${l.material_uuid}`}
                  />
                  <ThemedText style={styles.meta}>{te(l.unit)}</ThemedText>
                </View>
              </View>
            );
          })}
        </View>
      )}
      {!!current?.error && <ThemedText style={styles.error}>{current.error}</ThemedText>}
      <SheetButton
        label={t('batchOutput.finalize')}
        onPress={save}
        disabled={!current?.lines}
        busy={saving}
        testID="finalize-confirm"
      />
    </BottomSheetModal>
  );
}

const cost = (n: number | null, currency: string) => (n == null ? '—' : `${formatAmount(n)} ${currency}`);

function Row({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <View style={styles.row}>
      <ThemedText style={[styles.meta, styles.flex]}>{label}</ThemedText>
      <ThemedText style={[styles.value, strong && styles.strong]}>{value}</ThemedText>
    </View>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  badge: {
    alignSelf: 'flex-start',
    fontSize: 11,
    lineHeight: 15,
    fontWeight: '600',
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 999,
    overflow: 'hidden',
    backgroundColor: '#f3f4f6',
    color: '#4b5563',
  },
  badgeEstimated: { backgroundColor: '#fef3c7', color: '#92400e' },
  historyRow: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  historyAction: { fontSize: 14, fontWeight: '600', color: '#1f2937' },
  historyQty: { fontSize: 14, fontWeight: '700', color: '#1f2937' },
  hint: { fontSize: 13, lineHeight: 18, opacity: 0.65, marginBottom: 10 },
  modes: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginBottom: 10 },
  card: { borderWidth: 1, borderColor: 'rgba(0,0,0,0.1)', borderRadius: 12, padding: 12, gap: 6, marginTop: 6 },
  name: { fontSize: 15, fontWeight: '700', color: '#1f2937' },
  row: { flexDirection: 'row', gap: 10 },
  meta: { fontSize: 13, opacity: 0.6 },
  value: { fontSize: 13, fontWeight: '600', color: '#1f2937' },
  strong: { fontSize: 15, fontWeight: '700' },
  inputRow: { flexDirection: 'row', alignItems: 'center', gap: 10, marginVertical: 4 },
  input: {
    borderRadius: 10,
    borderWidth: 1,
    borderColor: 'rgba(0,0,0,0.15)',
    paddingHorizontal: 12,
    paddingVertical: 11,
    fontSize: 16,
    color: '#1f2937',
  },
  inputs: { marginTop: 14, gap: 2 },
  inputChanged: { borderColor: '#f59e0b' },
  warning: { fontSize: 13, lineHeight: 18, color: '#92400e', backgroundColor: '#fffbeb', borderRadius: 8, padding: 8 },
  error: { fontSize: 13, color: '#dc2626', marginTop: 10 },
});
