import React, { useEffect, useState } from 'react';
import { ActivityIndicator, Alert, ScrollView, StyleSheet, TextInput, TouchableOpacity, View } from 'react-native';
import { Stack, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { ThemedText } from '@/components/ThemedText';
import { ThemedView } from '@/components/ThemedView';
import { ModuleGuard } from '@/components/ModuleGuard';
import { FilterChip } from '@/components/FilterChips';
import { useLanguage } from '@/contexts/LanguageContext';
import { useApiQuery } from '@/hooks/useApiQuery';
import { apiCall, apiErrorText, isOk } from '@/utils/api';
import { BACK_GLYPH } from '@/utils/rtl';
import type { AttendancePolicy } from '@/utils/attendance';

// Python weekday numbers, in the order a Syrian week is read (Saturday first)
const WEEKDAYS = [5, 6, 0, 1, 2, 3, 4];
const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;

/** A company's working hours, used to judge lateness and absence. Admin-only. */
export default function AttendancePolicyScreen() {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { t } = useLanguage();
  const policy = useApiQuery<AttendancePolicy>('/attendance/policy');
  const [workStart, setWorkStart] = useState('');
  const [workEnd, setWorkEnd] = useState('');
  const [grace, setGrace] = useState('');
  const [weekend, setWeekend] = useState<number[]>([]);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!policy.data) return;
    setWorkStart(policy.data.work_start.slice(0, 5));
    setWorkEnd(policy.data.work_end.slice(0, 5));
    setGrace(String(policy.data.late_grace_minutes));
    setWeekend(policy.data.weekend_days);
  }, [policy.data]);

  const toggleDay = (day: number) =>
    setWeekend((prev) => (prev.includes(day) ? prev.filter((d) => d !== day) : [...prev, day]));

  const save = async () => {
    if (!HHMM.test(workStart) || !HHMM.test(workEnd)) {
      Alert.alert(t('hr.policySaveFailed'), t('hr.timeFormat'));
      return;
    }
    setSaving(true);
    const res = await apiCall('/attendance/policy', {
      method: 'PUT',
      body: JSON.stringify({
        work_start: workStart,
        work_end: workEnd,
        late_grace_minutes: Number(grace),
        weekend_days: weekend,
      }),
    });
    setSaving(false);
    if (isOk(res.status)) {
      router.back();
      return;
    }
    Alert.alert(t('hr.policySaveFailed'), apiErrorText(res.error, t('form.tryAgain')));
  };

  return (
    <ModuleGuard requireAdmin>
      <ThemedView style={[styles.container, { paddingTop: insets.top }]}>
        <Stack.Screen options={{ headerShown: false }} />
        <View style={styles.topBar}>
          <TouchableOpacity onPress={() => router.back()} hitSlop={12} testID="hr-policy-back">
            <ThemedText style={styles.back}>{BACK_GLYPH}</ThemedText>
          </TouchableOpacity>
          <ThemedText style={styles.topTitle}>{t('hr.workingHours')}</ThemedText>
          <View style={styles.backSpacer} />
        </View>
        {policy.isPending ? (
          <ActivityIndicator size="large" color="#5469D4" style={styles.spinner} />
        ) : (
          <ScrollView contentContainerStyle={[styles.body, { paddingBottom: 40 + insets.bottom }]}
                      keyboardShouldPersistTaps="handled">
            <ThemedText style={styles.note}>{t('hr.workingHoursDescription')}</ThemedText>
            <View style={styles.row}>
              <View style={styles.field}>
                <ThemedText style={styles.label}>{t('hr.workStart')}</ThemedText>
                <TextInput style={styles.input} value={workStart} onChangeText={setWorkStart}
                           placeholder="08:00" keyboardType="numbers-and-punctuation" testID="hr-work-start" />
              </View>
              <View style={styles.field}>
                <ThemedText style={styles.label}>{t('hr.workEnd')}</ThemedText>
                <TextInput style={styles.input} value={workEnd} onChangeText={setWorkEnd}
                           placeholder="16:00" keyboardType="numbers-and-punctuation" testID="hr-work-end" />
              </View>
            </View>
            <View style={styles.field}>
              <ThemedText style={styles.label}>{t('hr.graceMinutes')}</ThemedText>
              <TextInput style={styles.input} value={grace} onChangeText={setGrace}
                         keyboardType="number-pad" testID="hr-grace" />
            </View>
            <View style={styles.field}>
              <ThemedText style={styles.label}>{t('hr.weekendDays')}</ThemedText>
              <View style={styles.days}>
                {WEEKDAYS.map((d) => (
                  <FilterChip key={d} label={t(`hr.weekday_${d}`)} active={weekend.includes(d)}
                              onPress={() => toggleDay(d)} testID={`hr-weekend-${d}`} />
                ))}
              </View>
            </View>
            <TouchableOpacity style={styles.save} onPress={save} disabled={saving} testID="hr-policy-save">
              {saving ? <ActivityIndicator color="#fff" /> : <ThemedText style={styles.saveText}>{t('hr.save')}</ThemedText>}
            </TouchableOpacity>
          </ScrollView>
        )}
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
  spinner: { marginTop: 32 },
  body: { paddingHorizontal: 20, paddingTop: 6, gap: 16 },
  note: { fontSize: 13, color: '#6b7280', lineHeight: 18, textAlign: 'left' },
  row: { flexDirection: 'row', gap: 12 },
  field: { flex: 1, gap: 6 },
  label: { fontSize: 13, fontWeight: '600', color: '#374151', textAlign: 'left' },
  input: {
    backgroundColor: '#fff',
    borderRadius: 10,
    borderWidth: 1,
    borderColor: '#e5e7eb',
    paddingHorizontal: 12,
    paddingVertical: 10,
    fontSize: 16,
    color: '#111827',
  },
  days: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  save: { backgroundColor: '#5469D4', borderRadius: 12, paddingVertical: 14, alignItems: 'center', marginTop: 8 },
  saveText: { color: '#fff', fontWeight: '700', fontSize: 16 },
});
