import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Pressable, StyleSheet, TextInput, View } from 'react-native';
import { useQueryClient } from '@tanstack/react-query';
import { ThemedText } from '@/components/ThemedText';
import { useLanguage } from '@/contexts/LanguageContext';
import { useApiQuery, apiQueryKey } from '@/hooks/useApiQuery';
import { apiCall, apiErrorText, isOk } from '@/utils/api';
import { plainDate } from '@/utils/date';
import { damascusTime, type KioskToday, type ScanResult } from '@/utils/attendance';

const TODAY_PATH = '/attendance/today';
const TODAY_REFRESH_MS = 30_000;
const FEEDBACK_MS = 6_000;

type Feedback = { kind: 'scan'; result: ScanResult } | { kind: 'error'; message: string };

function FeedbackPanel({ feedback }: { feedback: Feedback | null }) {
  const { t } = useLanguage();
  if (!feedback) {
    return (
      <View style={styles.panel}>
        <ThemedText style={styles.icon}>🪪</ThemedText>
        <ThemedText style={styles.prompt}>{t('hr.scanYourCard')}</ThemedText>
        <ThemedText style={styles.hint}>{t('hr.scanHint')}</ThemedText>
      </View>
    );
  }
  if (feedback.kind === 'error') {
    return (
      <View style={[styles.panel, styles.panelError]}>
        <ThemedText style={styles.icon}>⚠️</ThemedText>
        <ThemedText style={[styles.prompt, styles.errorText]}>{feedback.message}</ThemedText>
      </View>
    );
  }
  const { event, duplicate } = feedback.result;
  const arriving = event.direction === 'in';
  return (
    <View style={[styles.panel, arriving ? styles.panelIn : styles.panelOut]}>
      <ThemedText style={styles.icon}>{arriving ? '👋' : '🚪'}</ThemedText>
      <ThemedText style={styles.prompt}>
        {t(arriving ? 'hr.welcome' : 'hr.goodbye', { name: event.employee_name })}
      </ThemedText>
      <ThemedText style={styles.hint}>
        {t(arriving ? 'hr.checkedInAt' : 'hr.checkedOutAt', { time: damascusTime(event.scanned_at) })}
      </ThemedText>
      {duplicate && <ThemedText style={styles.hint}>{t('hr.alreadyRecorded')}</ThemedText>}
    </View>
  );
}

/**
 * The attendance kiosk: waits for a card, records it, and lists today's scans.
 *
 * A USB RFID reader is a keyboard: it types the code and then Enter. A hidden,
 * always-focused input collects those keystrokes; the soft keyboard is suppressed
 * because nobody types here by hand. Read-only apart from scanning, because
 * employees stand in front of it.
 */
export function AttendanceKiosk() {
  const { t } = useLanguage();
  const queryClient = useQueryClient();
  const input = useRef<TextInput>(null);
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<Feedback | null>(null);
  const clearTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const today = useApiQuery<KioskToday>(TODAY_PATH);
  const { refetch } = today;
  useEffect(() => {
    const id = setInterval(() => refetch(), TODAY_REFRESH_MS);
    return () => clearInterval(id);
  }, [refetch]);
  useEffect(() => () => clearTimeout(clearTimer.current), []);

  const show = (next: Feedback) => {
    setFeedback(next);
    clearTimeout(clearTimer.current);
    clearTimer.current = setTimeout(() => setFeedback(null), FEEDBACK_MS);
  };

  const refocus = useCallback(() => {
    setTimeout(() => input.current?.focus(), 50);
  }, []);

  const submit = async () => {
    const scanned = code.trim();
    setCode('');
    if (!scanned || busy) return;
    setBusy(true);
    const res = await apiCall<ScanResult>('/attendance/scan', {
      method: 'POST',
      body: JSON.stringify({ code: scanned }),
    });
    setBusy(false);
    if (isOk(res.status) && res.data) {
      show({ kind: 'scan', result: res.data });
      queryClient.invalidateQueries({ queryKey: apiQueryKey(TODAY_PATH) });
    } else {
      show({
        kind: 'error',
        message: res.status === 404 ? t('hr.cardUnknown') : apiErrorText(res.error, t('hr.scanFailed')),
      });
    }
    refocus();
  };

  const events = today.data?.events ?? [];
  // events arrive newest first; an employee is inside if their latest scan is IN
  const seen = new Set<string>();
  let inside = 0;
  for (const e of events) {
    if (seen.has(e.employee_uuid)) continue;
    seen.add(e.employee_uuid);
    if (e.direction === 'in') inside += 1;
  }

  return (
    <Pressable style={styles.root} onPress={refocus} accessible={false}>
      <TextInput
        ref={input}
        value={code}
        onChangeText={setCode}
        onSubmitEditing={submit}
        onBlur={refocus}
        autoFocus
        blurOnSubmit={false}
        showSoftInputOnFocus={false}
        caretHidden
        autoCorrect={false}
        autoCapitalize="none"
        style={styles.hiddenInput}
        testID="kiosk-card-input"
      />

      <FeedbackPanel feedback={feedback} />

      <View style={styles.list}>
        <View style={styles.listHeader}>
          <ThemedText style={styles.listTitle}>
            {t('hr.todaysScans')}
            {today.data ? `  ${plainDate(today.data.business_day)}` : ''}
          </ThemedText>
          <ThemedText style={styles.muted}>{t('hr.insideNow', { count: inside })}</ThemedText>
        </View>
        {events.length === 0 ? (
          <ThemedText style={[styles.muted, styles.empty]}>{t('hr.noScansToday')}</ThemedText>
        ) : (
          events.map((e) => (
            <View key={e.uuid} style={styles.row}>
              <ThemedText style={styles.time}>{damascusTime(e.scanned_at)}</ThemedText>
              <ThemedText style={styles.name} numberOfLines={1}>{e.employee_name}</ThemedText>
              <View style={[styles.badge, e.direction === 'in' ? styles.badgeIn : styles.badgeOut]}>
                <ThemedText style={styles.badgeText}>{t(e.direction === 'in' ? 'hr.in' : 'hr.out')}</ThemedText>
              </View>
            </View>
          ))
        )}
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  root: { gap: 16 },
  hiddenInput: { position: 'absolute', width: 1, height: 1, opacity: 0 },
  panel: {
    backgroundColor: '#fff',
    borderRadius: 16,
    paddingVertical: 32,
    paddingHorizontal: 20,
    alignItems: 'center',
    gap: 8,
  },
  panelIn: { backgroundColor: '#ecfdf5' },
  panelOut: { backgroundColor: '#e2e8f0' },
  panelError: { backgroundColor: '#fef2f2' },
  icon: { fontSize: 48, lineHeight: 60 },
  prompt: { fontSize: 24, lineHeight: 32, fontWeight: '700', color: '#111827', textAlign: 'center' },
  errorText: { color: '#b91c1c' },
  hint: { fontSize: 15, color: '#4b5563', textAlign: 'center' },
  list: { backgroundColor: '#fff', borderRadius: 16, padding: 16 },
  listHeader: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 },
  listTitle: { fontSize: 16, fontWeight: '700', color: '#111827', textAlign: 'left' },
  muted: { fontSize: 13, color: '#6b7280' },
  empty: { textAlign: 'center', paddingVertical: 16 },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    paddingVertical: 10,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: '#e5e7eb',
    gap: 12,
  },
  time: { fontSize: 14, color: '#374151', fontVariant: ['tabular-nums'], width: 52, textAlign: 'left' },
  name: { flex: 1, fontSize: 15, color: '#111827', textAlign: 'left' },
  badge: { borderRadius: 999, paddingHorizontal: 10, paddingVertical: 3 },
  badgeIn: { backgroundColor: '#059669' },
  badgeOut: { backgroundColor: '#475569' },
  badgeText: { color: '#fff', fontSize: 12, fontWeight: '600' },
});
