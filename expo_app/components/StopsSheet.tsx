import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Animated,
  Pressable,
  PanResponder,
  ScrollView,
  StyleSheet,
  TouchableOpacity,
  useWindowDimensions,
  View,
} from 'react-native';
import { ThemedText } from '@/components/ThemedText';
import { useLanguage } from '@/contexts/LanguageContext';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { FORWARD_GLYPH } from '@/utils/rtl';

export interface SheetStop {
  taskExecutionUuid: string;
  tripStopUuid: string;
  customerName: string;
  status: string;
  index: number;
}

// Translation keys per backend status; wrapped with t(...) at render time.
const STATUS_LABEL_KEY: Record<string, string> = {
  in_progress: 'sheet.statusCurrent',
  completed: 'sheet.statusDone',
  not_started: 'sheet.statusUpcoming',
  cancelled: 'sheet.statusCancelled',
  failed: 'sheet.statusFailed',
};
const statusColor = (status: string, isCurrent: boolean) => {
  if (isCurrent) return '#5469D4';
  if (status === 'completed') return '#16a34a';
  if (status === 'cancelled' || status === 'failed') return '#dc2626';
  return '#9ca3af';
};

/** visible height when collapsed, above the bottom safe area */
export const SHEET_PEEK = 190;

export function StopsSheet({
  stops,
  currentStopUuid,
  onStopPress,
  onAddStop,
  onAddExpense,
  onSetCurrent,
  onRemove,
  onResort,
  resorting,
  armedStopUuid,
  onArm,
  finishAction,
  skipFinishAction,
}: {
  stops: SheetStop[];
  currentStopUuid: string | null;
  onStopPress: (stop: SheetStop) => void;
  onAddStop: () => void;
  // trip-level cost (fuel, tolls); reachable from here as well as the map
  // corner, since this is where the driver's thumb already is
  onAddExpense?: () => void;
  onSetCurrent?: (stop: SheetStop) => void;
  // Take an upcoming or current stop off the trip (long press, then Remove)
  onRemove?: (stop: SheetStop) => void;
  // Reorder the stops that are still open, nearest-first from the driver's
  // current position — the plan made this morning is not the plan at 3pm.
  onResort?: () => void | Promise<unknown>;
  resorting?: boolean;
  // The armed row (Set current / Remove) is lifted to the parent so a tap
  // anywhere else — on the map or in this list — dismisses it.
  armedStopUuid?: string | null;
  onArm?: (uuid: string | null) => void;
  finishAction?: { label: string; onPress: () => void } | null;
  // Ends the trip with stops still open: they are cancelled and the trip is
  // finished. Offered instead of finishAction while anything is left to visit,
  // which is exactly when the plain finish is refused.
  skipFinishAction?: { label: string; onPress: () => void; busy?: boolean } | null;
}) {
  const { t } = useLanguage();
  const insets = useSafeAreaInsets();
  const { height: screenH } = useWindowDimensions();
  const SHEET_H = Math.min(screenH * 0.62, 560);
  const COLLAPSED = Math.max(0, SHEET_H - SHEET_PEEK); // translateY when collapsed

  const translateY = useRef(new Animated.Value(COLLAPSED)).current;
  const lastY = useRef(COLLAPSED);
  const [expanded, setExpanded] = useState(false);

  const snapTo = (to: number) => {
    Animated.spring(translateY, { toValue: to, useNativeDriver: true, bounciness: 4 }).start(({ finished }) => {
      if (finished) lastY.current = to;
    });
    lastY.current = to;
    setExpanded(to <= COLLAPSED / 2);
  };

  // keep the offset valid if the window size changes (web / split-screen)
  useEffect(() => {
    snapTo(expanded ? 0 : COLLAPSED);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [COLLAPSED]);

  const pan = useMemo(
    () =>
      PanResponder.create({
        onMoveShouldSetPanResponder: (_e, g) => Math.abs(g.dy) > 4,
        onPanResponderGrant: () => {
          // capture the live position (mid-spring) so the drag continues smoothly
          translateY.stopAnimation((v: number) => { lastY.current = v; });
        },
        onPanResponderMove: (_e, g) => {
          const next = Math.min(COLLAPSED, Math.max(0, lastY.current + g.dy));
          translateY.setValue(next);
        },
        onPanResponderRelease: (_e, g) => {
          const current = Math.min(COLLAPSED, Math.max(0, lastY.current + g.dy));
          const goExpand = g.vy < -0.5 || (g.vy <= 0.5 && current < COLLAPSED / 2);
          snapTo(goExpand ? 0 : COLLAPSED);
        },
        onPanResponderTerminate: (_e, g) => {
          const current = Math.min(COLLAPSED, Math.max(0, lastY.current + g.dy));
          snapTo(current < COLLAPSED / 2 ? 0 : COLLAPSED);
        },
      }),
    [COLLAPSED]
  );

  const toggle = () => snapTo(expanded ? COLLAPSED : 0);

  return (
    <>
      {/* tap-outside-to-collapse backdrop; only intercepts touches when expanded */}
      {expanded && (
        <Pressable style={styles.backdrop} onPress={() => { onArm?.(null); snapTo(COLLAPSED); }} testID="sheet-backdrop" />
      )}

      <Animated.View
        style={[
          styles.sheet,
          { height: SHEET_H + insets.bottom, bottom: 0, transform: [{ translateY }] },
        ]}
      >
        <View {...pan.panHandlers}>
          <TouchableOpacity activeOpacity={0.9} onPress={toggle} style={styles.handleArea}>
            <View style={styles.handle} />
          </TouchableOpacity>
          <View style={styles.header}>
            <ThemedText style={styles.title}>{t('sheet.stopsTitle', { count: stops.length })}</ThemedText>
            <View style={styles.headerActions}>
              {onAddExpense && (
                <TouchableOpacity style={styles.expenseBtn} onPress={onAddExpense} testID="sheet-add-expense">
                  <ThemedText style={styles.expenseBtnText}>{t('tripExpense.button')}</ThemedText>
                </TouchableOpacity>
              )}
              {onResort && (
                <TouchableOpacity
                  style={[styles.expenseBtn, resorting && styles.btnBusy]}
                  onPress={() => { if (!resorting) onResort(); }}
                  disabled={resorting}
                  testID="sheet-resort"
                >
                  {resorting ? (
                    <ActivityIndicator size="small" color="#4B5563" />
                  ) : (
                    <ThemedText style={styles.expenseBtnText}>{t('sheet.resort')}</ThemedText>
                  )}
                </TouchableOpacity>
              )}
              <TouchableOpacity style={styles.addBtn} onPress={onAddStop} testID="sheet-add-stop">
                <ThemedText style={styles.addBtnText}>{t('sheet.addStop')}</ThemedText>
              </TouchableOpacity>
            </View>
          </View>
        </View>

        <ScrollView contentContainerStyle={[styles.list, { paddingBottom: insets.bottom + 24 }]} showsVerticalScrollIndicator={false}>
          {stops.length === 0 ? (
            <ThemedText style={styles.empty}>{t('sheet.noStopsYet')}</ThemedText>
          ) : (
            stops.map((s, i) => {
              const isCurrent = s.tripStopUuid === currentStopUuid;
              const color = statusColor(s.status, isCurrent);
              const last = i === stops.length - 1;
              // Only a future, not-yet-started stop can be promoted to current.
              const canSetCurrent = !!onSetCurrent && !isCurrent && s.status === 'not_started';
              const canRemove = !!onRemove && (s.status === 'not_started' || s.status === 'in_progress');
              const armed = armedStopUuid === s.taskExecutionUuid;
              return (
                <TouchableOpacity
                  key={s.taskExecutionUuid}
                  style={[styles.row, isCurrent && styles.rowCurrent, armed && styles.rowArmed]}
                  onPress={() => (armedStopUuid ? onArm?.(null) : onStopPress(s))}
                  onLongPress={() => (canSetCurrent || canRemove) && onArm?.(s.taskExecutionUuid)}
                  delayLongPress={300}
                  testID={`sheet-stop-${s.tripStopUuid}`}
                >
                  <View style={styles.rail}>
                    <View style={[styles.dot, { backgroundColor: color }]} />
                    {!last && <View style={styles.line} />}
                  </View>
                  <View style={styles.rowBody}>
                    <ThemedText style={styles.rowName} numberOfLines={1}>{i + 1}. {s.customerName}</ThemedText>
                    <ThemedText style={[styles.rowStatus, { color }]}>{STATUS_LABEL_KEY[s.status] ? t(STATUS_LABEL_KEY[s.status]) : s.status}</ThemedText>
                  </View>
                  {armed ? (
                    <View style={styles.armedActions}>
                      {canRemove && (
                        <TouchableOpacity
                          style={styles.removeBtn}
                          onPress={() => { onArm?.(null); onRemove?.(s); }}
                          testID={`sheet-remove-${s.tripStopUuid}`}
                        >
                          <ThemedText style={styles.removeText}>{t('sheet.remove')}</ThemedText>
                        </TouchableOpacity>
                      )}
                      {canSetCurrent && (
                        <TouchableOpacity
                          style={styles.setCurrentBtn}
                          onPress={() => { onArm?.(null); onSetCurrent?.(s); }}
                          testID={`sheet-set-current-${s.tripStopUuid}`}
                        >
                          <ThemedText style={styles.setCurrentText}>{t('sheet.setCurrent')}</ThemedText>
                        </TouchableOpacity>
                      )}
                    </View>
                  ) : (
                    isCurrent && <ThemedText style={styles.chevron}>{FORWARD_GLYPH}</ThemedText>
                  )}
                </TouchableOpacity>
              );
            })
          )}

          {finishAction && (
            <TouchableOpacity style={styles.finishBtn} onPress={finishAction.onPress} testID="sheet-finish-trip">
              <ThemedText style={styles.finishText}>{finishAction.label}</ThemedText>
            </TouchableOpacity>
          )}

          {skipFinishAction && (
            <TouchableOpacity
              style={[styles.skipFinishBtn, skipFinishAction.busy && styles.skipFinishBusy]}
              onPress={() => { if (!skipFinishAction.busy) skipFinishAction.onPress(); }}
              disabled={skipFinishAction.busy}
              testID="sheet-skip-finish-trip"
            >
              {skipFinishAction.busy ? (
                <ActivityIndicator color="#dc2626" />
              ) : (
                <ThemedText style={styles.skipFinishText}>{skipFinishAction.label}</ThemedText>
              )}
            </TouchableOpacity>
          )}
        </ScrollView>
      </Animated.View>
    </>
  );
}

const styles = StyleSheet.create({
  backdrop: { ...StyleSheet.absoluteFillObject, backgroundColor: 'rgba(0,0,0,0.15)' },
  sheet: {
    position: 'absolute',
    left: 0,
    right: 0,
    backgroundColor: '#fff',
    borderTopLeftRadius: 20,
    borderTopRightRadius: 20,
    shadowColor: '#000',
    shadowOpacity: 0.15,
    shadowRadius: 12,
    shadowOffset: { width: 0, height: -3 },
    elevation: 16,
  },
  handleArea: { alignItems: 'center', paddingTop: 8, paddingBottom: 4 },
  handle: { width: 40, height: 5, borderRadius: 3, backgroundColor: '#d1d5db' },
  header: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
    paddingHorizontal: 16, paddingVertical: 8,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: 'rgba(0,0,0,0.08)',
  },
  title: { fontSize: 17, fontWeight: '700' },
  headerActions: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  expenseBtn: {
    paddingHorizontal: 12, paddingVertical: 6, borderRadius: 16,
    borderWidth: 1, borderColor: 'rgba(0,0,0,0.12)', backgroundColor: '#fff',
  },
  expenseBtnText: { fontSize: 12, fontWeight: '700', color: '#111827' },
  // keeps the pill the same size while the spinner replaces its label, so the
  // header does not jump when a re-sort is running
  btnBusy: { opacity: 0.6, minWidth: 64, alignItems: 'center' },
  addBtn: { backgroundColor: '#5469D4', borderRadius: 10, paddingHorizontal: 12, paddingVertical: 8 },
  addBtnText: { color: '#fff', fontWeight: '700', fontSize: 13 },
  list: { paddingHorizontal: 16, paddingTop: 8 },
  empty: { textAlign: 'center', opacity: 0.6, paddingVertical: 24 },
  row: { flexDirection: 'row', alignItems: 'center', paddingVertical: 4 },
  rowCurrent: { backgroundColor: 'rgba(84,105,212,0.08)', borderRadius: 10, marginHorizontal: -8, paddingHorizontal: 8 },
  rowArmed: { backgroundColor: 'rgba(84,105,212,0.06)', borderRadius: 10, marginHorizontal: -8, paddingHorizontal: 8 },
  setCurrentBtn: { backgroundColor: '#5469D4', borderRadius: 8, paddingHorizontal: 12, paddingVertical: 8 },
  setCurrentText: { color: '#fff', fontWeight: '700', fontSize: 13 },
  armedActions: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  removeBtn: { borderRadius: 8, borderWidth: 1, borderColor: '#fecaca', backgroundColor: '#fff', paddingHorizontal: 12, paddingVertical: 7 },
  removeText: { color: '#dc2626', fontWeight: '700', fontSize: 13 },
  rail: { width: 24, alignItems: 'center', alignSelf: 'stretch' },
  dot: { width: 14, height: 14, borderRadius: 7, marginTop: 14, borderWidth: 2, borderColor: '#fff' },
  line: { flex: 1, width: 2, backgroundColor: 'rgba(0,0,0,0.12)', marginTop: 2 },
  rowBody: { flex: 1, paddingVertical: 12, paddingLeft: 6 },
  rowName: { fontSize: 15, fontWeight: '600' },
  rowStatus: { fontSize: 12, fontWeight: '600', marginTop: 2 },
  chevron: { fontSize: 24, color: '#5469D4', paddingHorizontal: 6 },
  finishBtn: { marginTop: 16, backgroundColor: '#16a34a', borderRadius: 12, paddingVertical: 14, alignItems: 'center' },
  finishText: { color: '#fff', fontWeight: '700', fontSize: 15 },
  // outlined red, as ModuleDetailScreen's destructive actions are: it cancels
  // stops, so it must not read as the green "all done" finish. minHeight holds
  // the size while the spinner replaces the label.
  skipFinishBtn: {
    marginTop: 16, backgroundColor: '#fff', borderRadius: 12, borderWidth: 1, borderColor: '#fecaca',
    paddingVertical: 14, minHeight: 54, alignItems: 'center', justifyContent: 'center',
  },
  skipFinishBusy: { opacity: 0.6 },
  skipFinishText: { color: '#dc2626', fontWeight: '700', fontSize: 15 },
});
