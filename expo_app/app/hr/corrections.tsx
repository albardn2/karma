import React, { useState } from 'react';
import { ActivityIndicator, Alert, ScrollView, StyleSheet, TextInput, TouchableOpacity, View } from 'react-native';
import { Stack, useLocalSearchParams, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { ThemedText } from '@/components/ThemedText';
import { ThemedView } from '@/components/ThemedView';
import { ModuleGuard } from '@/components/ModuleGuard';
import { DateField } from '@/components/DateField';
import { FilterChip } from '@/components/FilterChips';
import { useLanguage } from '@/contexts/LanguageContext';
import { useApiQuery } from '@/hooks/useApiQuery';
import { apiCall, apiErrorText, isOk } from '@/utils/api';
import { BACK_GLYPH } from '@/utils/rtl';
import { damascusTime, type AttendanceDirection, type AttendanceEntry } from '@/utils/attendance';

const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;

function EntryRow({ entry, onVoided }: { entry: AttendanceEntry; onVoided: () => void }) {
  const { t } = useLanguage();
  const [voiding, setVoiding] = useState(false);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const voided = entry.voided_at !== null;

  const submitVoid = async () => {
    if (!reason.trim()) return;
    setBusy(true);
    const res = await apiCall(`/attendance/entries/${entry.uuid}/void`, {
      method: 'POST',
      body: JSON.stringify({ reason: reason.trim() }),
    });
    setBusy(false);
    if (isOk(res.status)) {
      setVoiding(false);
      onVoided();
      return;
    }
    Alert.alert(t('hr.correctionFailed'), apiErrorText(res.error, t('form.tryAgain')));
  };

  return (
    <View style={styles.entry}>
      <View style={styles.entryHead}>
        <ThemedText style={[styles.entryMain, voided && styles.struck]}>
          {damascusTime(entry.scanned_at)}  {t(entry.direction === 'in' ? 'hr.in' : 'hr.out')}
        </ThemedText>
        <ThemedText style={styles.muted}>{t(`hr.source_${entry.source}`)}</ThemedText>
        {!voided && !voiding && (
          <TouchableOpacity onPress={() => setVoiding(true)} hitSlop={8} testID={`hr-void-${entry.uuid}`}>
            <ThemedText style={styles.voidLink}>{t('hr.void')}</ThemedText>
          </TouchableOpacity>
        )}
      </View>
      {!!entry.note && <ThemedText style={styles.muted}>{entry.note}</ThemedText>}
      {!!entry.recorded_by && (
        <ThemedText style={styles.muted}>{t('hr.recordedBy', { name: entry.recorded_by })}</ThemedText>
      )}
      {voided && (
        <ThemedText style={styles.voidedText}>
          {t('hr.voidedBy', { name: entry.voided_by ?? '—', reason: entry.void_reason ?? '' })}
        </ThemedText>
      )}
      {voiding && !voided && (
        <View style={styles.voidForm}>
          <TextInput
            style={[styles.input, styles.flex]}
            value={reason}
            onChangeText={setReason}
            placeholder={t('hr.voidReason')}
            autoFocus
            testID="hr-void-reason"
          />
          <TouchableOpacity style={styles.voidButton} onPress={submitVoid} disabled={busy || !reason.trim()}>
            <ThemedText style={styles.voidButtonText}>{t('hr.confirmVoid')}</ThemedText>
          </TouchableOpacity>
          <TouchableOpacity onPress={() => setVoiding(false)} hitSlop={8}>
            <ThemedText style={styles.muted}>{t('common.cancel')}</ThemedText>
          </TouchableOpacity>
        </View>
      )}
    </View>
  );
}

/**
 * An admin's corrections for one employee and day: void a wrong entry (it stays
 * on record, struck through) or add a manual one, such as a forgotten check-out.
 */
export default function AttendanceCorrectionsScreen() {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { t } = useLanguage();
  const params = useLocalSearchParams<{ employee_uuid: string; name: string; day: string }>();
  const [day, setDay] = useState(params.day ?? '');
  const [time, setTime] = useState('');
  const [direction, setDirection] = useState<AttendanceDirection>('out');
  const [note, setNote] = useState('');
  const [saving, setSaving] = useState(false);

  const query = new URLSearchParams({ employee_uuid: params.employee_uuid ?? '', start: day, end: day });
  const entries = useApiQuery<{ entries: AttendanceEntry[] }>(
    params.employee_uuid && day ? `/attendance/entries?${query.toString()}` : null,
  );

  const add = async () => {
    if (!HHMM.test(time)) {
      Alert.alert(t('hr.correctionFailed'), t('hr.timeFormat'));
      return;
    }
    setSaving(true);
    const res = await apiCall('/attendance/entries', {
      method: 'POST',
      body: JSON.stringify({ employee_uuid: params.employee_uuid, day, time, direction, note: note.trim() }),
    });
    setSaving(false);
    if (isOk(res.status)) {
      setTime('');
      setNote('');
      entries.refetch();
      return;
    }
    Alert.alert(t('hr.correctionFailed'), apiErrorText(res.error, t('form.tryAgain')));
  };

  const list = entries.data?.entries ?? [];

  return (
    <ModuleGuard requireAdmin>
      <ThemedView style={[styles.container, { paddingTop: insets.top }]}>
        <Stack.Screen options={{ headerShown: false }} />
        <View style={styles.topBar}>
          <TouchableOpacity onPress={() => router.back()} hitSlop={12} testID="hr-corrections-back">
            <ThemedText style={styles.back}>{BACK_GLYPH}</ThemedText>
          </TouchableOpacity>
          <ThemedText style={styles.topTitle} numberOfLines={1}>
            {t('hr.correctionsFor', { name: params.name ?? '' })}
          </ThemedText>
          <View style={styles.backSpacer} />
        </View>
        <ScrollView
          contentContainerStyle={[styles.body, { paddingBottom: 40 + insets.bottom }]}
          keyboardShouldPersistTaps="handled"
        >
          <ThemedText style={styles.note}>{t('hr.correctionsDescription')}</ThemedText>
          <DateField title={t('hr.day')} value={day} onChange={setDay} testID="hr-corrections-day" />

          <View style={styles.card}>
            {entries.isPending ? (
              <ActivityIndicator color="#5469D4" />
            ) : list.length === 0 ? (
              <ThemedText style={styles.muted}>{t('hr.noEntries')}</ThemedText>
            ) : (
              list.map((e) => <EntryRow key={e.uuid} entry={e} onVoided={() => entries.refetch()} />)
            )}
          </View>

          <View style={[styles.card, styles.addCard]}>
            <ThemedText style={styles.cardTitle}>{t('hr.addEntry')}</ThemedText>
            <View style={styles.row}>
              <TextInput
                style={[styles.input, styles.timeInput]}
                value={time}
                onChangeText={setTime}
                placeholder="16:00"
                keyboardType="numbers-and-punctuation"
                testID="hr-entry-time"
              />
              <FilterChip label={t('hr.in')} active={direction === 'in'} onPress={() => setDirection('in')}
                          testID="hr-entry-in" />
              <FilterChip label={t('hr.out')} active={direction === 'out'} onPress={() => setDirection('out')}
                          testID="hr-entry-out" />
            </View>
            <TextInput
              style={styles.input}
              value={note}
              onChangeText={setNote}
              placeholder={t('hr.notePlaceholder')}
              testID="hr-entry-note"
            />
            <TouchableOpacity
              style={[styles.save, (!time || !note.trim()) && styles.saveDisabled]}
              onPress={add}
              disabled={saving || !time || !note.trim()}
              testID="hr-entry-add"
            >
              {saving ? <ActivityIndicator color="#fff" /> : <ThemedText style={styles.saveText}>{t('hr.add')}</ThemedText>}
            </TouchableOpacity>
          </View>
        </ScrollView>
      </ThemedView>
    </ModuleGuard>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#f1f5f9' },
  topBar: { flexDirection: 'row', alignItems: 'center', paddingHorizontal: 16, paddingVertical: 10 },
  back: { fontSize: 30, lineHeight: 34, color: '#5469D4', fontWeight: '700' },
  backSpacer: { width: 24 },
  topTitle: { flex: 1, textAlign: 'center', fontSize: 17, fontWeight: '600' },
  body: { paddingHorizontal: 20, paddingTop: 6, gap: 14 },
  note: { fontSize: 13, color: '#6b7280', lineHeight: 18, textAlign: 'left' },
  card: { backgroundColor: '#fff', borderRadius: 12, padding: 14, gap: 4 },
  addCard: { gap: 10 },
  cardTitle: { fontSize: 15, fontWeight: '700', color: '#111827', textAlign: 'left' },
  entry: { paddingVertical: 8, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: '#e5e7eb', gap: 2 },
  entryHead: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  entryMain: { flex: 1, fontSize: 15, fontWeight: '600', color: '#111827', fontVariant: ['tabular-nums'], textAlign: 'left' },
  struck: { textDecorationLine: 'line-through', color: '#9ca3af' },
  muted: { fontSize: 12, color: '#6b7280', textAlign: 'left' },
  voidLink: { fontSize: 13, color: '#b91c1c', fontWeight: '600' },
  voidedText: { fontSize: 12, color: '#b91c1c', textAlign: 'left' },
  voidForm: { flexDirection: 'row', alignItems: 'center', gap: 8, marginTop: 6 },
  flex: { flex: 1 },
  voidButton: { backgroundColor: '#b91c1c', borderRadius: 8, paddingHorizontal: 10, paddingVertical: 8 },
  voidButtonText: { color: '#fff', fontSize: 12, fontWeight: '600' },
  row: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  input: {
    backgroundColor: '#fff',
    borderRadius: 10,
    borderWidth: 1,
    borderColor: '#e5e7eb',
    paddingHorizontal: 12,
    paddingVertical: 9,
    fontSize: 15,
    color: '#111827',
  },
  timeInput: { width: 90 },
  save: { backgroundColor: '#5469D4', borderRadius: 12, paddingVertical: 12, alignItems: 'center' },
  saveDisabled: { opacity: 0.5 },
  saveText: { color: '#fff', fontWeight: '700', fontSize: 15 },
});
