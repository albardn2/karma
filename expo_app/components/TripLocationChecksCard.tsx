import React, { useMemo, useState } from 'react';
import { ActivityIndicator, StyleSheet, TouchableOpacity, View } from 'react-native';
import { ThemedText } from '@/components/ThemedText';
import { useLanguage } from '@/contexts/LanguageContext';
import { parseTs } from '@/utils/date';
import {
  clockTime,
  ISSUE_BANDS,
  metres,
  type CheckBand,
  type LocationCheckRow,
  type LocationChecks,
} from '@/utils/stopInsights';

const BAND_COLORS: Record<CheckBand, { bg: string; fg: string; bar: string }> = {
  at_stop: { bg: '#ECFDF5', fg: '#047857', bar: '#10B981' },
  near: { bg: '#FFFBEB', fg: '#92400E', bar: '#FBBF24' },
  far: { bg: '#FEF2F2', fg: '#B91C1C', bar: '#EF4444' },
  no_location: { bg: '#F9FAFB', fg: '#4B5563', bar: '#D1D5DB' },
  pending: { bg: '#F8FAFC', fg: '#64748B', bar: '#E2E8F0' },
};
const BAND_ORDER: CheckBand[] = ['far', 'near', 'at_stop', 'no_location', 'pending'];
// a phone fix this much older than the action was probably a last-known position
const STALE_FIX_S = 300;
// the phone and the GPS track disagree by more than this
const TRACK_DISAGREES_M = 200;
// rows shown before "show all"
const COLLAPSED_ROWS = 8;

/**
 * How far the driver was from each stop when a custom stop was added, or a
 * routed stop completed: the phone's own fix, or the GPS track when the phone
 * sent none. Worst first.
 */
export function TripLocationChecksCard({ data, failed }: { data: LocationChecks | null; failed: boolean }) {
  const { t } = useLanguage();
  const [issuesOnly, setIssuesOnly] = useState(true);
  const [expanded, setExpanded] = useState(false);
  const rows = useMemo(
    () => (data?.stops ?? []).filter((r) => !issuesOnly || ISSUE_BANDS.includes(r.band)),
    [data, issuesOnly],
  );
  const shown = expanded ? rows : rows.slice(0, COLLAPSED_ROWS);

  const body = () => {
    if (failed) return <ThemedText style={styles.muted}>{t('trips.locCheckFailed')}</ThemedText>;
    if (!data) return <ActivityIndicator style={styles.spinner} />;
    if (data.stops.length === 0) return <ThemedText style={styles.muted}>{t('trips.noStops')}</ThemedText>;
    const { counts, thresholds } = data.summary;
    const total = BAND_ORDER.reduce((sum, b) => sum + counts[b], 0);
    return (
      <>
        <View style={styles.tiles}>
          <BandTile band="at_stop" count={counts.at_stop} label={t('trips.locBandAtStop', { m: thresholds.at_stop_max_m })} />
          <BandTile band="near" count={counts.near} label={t('trips.locBandNear', { a: thresholds.at_stop_max_m, b: thresholds.near_max_m })} />
          <BandTile band="far" count={counts.far} label={t('trips.locBandFar', { m: thresholds.near_max_m })} />
          <BandTile band="no_location" count={counts.no_location} label={t('trips.locBandNoLocation')} />
        </View>
        <ThemedText style={styles.stats}>
          {t('trips.locMedian')}: {metres(data.summary.median_m)} · {t('trips.locMax')}: {metres(data.summary.max_m)}
        </ThemedText>
        {total > 0 && (
          <View style={styles.distribution}>
            {BAND_ORDER.filter((b) => counts[b] > 0).map((b) => (
              <View key={b} style={{ flex: counts[b], backgroundColor: BAND_COLORS[b].bar }} />
            ))}
          </View>
        )}
        <View style={styles.toggleRow}>
          <Toggle active={issuesOnly} label={t('trips.locCheckIssuesOnly')} onPress={() => setIssuesOnly(true)} />
          <Toggle active={!issuesOnly} label={t('trips.locCheckAll')} onPress={() => setIssuesOnly(false)} />
        </View>
        {shown.length === 0 ? (
          <ThemedText style={styles.muted}>{t('trips.locNoIssues')}</ThemedText>
        ) : (
          shown.map((r) => <CheckRow key={r.stop_uuid} row={r} />)
        )}
        {rows.length > COLLAPSED_ROWS && (
          <TouchableOpacity onPress={() => setExpanded((v) => !v)} style={styles.more}>
            <ThemedText style={styles.moreText}>
              {expanded ? t('trips.locShowLess') : t('trips.locShowAll', { n: rows.length })}
            </ThemedText>
          </TouchableOpacity>
        )}
        <ThemedText style={styles.hint}>{t('trips.locCheckHint')}</ThemedText>
      </>
    );
  };

  return (
    <View style={styles.card} testID="trip-location-checks">
      <ThemedText style={styles.cardTitle}>{t('trips.locCheckTitle')}</ThemedText>
      <ThemedText style={styles.desc}>{t('trips.locCheckDesc')}</ThemedText>
      {body()}
    </View>
  );
}

function BandTile({ band, count, label }: { band: CheckBand; count: number; label: string }) {
  const c = BAND_COLORS[band];
  return (
    <View style={[styles.tile, { backgroundColor: c.bg }]}>
      <ThemedText style={[styles.tileValue, { color: c.fg }]}>{count}</ThemedText>
      <ThemedText style={[styles.tileLabel, { color: c.fg }]}>{label}</ThemedText>
    </View>
  );
}

function Toggle({ active, label, onPress }: { active: boolean; label: string; onPress: () => void }) {
  return (
    <TouchableOpacity onPress={onPress} style={[styles.toggle, active && styles.toggleActive]}>
      <ThemedText style={[styles.toggleText, active && styles.toggleTextActive]}>{label}</ThemedText>
    </TouchableOpacity>
  );
}

function CheckRow({ row }: { row: LocationCheckRow }) {
  const { t } = useLanguage();
  const c = BAND_COLORS[row.band];
  const notes: string[] = [];
  if (row.source === 'phone' && row.fix_age_s !== null && row.fix_age_s > STALE_FIX_S) {
    notes.push(t('trips.locStaleFix', { min: Math.round(row.fix_age_s / 60) }));
  }
  if (
    row.source === 'phone' && row.distance_m !== null && row.track_distance_m !== null &&
    Math.abs(row.track_distance_m - row.distance_m) > TRACK_DISAGREES_M
  ) {
    notes.push(t('trips.locTrackDisagrees', { d: metres(row.track_distance_m) }));
  }
  const meta = [
    t(`trips.locOrigin.${row.origin}`),
    row.checked_at ? clockTime(parseTs(row.checked_at)) : null,
    row.source ? t(`trips.locSource.${row.source}`) : null,
    row.accuracy_m !== null ? `±${Math.round(row.accuracy_m)} m` : null,
  ].filter(Boolean).join(' · ');
  return (
    <View style={styles.row}>
      <View style={styles.rowMain}>
        <ThemedText style={styles.rowName} numberOfLines={1}>
          {row.index !== null ? `${row.index + 1}. ` : ''}{row.customer_name ?? '—'}
        </ThemedText>
        <ThemedText style={styles.rowMeta}>{meta}</ThemedText>
        {notes.map((n) => <ThemedText key={n} style={styles.rowNote}>{n}</ThemedText>)}
      </View>
      <View style={[styles.badge, { backgroundColor: c.bg }]}>
        <ThemedText style={[styles.badgeDistance, { color: c.fg }]}>{metres(row.distance_m)}</ThemedText>
        <ThemedText style={[styles.badgeText, { color: c.fg }]}>{t(`trips.locBand.${row.band}`)}</ThemedText>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    backgroundColor: '#fff', borderRadius: 14, padding: 14,
    shadowColor: '#000', shadowOpacity: 0.06, shadowRadius: 6, shadowOffset: { width: 0, height: 2 },
    elevation: 2, borderWidth: StyleSheet.hairlineWidth, borderColor: 'rgba(0,0,0,0.06)',
  },
  cardTitle: { fontSize: 15, fontWeight: '700', color: '#111827', marginBottom: 4 },
  desc: { fontSize: 12, color: '#6B7280', marginBottom: 10 },
  muted: { fontSize: 13, color: '#6B7280' },
  spinner: { marginVertical: 12 },
  tiles: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  tile: { flexBasis: '47%', flexGrow: 1, borderRadius: 10, padding: 10 },
  tileValue: { fontSize: 20, fontWeight: '700' },
  tileLabel: { fontSize: 11 },
  stats: { fontSize: 12, color: '#374151', marginTop: 10 },
  distribution: { flexDirection: 'row', height: 8, borderRadius: 4, overflow: 'hidden', marginTop: 8 },
  toggleRow: { flexDirection: 'row', gap: 8, marginTop: 12, marginBottom: 4 },
  toggle: { borderRadius: 14, paddingHorizontal: 12, paddingVertical: 5, backgroundColor: '#F3F4F6' },
  toggleActive: { backgroundColor: '#5469D4' },
  toggleText: { fontSize: 12, fontWeight: '600', color: '#4B5563' },
  toggleTextActive: { color: '#fff' },
  row: {
    flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 8,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: 'rgba(0,0,0,0.08)',
  },
  rowMain: { flex: 1 },
  rowName: { fontSize: 13, fontWeight: '600', color: '#111827' },
  rowMeta: { fontSize: 11, color: '#6B7280', marginTop: 1 },
  rowNote: { fontSize: 11, color: '#B45309', marginTop: 1 },
  badge: { borderRadius: 8, paddingHorizontal: 8, paddingVertical: 4, alignItems: 'center', minWidth: 74 },
  badgeDistance: { fontSize: 13, fontWeight: '700' },
  badgeText: { fontSize: 10 },
  more: { paddingVertical: 8, alignItems: 'center' },
  moreText: { fontSize: 12, fontWeight: '600', color: '#5469D4' },
  hint: { fontSize: 11, color: '#6B7280', marginTop: 8 },
});
