import React, { useMemo, useState } from 'react';
import { ActivityIndicator, LayoutChangeEvent, ScrollView, StyleSheet, View } from 'react-native';
import Svg, { Line, Rect, Text as SvgText } from 'react-native-svg';
import { ThemedText } from '@/components/ThemedText';
import { useLanguage } from '@/contexts/LanguageContext';
import {
  clockTicks,
  clockTime,
  duration,
  timelineBars,
  type StopTimeline,
} from '@/utils/stopInsights';

const ROW_HEIGHT = 22;
const AXIS_HEIGHT = 18;
const LABEL_WIDTH = 110;
const COLORS = { travel: '#CBD5E1', onSite: '#5469D4', unsplit: '#94A3B8', grid: '#E5E7EB' };
// a long trip scrolls inside the card rather than stretching the page
const MAX_CHART_HEIGHT = 420;

/**
 * Finished stops on one time axis starting at the first stop: each bar runs
 * from the previous stop's completion to this one's, split into getting there
 * and time at the customer when the arrival is known.
 */
export function TripStopTimelineCard({ data, failed }: { data: StopTimeline | null; failed: boolean }) {
  const { t } = useLanguage();
  const [width, setWidth] = useState(0);
  const bars = useMemo(() => (data ? timelineBars(data) : []), [data]);
  const span = Math.max(1, ...bars.map((b) => b.end));
  const origin = data?.starts_at ? new Date(data.starts_at) : null;

  const body = () => {
    if (failed) return <ThemedText style={styles.muted}>{t('trips.timelineFailed')}</ThemedText>;
    if (!data) return <ActivityIndicator style={styles.spinner} />;
    if (bars.length === 0 || !origin) return <ThemedText style={styles.muted}>{t('trips.timelineEmpty')}</ThemedText>;
    const longest = data.stops.find((s) => s.stop_uuid === data.summary.longest_stop_uuid);
    const plotWidth = Math.max(0, width - LABEL_WIDTH - 8);
    const x = (minutes: number) => LABEL_WIDTH + (minutes / span) * plotWidth;
    const height = AXIS_HEIGHT + bars.length * ROW_HEIGHT;
    return (
      <>
        <View style={styles.tiles}>
          <Tile label={t('trips.timelineStops')} value={String(data.summary.stops)} />
          <Tile label={t('trips.timelineSpan')} value={duration(span * 60)} />
          <Tile label={t('trips.timelineOnSite')} value={duration(data.summary.total_on_site_s)} />
          <Tile label={t('trips.timelineMedianOnSite')} value={duration(data.summary.median_on_site_s)} />
        </View>
        {longest && (
          <ThemedText style={styles.longest} numberOfLines={1}>
            {t('trips.timelineLongest')}: {duration(longest.on_site_s ?? longest.total_s)} · {longest.customer_name ?? '—'}
          </ThemedText>
        )}
        <View style={styles.legend}>
          <LegendItem color={COLORS.travel} label={t('trips.timelineTravel')} />
          <LegendItem color={COLORS.onSite} label={t('trips.timelineAtStop')} />
          <LegendItem color={COLORS.unsplit} label={t('trips.timelineUnsplit')} />
        </View>
        <ScrollView style={{ maxHeight: MAX_CHART_HEIGHT }} nestedScrollEnabled>
          {width > 0 && (
            <Svg width={width} height={height}>
              {clockTicks(origin, span).map((m) => (
                <React.Fragment key={m}>
                  <Line x1={x(m)} x2={x(m)} y1={AXIS_HEIGHT - 4} y2={height} stroke={COLORS.grid} strokeWidth={1} />
                  <SvgText x={x(m)} y={11} fontSize={9} fill="#6B7280" textAnchor="middle">
                    {clockTime(new Date(origin.getTime() + m * 60000))}
                  </SvgText>
                </React.Fragment>
              ))}
              {bars.map((bar, i) => {
                const y = AXIS_HEIGHT + i * ROW_HEIGHT;
                const label = `${bar.stop.index !== null ? bar.stop.index + 1 : '–'}. ${bar.stop.customer_name ?? ''}`;
                const barY = y + 4;
                const barH = ROW_HEIGHT - 8;
                const minW = (w: number) => Math.max(1.5, w);
                return (
                  <React.Fragment key={bar.stop.stop_uuid}>
                    <SvgText x={LABEL_WIDTH - 6} y={y + ROW_HEIGHT / 2 + 3} fontSize={10} fill="#374151" textAnchor="end">
                      {label.length > 18 ? `${label.slice(0, 17)}…` : label}
                    </SvgText>
                    {bar.arrived === null ? (
                      <Rect x={x(bar.start)} y={barY} width={minW(x(bar.end) - x(bar.start))} height={barH} rx={2} fill={COLORS.unsplit} />
                    ) : (
                      <>
                        <Rect x={x(bar.start)} y={barY} width={Math.max(0, x(bar.arrived) - x(bar.start))} height={barH} rx={2} fill={COLORS.travel} />
                        <Rect x={x(bar.arrived)} y={barY} width={minW(x(bar.end) - x(bar.arrived))} height={barH} rx={2} fill={COLORS.onSite} />
                      </>
                    )}
                  </React.Fragment>
                );
              })}
            </Svg>
          )}
        </ScrollView>
        {data.summary.with_arrival < data.summary.stops && (
          <ThemedText style={styles.hint}>{t('trips.timelineNoArrivalHint')}</ThemedText>
        )}
      </>
    );
  };

  return (
    <View style={styles.card} onLayout={(e: LayoutChangeEvent) => setWidth(e.nativeEvent.layout.width - 28)}>
      <ThemedText style={styles.cardTitle}>{t('trips.timelineTitle')}</ThemedText>
      <ThemedText style={styles.desc}>{t('trips.timelineDesc')}</ThemedText>
      {body()}
    </View>
  );
}

function Tile({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.tile}>
      <ThemedText style={styles.tileValue}>{value}</ThemedText>
      <ThemedText style={styles.tileLabel}>{label}</ThemedText>
    </View>
  );
}

function LegendItem({ color, label }: { color: string; label: string }) {
  return (
    <View style={styles.legendItem}>
      <View style={[styles.legendDot, { backgroundColor: color }]} />
      <ThemedText style={styles.legendText}>{label}</ThemedText>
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
  tiles: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginBottom: 8 },
  tile: { flexBasis: '47%', flexGrow: 1, backgroundColor: '#F9FAFB', borderRadius: 10, padding: 10 },
  tileValue: { fontSize: 16, fontWeight: '700', color: '#111827' },
  tileLabel: { fontSize: 11, color: '#6B7280' },
  longest: { fontSize: 12, color: '#374151', marginBottom: 8 },
  legend: { flexDirection: 'row', flexWrap: 'wrap', gap: 12, marginBottom: 6 },
  legendItem: { flexDirection: 'row', alignItems: 'center', gap: 5 },
  legendDot: { width: 10, height: 10, borderRadius: 2 },
  legendText: { fontSize: 11, color: '#4B5563' },
  hint: { fontSize: 11, color: '#6B7280', marginTop: 8 },
});
