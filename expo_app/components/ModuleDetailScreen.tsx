import React, { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  RefreshControl,
  ScrollView,
  StyleSheet,
  TouchableOpacity,
  View,
} from 'react-native';
import { Stack, useRouter } from 'expo-router';
import { ThemedText } from '@/components/ThemedText';
import { ThemedView } from '@/components/ThemedView';
import { ModuleGuard } from '@/components/ModuleGuard';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useLanguage } from '@/contexts/LanguageContext';
import { ApiQueryError, useApiQuery } from '@/hooks/useApiQuery';
import { usePullToRefresh } from '@/hooks/usePullToRefresh';
import { BACK_GLYPH } from '@/utils/rtl';

/**
 * How a detail row lays out. 'inline' puts the value beside its label, capped at
 * three lines, which suits amounts, dates and states. 'text' is for free text a
 * user wrote (notes, descriptions, addresses): label above, the whole value below
 * at full width, never cut.
 */
export type DetailRowLayout = 'inline' | 'text';

export type DetailRow = [label: string, value: string, layout?: DetailRowLayout];

export interface DetailSection<T> {
  title: string;
  /** rows to render; an empty array shows the empty note instead */
  render: (item: T) => React.ReactNode;
  /** shown when the section has nothing */
  emptyText?: string;
  isEmpty?: (item: T) => boolean;
}

export interface DetailAction<T> {
  label: string;
  /**
   * Return the write's promise to have the screen disable every action and show a
   * spinner on this one until the write settles and the record has refetched, so the
   * result is on screen before another tap is possible.
   */
  onPress: (item: T) => void | Promise<unknown>;
  /** destructive actions get a confirm and red styling */
  destructive?: boolean;
  /**
   * A small text link under the main buttons, for a utility such as copying an id
   * that does not merit a full-width button.
   */
  secondary?: boolean;
  testID?: string;
  /**
   * Hide the action for records it does not apply to — e.g. no "record a payout" on
   * an expense that is already settled, which the server would refuse anyway. The
   * item is only known after the fetch, so this cannot be decided by the caller when
   * it builds the array.
   */
  visible?: (item: T) => boolean;
  /**
   * Replace the confirm body for a destructive action.
   *
   * The default says the change cannot be undone, which is true of a delete and false
   * of a reversible one like deactivating a user. Marking such an action
   * non-destructive instead would drop the confirm altogether and lose the red
   * styling, so the wording is what varies, not the mechanism.
   *
   * Takes a function when the warning depends on the record — how many lines a delete
   * takes with it, say. The caller builds this array before the fetch, so a count from
   * the record itself is not available to a plain string.
   */
  confirmText?: string | ((item: T) => string);
}

interface ModuleDetailScreenProps<T> {
  module?: string;
  /**
   * A scope the caller must hold instead of (or as well as) a module — for screens with
   * no MODULES entry to gate on, such as the platform-owner console.
   */
  requireScope?: string;
  /**
   * Admin or platform owner — see ModuleGuard's requireAdmin for why neither a module
   * nor a scope can express that set.
   */
  requireAdmin?: boolean;
  /** shown in the top bar */
  title: string;
  /** full path to the single record, e.g. "/vendor/abc-123" */
  endpoint: string;
  /** big heading for the record */
  heading: (item: T) => string;
  /** optional line under the heading — an amount, a status */
  subheading?: (item: T) => React.ReactNode;
  rows: (item: T) => DetailRow[];
  /** related records — line items, stock, invoices */
  sections?: DetailSection<T>[];
  /** edit / delete / record-a-payment, rendered as buttons under the record */
  actions?: DetailAction<T>[];
  /** free-text block rendered last, e.g. notes */
  footer?: (item: T) => React.ReactNode;
  /**
   * Bumped by a caller to refetch the record alongside data the caller loads itself.
   * The record alone needs no bump: a write anywhere refreshes it.
   */
  reloadKey?: number;
}

/**
 * The shared shape of a single record: fetch, refresh, loading/failed states, the
 * permission gate, and a label/value table.
 *
 * Same reasoning as ModuleListScreen — with two dozen modules to add, the parts
 * that are identical everywhere belong in one place, and a module supplies only
 * its heading and its rows. Rows are computed by the caller so a module can
 * resolve extra context (a name behind a uuid) before handing them over.
 *
 * The record comes from the query cache (useApiQuery). A refetch keeps the record on
 * screen and the scroll where it was; only the very first load shows the spinner.
 */
export function ModuleDetailScreen<T>({
  module,
  requireScope,
  requireAdmin,
  title,
  endpoint,
  heading,
  subheading,
  rows,
  sections,
  actions,
  footer,
  reloadKey,
}: ModuleDetailScreenProps<T>) {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { t } = useLanguage();
  const record = useApiQuery<T>(endpoint);
  const { refreshing, onRefresh } = usePullToRefresh(record.refetch);
  const item = record.data ?? null;
  const detailRows = item ? rows(item) : [];
  const loading = record.isPending;
  const failed = record.isError;
  // a deleted or never-existing record is not a load failure: retrying cannot help
  const gone = record.error instanceof ApiQueryError && record.error.status === 404;

  // the mount already fetched; only a later bump asks for another
  const seenReloadKey = useRef(reloadKey);
  const { refetch } = record;
  useEffect(() => {
    if (seenReloadKey.current === reloadKey) return;
    seenReloadKey.current = reloadKey;
    refetch();
  }, [reloadKey, refetch]);

  const [running, setRunning] = useState<string | null>(null);
  const run = async (a: DetailAction<T>, target: T) => {
    const result = a.onPress(target);
    if (!(result instanceof Promise)) return;
    setRunning(a.label);
    try {
      await result;
      await refetch();
    } finally {
      setRunning(null);
    }
  };

  // an action with no `visible` predicate always shows; one with a predicate is asked
  const shownActions = item
    ? (actions ?? []).filter((a) => (a.visible ? a.visible(item) : true))
    : [];

  return (
    <ModuleGuard module={module} requireScope={requireScope} requireAdmin={requireAdmin}>
      <ThemedView style={[styles.container, { paddingTop: insets.top }]}>
        <Stack.Screen options={{ headerShown: false }} />

        <View style={styles.topBar}>
          <TouchableOpacity onPress={() => router.back()} testID="detail-back" hitSlop={12}>
            <ThemedText style={styles.back}>{BACK_GLYPH}</ThemedText>
          </TouchableOpacity>
          <ThemedText style={styles.topTitle} numberOfLines={1}>
            {title}
          </ThemedText>
          <View style={styles.backSpacer} />
        </View>

        {loading ? (
          <View style={styles.centre}>
            <ActivityIndicator size="large" color="#5469D4" />
          </View>
        ) : failed || !item ? (
          <View style={styles.centre}>
            <ThemedText style={styles.stateIcon}>⚠️</ThemedText>
            <ThemedText style={styles.stateText} testID="detail-error">
              {gone ? t('moduleDetail.gone') : t('moduleDetail.failed')}
            </ThemedText>
            {gone ? (
              <TouchableOpacity style={styles.retry} onPress={() => router.back()} testID="detail-gone-back">
                <ThemedText style={styles.retryText}>{t('moduleDetail.goBack')}</ThemedText>
              </TouchableOpacity>
            ) : (
              <TouchableOpacity style={styles.retry} onPress={() => record.refetch()}>
                <ThemedText style={styles.retryText}>{t('moduleList.retry')}</ThemedText>
              </TouchableOpacity>
            )}
          </View>
        ) : (
          <ScrollView
            contentContainerStyle={[styles.body, { paddingBottom: 40 + insets.bottom }]}
            refreshControl={
              <RefreshControl refreshing={refreshing} onRefresh={onRefresh} />
            }
          >
            <ThemedText style={styles.heading} testID="detail-heading">
              {heading(item)}
            </ThemedText>
            {subheading?.(item)}

            {shownActions.some((a) => !a.secondary) && (
              <View style={styles.actions}>
                {shownActions.filter((a) => !a.secondary).map((a) => (
                  <TouchableOpacity
                    key={a.label}
                    style={[
                      styles.action,
                      a.destructive && styles.actionDestructive,
                      !!running && styles.actionBusy,
                    ]}
                    testID={a.testID}
                    disabled={!!running}
                    onPress={() => {
                      if (!a.destructive) return run(a, item);
                      // a destructive action always asks first: these screens are
                      // used one-handed in a van, and a mis-tap should not delete
                      const body =
                        typeof a.confirmText === 'function'
                          ? a.confirmText(item)
                          : a.confirmText;
                      Alert.alert(a.label, body ?? t('detail.confirmDestructive'), [
                        { text: t('common.cancel'), style: 'cancel' },
                        { text: a.label, style: 'destructive', onPress: () => run(a, item) },
                      ]);
                    }}
                  >
                    {running === a.label ? (
                      <ActivityIndicator color={a.destructive ? '#dc2626' : '#fff'} />
                    ) : (
                      <ThemedText
                        style={[styles.actionText, a.destructive && styles.actionTextDestructive]}
                      >
                        {a.label}
                      </ThemedText>
                    )}
                  </TouchableOpacity>
                ))}
              </View>
            )}
            {shownActions.some((a) => a.secondary) && (
              <View style={styles.secondaryActions}>
                {shownActions.filter((a) => a.secondary).map((a) => (
                  <TouchableOpacity
                    key={a.label}
                    onPress={() => run(a, item)}
                    disabled={!!running}
                    hitSlop={8}
                    testID={a.testID}
                  >
                    <ThemedText style={styles.secondaryText}>{a.label}</ThemedText>
                  </TouchableOpacity>
                ))}
              </View>
            )}

            {detailRows.length > 0 && (
              <View style={styles.card}>
                {detailRows.map(([label, value, layout]) =>
                  layout === 'text' ? (
                    <View key={label} style={styles.textRow}>
                      <ThemedText style={styles.rowLabel}>{label}</ThemedText>
                      <ThemedText style={styles.textValue} selectable>
                        {value}
                      </ThemedText>
                    </View>
                  ) : (
                    <View key={label} style={styles.row}>
                      <ThemedText style={styles.rowLabel}>{label}</ThemedText>
                      <ThemedText style={styles.rowValue} numberOfLines={3}>
                        {value}
                      </ThemedText>
                    </View>
                  ),
                )}
              </View>
            )}

            {sections?.map((sec) => (
              <View key={sec.title}>
                <ThemedText style={styles.sectionTitle}>{sec.title}</ThemedText>
                <View style={styles.card}>
                  {sec.isEmpty?.(item) ? (
                    <ThemedText style={styles.rowLabel}>
                      {sec.emptyText ?? t('moduleList.empty')}
                    </ThemedText>
                  ) : (
                    sec.render(item)
                  )}
                </View>
              </View>
            ))}


            {footer?.(item)}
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
  body: { paddingHorizontal: 20, paddingTop: 6 },
  // explicit lineHeight: RN clips a large glyph's ascender without it
  heading: { fontSize: 22, lineHeight: 29, fontWeight: '700', color: '#1f2937' },
  card: { backgroundColor: '#fff', borderRadius: 12, padding: 16, marginTop: 16, gap: 10 },
  row: { flexDirection: 'row', justifyContent: 'space-between', gap: 12 },
  rowLabel: { flex: 1, fontSize: 14, opacity: 0.65 },
  rowValue: { flex: 1, fontSize: 14, fontWeight: '600', color: '#1f2937', textAlign: 'right' },
  textRow: { gap: 4 },
  textValue: { fontSize: 14, lineHeight: 20, fontWeight: '500', color: '#1f2937' },
  sectionTitle: { fontSize: 15, fontWeight: '700', marginTop: 22, marginBottom: -6 },
  // above the record, not below it: what you came to DO should be in reach
  // without scrolling past everything there is to read
  actions: { marginTop: 18, gap: 10 },
  secondaryActions: { flexDirection: 'row', flexWrap: 'wrap', gap: 16, marginTop: 12 },
  secondaryText: { fontSize: 14, fontWeight: '600', color: '#5469D4' },
  action: {
    backgroundColor: '#5469D4',
    borderRadius: 12,
    paddingVertical: 14,
    alignItems: 'center',
  },
  actionDestructive: { backgroundColor: '#fff', borderWidth: 1, borderColor: '#fecaca' },
  actionBusy: { opacity: 0.6 },
  actionText: { color: '#fff', fontSize: 15, fontWeight: '700' },
  actionTextDestructive: { color: '#dc2626' },
  centre: { flex: 1, alignItems: 'center', justifyContent: 'center', padding: 32, gap: 10 },
  stateIcon: { fontSize: 34 },
  stateText: { fontSize: 15, opacity: 0.6, textAlign: 'center' },
  retry: {
    marginTop: 6,
    backgroundColor: '#5469D4',
    paddingHorizontal: 20,
    paddingVertical: 10,
    borderRadius: 10,
  },
  retryText: { color: '#fff', fontWeight: '600' },
});
