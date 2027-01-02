import React, { useState } from 'react';
import { Alert, StyleSheet, TextInput, TouchableOpacity, View } from 'react-native';
import { BottomSheetModal } from '@/components/BottomSheetModal';
import { FilterChip } from '@/components/FilterChips';
import { SheetButton } from '@/components/SheetButton';
import { ThemedText } from '@/components/ThemedText';
import { useLanguage } from '@/contexts/LanguageContext';
import { apiCall, apiErrorText, isOk } from '@/utils/api';
import { fmtQty, STOCK_REASONS } from '@/utils/stock';

/** Pick why stock differs, for one line of a stock count. */
export function ReasonSheet({
  title,
  value,
  onPick,
  onClose,
}: {
  title: string;
  value?: string | null;
  onPick: (reason: string) => void;
  onClose: () => void;
}) {
  const { t } = useLanguage();
  return (
    <BottomSheetModal visible onClose={onClose} title={title}>
      {STOCK_REASONS.map((r) => (
        <TouchableOpacity key={r} style={styles.option} onPress={() => onPick(r)} testID={`reason-${r}`}>
          <ThemedText style={[styles.optionText, value === r && styles.on]}>{t(`stockReason.${r}`)}</ThemedText>
          {value === r && <ThemedText style={styles.on}>✓</ThemedText>}
        </TouchableOpacity>
      ))}
    </BottomSheetModal>
  );
}

export interface WriteOffLot {
  uuid: string;
  lot_id: string;
  current_quantity: number;
  unit?: string | null;
}

/**
 * Writes off what is left of a lot. The amount is read by the server from the lot
 * itself, so a stale screen cannot write off the wrong quantity.
 */
export function WriteOffSheet({ lot, onClose }: { lot: WriteOffLot; onClose: () => void }) {
  const { t, te } = useLanguage();
  const [reason, setReason] = useState('');
  const [notes, setNotes] = useState('');
  const [saving, setSaving] = useState(false);

  const save = async () => {
    setSaving(true);
    const res = await apiCall(`/inventory/${lot.uuid}/zero-out`, {
      method: 'POST',
      body: JSON.stringify({ reason, ...(notes.trim() ? { notes: notes.trim() } : {}) }),
    });
    setSaving(false);
    // on success the write itself refreshes every screen showing the lot
    if (isOk(res.status)) onClose();
    else Alert.alert(t('writeOff.failed'), apiErrorText(res.error, t('form.tryAgain')));
  };

  return (
    <BottomSheetModal visible onClose={onClose} busy={saving} title={t('writeOff.title')}>
      <ThemedText style={styles.body}>
        {t('writeOff.body', { lot: lot.lot_id, qty: fmtQty(lot.current_quantity), unit: te(lot.unit) })}
      </ThemedText>
      <ThemedText style={styles.label}>{t('stockCount.reason')} *</ThemedText>
      <View style={styles.chips}>
        {STOCK_REASONS.map((r) => (
          <FilterChip
            key={r}
            label={t(`stockReason.${r}`)}
            active={reason === r}
            onPress={() => setReason(r)}
            testID={`write-off-${r}`}
          />
        ))}
      </View>
      <ThemedText style={styles.label}>{t('inventory.notes')}</ThemedText>
      <TextInput style={styles.input} value={notes} onChangeText={setNotes} multiline testID="write-off-notes" />
      <SheetButton
        label={t('writeOff.action')}
        onPress={save}
        disabled={!reason}
        busy={saving}
        destructive
        testID="write-off-confirm"
      />
    </BottomSheetModal>
  );
}

const styles = StyleSheet.create({
  option: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    paddingVertical: 13,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: 'rgba(0,0,0,0.1)',
  },
  optionText: { fontSize: 15, color: '#1f2937' },
  on: { color: '#5469D4', fontWeight: '700' },
  body: { fontSize: 14, lineHeight: 20, opacity: 0.75, marginBottom: 14 },
  label: { fontSize: 14, fontWeight: '600', marginBottom: 8, opacity: 0.75 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginBottom: 16 },
  input: {
    minHeight: 60,
    textAlignVertical: 'top',
    borderRadius: 10,
    borderWidth: 1,
    borderColor: 'rgba(0,0,0,0.15)',
    padding: 12,
    fontSize: 15,
    color: '#1f2937',
  },
});
