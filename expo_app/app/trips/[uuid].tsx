import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Alert,
  RefreshControl,
  ScrollView,
  StyleSheet,
  TouchableOpacity,
  View,
} from 'react-native';
import { Stack, useLocalSearchParams, useRouter } from 'expo-router';
import { ThemedText } from '@/components/ThemedText';
import { ThemedView } from '@/components/ThemedView';
import { NativeHeader } from '@/components/layout/NativeHeader';
import { apiCall, apiErrorText, isOk } from '@/utils/api';
import { useAuth } from '@/contexts/AuthContext';
import { useCanOpenTrips } from '@/hooks/useModuleAccess';
import { useLanguage } from '@/contexts/LanguageContext';
import { formatMonthDayTime, parseTs } from '@/utils/date';
import { TripTrackingMap } from '@/components/TripTrackingMap';
import { TripAnalyticsCard } from '@/components/TripAnalyticsCard';
import { TripTagFunnels, type TripFunnels } from '@/components/TripTagFunnels';
import { TripStopTimelineCard } from '@/components/TripStopTimelineCard';
import { TripLocationChecksCard } from '@/components/TripLocationChecksCard';
import type { LocationChecks, StopTimeline } from '@/utils/stopInsights';
import type { TripMapStop } from '@/components/TripMap';
import { STATUS_BADGE } from '../trips';
import { formatAmount, money } from '@/utils/money';

// Admin-only trip detail — mirrors the web page: summary, money totals,
// stops with outcomes, activity (orders / fulfilled / paid), inventory
// reconciliation, expected cash, the sales & interest funnels of the trip's
// customers, and the live/playback tracking view.

interface Trip {
  uuid: string;
  status: string;
  /** optional label for the run; older trips have none */
  name?: string | null;
  vehicle_plate?: string | null;
  assigned_username?: string | null;
  workflow_execution_uuid?: string | null;
  start_time?: string | null;
  end_time?: string | null;
  created_at: string;
  notes?: string | null;
  is_audited?: boolean;
  audited_at?: string | null;
  audited_by_username?: string | null;
  expected_cash?: Record<string, number> | null;
  // expected_cash in two parts, same currencies, always adding up to it
  cash_from_trip_sales?: Record<string, number> | null;
  cash_from_debt?: Record<string, number> | null;
  // booked costs, then split by whether the cash actually left: only the paid
  // part comes off net_expected_cash
  trip_expenses?: Record<string, number> | null;
  trip_expenses_paid?: Record<string, number> | null;
  trip_expenses_unpaid?: Record<string, number> | null;
  net_expected_cash?: Record<string, number> | null;
  inventory_reconciliation?: Record<
    string,
    { start: number; sold: number; expected_end: number; actual_end: number | null; variance: number | null }
  > | null;
}

interface ActivityStop {
  uuid: string;
  customer_name?: string | null;
  status?: string | null;
  outcome?: string | null;
  coordinates?: string | null;
}
interface ActivityOrder {
  uuid: string;
  created_at?: string | null;
  customer_name?: string | null;
  total?: number | null;
  amount_due?: number | null;
  amount_paid?: number | null;
  currency?: string | null;
  is_paid?: boolean;
}
interface ActivityRow {
  created_at?: string | null;
  customer_name?: string | null;
  material_name?: string | null;
  quantity?: number | null;
  amount?: number | null;
  currency?: string | null;
}
interface TripActivity {
  stops?: ActivityStop[];
  orders?: ActivityOrder[];
  fulfillments?: ActivityRow[];
  payments?: ActivityRow[];
  // payments for orders NOT sold on this trip: old debt collected at its stops
  debt_collected?: (ActivityRow & { order_created_at?: string | null })[];
}

const toDate = (s?: string | null) => {
  if (!s) return null;
  const d = parseTs(s);
  return isNaN(d.getTime()) ? null : d;
};
const fmt = (s?: string | null) => {
  const d = toDate(s);
  return d ? formatMonthDayTime(d) : '—';
};
const fmtNum = (n: number) => n.toLocaleString(undefined, { maximumFractionDigits: 2 });

// stored outcomes look like "sale - تم البيع"; show the human part
const outcomeLabel = (outcome: string) => {
  const i = outcome.indexOf(' - ');
  return i === -1 ? outcome : outcome.slice(i + 3);
};

const parseLatLng = (s?: string | null): { lat: number | null; lng: number | null } => {
  if (!s) return { lat: null, lng: null };
  const [lat, lng] = s.split(',').map((p) => parseFloat(p.trim()));
  return { lat: isNaN(lat) ? null : lat, lng: isNaN(lng) ? null : lng };
};

export default function TripDetailScreen() {
  const router = useRouter();
  const { t, te } = useLanguage();
  const { user, isAdmin } = useAuth();
  const canOpen = useCanOpenTrips();
  // the server lets only these sign a trip off (_require_auditor in the trip routes)
  const canAudit =
    isAdmin || String(user?.permission_scope ?? '').split(',').some((s) => s.trim() === 'operation_manager');
  const { uuid } = useLocalSearchParams<{ uuid: string }>();

  const [trip, setTrip] = useState<Trip | null>(null);
  const [activity, setActivity] = useState<TripActivity | null>(null);
  const [materials, setMaterials] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  // the trip itself could not be read (deleted, or no connection on first load)
  const [loadError, setLoadError] = useState<string | null>(null);
  const [activityTab, setActivityTab] = useState<'orders' | 'fulfillments' | 'payments' | 'debt'>(
    'orders'
  );
  const [trackingOn, setTrackingOn] = useState(false);
  const [tripExpenses, setTripExpenses] = useState<any[]>([]);
  const [savingAudit, setSavingAudit] = useState(false);
  const [funnels, setFunnels] = useState<TripFunnels | null>(null);
  // its own flag: a funnel error shows in the funnel card, the rest of the
  // trip still renders
  const [funnelsFailed, setFunnelsFailed] = useState(false);
  // each fails into its own card, like the funnels
  const [timeline, setTimeline] = useState<StopTimeline | null>(null);
  const [timelineFailed, setTimelineFailed] = useState(false);
  const [locationChecks, setLocationChecks] = useState<LocationChecks | null>(null);
  const [locationChecksFailed, setLocationChecksFailed] = useState(false);

  // a Retry and a pull-to-refresh can both be in flight; only the request
  // started last may land, or an older failure could replace fresh numbers
  const funnelSeq = useRef(0);
  const fetchFunnels = async () => {
    const mine = ++funnelSeq.current;
    const res = await apiCall<TripFunnels>(`/trip/${uuid}/tag-funnels`);
    return { res, latest: () => mine === funnelSeq.current };
  };
  const takeFunnels = ({ res, latest }: Awaited<ReturnType<typeof fetchFunnels>>) => {
    if (!latest()) return;
    if (isOk(res.status) && res.data) {
      setFunnels(res.data);
      setFunnelsFailed(false);
    } else setFunnelsFailed(true);
  };

  const load = async () => {
    const [tripRes, expRes, actRes, matRes, funnelRes, timelineRes, checksRes] = await Promise.all([
      apiCall<Trip>(`/trip/${uuid}`),
      apiCall<{ expenses: any[] }>(`/expense/?trip_uuid=${uuid}&per_page=100`),
      apiCall<TripActivity>(`/trip/${uuid}/activity`),
      apiCall<{ materials: { uuid: string; name: string }[] }>('/material/?page=1&per_page=100'),
      fetchFunnels(),
      apiCall<StopTimeline>(`/trip/${uuid}/stop-timeline`),
      // driver-monitoring data: the server answers admins only
      isAdmin ? apiCall<LocationChecks>(`/trip/${uuid}/location-checks`) : null,
    ]);
    if (tripRes.data) {
      setTrip(tripRes.data);
      setLoadError(null);
    } else {
      setLoadError(
        tripRes.status === 404 ? t('trips.tripGone') : apiErrorText(tripRes.error, t('trips.couldNotLoad')),
      );
    }
    if (expRes.data) setTripExpenses(expRes.data.expenses || []);
    if (actRes.data) setActivity(actRes.data);
    if (matRes.data)
      setMaterials(Object.fromEntries((matRes.data.materials || []).map((m) => [m.uuid, m.name])));
    takeFunnels(funnelRes);
    setTimeline(timelineRes.data ?? null);
    setTimelineFailed(!timelineRes.data);
    setLocationChecks(checksRes?.data ?? null);
    setLocationChecksFailed(isAdmin && !checksRes?.data);
    setLoading(false);
    setRefreshing(false);
  };

  // the funnel card's retry: just the funnels, spinner in the card meanwhile
  const retryFunnels = async () => {
    setFunnelsFailed(false);
    setFunnels(null);
    takeFunnels(await fetchFunnels());
  };

  useEffect(() => {
    if (canOpen) load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [uuid, canOpen]);

  // money totals per currency (same math as the web analytics tab)
  const orderTotals = useMemo(() => {
    const revenue: Record<string, number> = {};
    const collected: Record<string, number> = {};
    const debt: Record<string, number> = {};
    for (const o of activity?.orders || []) {
      const cur = o.currency || '?';
      revenue[cur] = (revenue[cur] || 0) + (o.total || 0);
      collected[cur] = (collected[cur] || 0) + (o.amount_paid || 0);
      debt[cur] = (debt[cur] || 0) + (o.amount_due || 0);
    }
    return { revenue, collected, debt };
  }, [activity]);

  const trackingStops: TripMapStop[] = useMemo(() => {
    // the tracking map colors each stop by its location check
    const checks = new Map((locationChecks?.stops ?? []).map((c) => [c.stop_uuid, c]));
    return (activity?.stops || []).map((s, i) => {
      const { lat, lng } = parseLatLng(s.coordinates);
      const check = checks.get(s.uuid);
      const measured = parseLatLng(check?.measured_from ?? null);
      return {
        taskExecutionUuid: s.uuid,
        tripStopUuid: s.uuid,
        customerName: s.customer_name || '',
        status: s.status || '',
        lat,
        lng,
        index: i,
        band: check?.band,
        distanceM: check?.distance_m ?? null,
        measuredFrom: measured.lat != null && measured.lng != null ? { lat: measured.lat, lng: measured.lng } : null,
      };
    });
  }, [activity, locationChecks]);

  const badge = STATUS_BADGE[trip?.status || ''] || { bg: '#E5E7EB', fg: '#4B5563', labelKey: '' };

  // Sign-off. Un-audit is a POST too, not a DELETE: the backend's permission
  // gate keys on (blueprint, method), and DELETE would demand a `trip: delete`
  // grant that an operation manager does not have.
  const toggleAudit = async () => {
    if (!trip || savingAudit) return;
    setSavingAudit(true);
    try {
      const path = trip.is_audited ? 'unaudit' : 'audit';
      const res = await apiCall<Trip>(`/trip/${trip.uuid}/${path}`, {
        method: 'POST',
        body: JSON.stringify({}),
      });
      if (res.status !== 200 || !res.data) {
        throw new Error(res.error || t('trips.auditFailed'));
      }
      // Merge only the audit fields. The response is a plain trip read — it does
      // not carry assigned_username, which the GET route enriches separately, so
      // replacing the whole object would blank the assignee on screen.
      const updated = res.data;
      const { is_audited, audited_at, audited_by_username } = updated;
      setTrip((prev) =>
        prev ? { ...prev, is_audited, audited_at, audited_by_username } : updated
      );
    } catch (e: any) {
      Alert.alert(t('trips.auditFailed'), e?.message || '');
    } finally {
      setSavingAudit(false);
    }
  };
  const recon = Object.entries(trip?.inventory_reconciliation || {});
  // every currency that appears in collections OR spend: a trip can collect in
  // one and pay for fuel in another
  const cashCurrencies = Array.from(
    new Set([
      ...Object.keys(trip?.expected_cash || {}),
      ...Object.keys(trip?.trip_expenses || {}),
    ])
  ).sort();
  const activityRows: any[] =
    activityTab === 'orders'
      ? activity?.orders || []
      : activityTab === 'fulfillments'
      ? activity?.fulfillments || []
      : activityTab === 'debt'
      ? activity?.debt_collected || []
      : activity?.payments || [];
  // the debt tab's total per currency: the same figure as the Expected cash
  // card's "Debt collected" line, so the two can be checked against each other
  const debtTotals = useMemo(() => {
    const totals: Record<string, number> = {};
    for (const r of activity?.debt_collected || []) {
      const cur = r.currency || '?';
      totals[cur] = (totals[cur] || 0) + (r.amount || 0);
    }
    return totals;
  }, [activity]);

  if (!canOpen) {
    return (
      <ThemedView style={styles.container}>
        <Stack.Screen options={{ headerShown: false }} />
        <NativeHeader title={t('trips.title')} onBack={() => router.back()} />
        <View style={styles.centered}>
          <ThemedText style={styles.muted}>{t('moduleDenied.message')}</ThemedText>
        </View>
      </ThemedView>
    );
  }

  if (!trip && !loading && loadError) {
    // a refresh failure keeps the trip on screen; this is only reached when there
    // is no trip to show at all
    return (
      <ThemedView style={styles.container}>
        <Stack.Screen options={{ headerShown: false }} />
        <NativeHeader title={t('trips.title')} onBack={() => router.back()} />
        <View style={styles.centered}>
          <ThemedText style={styles.loadErrorText} testID="trip-load-error">{loadError}</ThemedText>
          <TouchableOpacity
            style={styles.loadRetry}
            onPress={() => {
              setLoading(true);
              load();
            }}
            testID="trip-load-retry"
          >
            <ThemedText style={styles.loadRetryText}>{t('moduleList.retry')}</ThemedText>
          </TouchableOpacity>
        </View>
      </ThemedView>
    );
  }

  if (loading || !trip) {
    return (
      <ThemedView style={styles.container}>
        <Stack.Screen options={{ headerShown: false }} />
        <NativeHeader title={t('trips.title')} onBack={() => router.back()} />
        <View style={styles.centered}>
          <ActivityIndicator size="large" color="#5469D4" />
        </View>
      </ThemedView>
    );
  }

  // full-screen tracking view (reuses the distribution tracking map)
  if (trackingOn && trip.workflow_execution_uuid) {
    return (
      <ThemedView style={styles.container}>
        <Stack.Screen options={{ headerShown: false }} />
        <NativeHeader title={t('tracking.button')} onBack={() => setTrackingOn(false)} />
        <View style={{ flex: 1 }}>
          <TripTrackingMap
            executionUuid={trip.workflow_execution_uuid}
            assignedValue={trip.assigned_username || null}
            stops={trackingStops}
            onClose={() => setTrackingOn(false)}
          />
        </View>
      </ThemedView>
    );
  }

  return (
    <ThemedView style={styles.container}>
      <Stack.Screen options={{ headerShown: false }} />
      <NativeHeader
        title={trip.name || trip.vehicle_plate || t('trips.title')}
        onBack={() => (router.canGoBack() ? router.back() : router.replace('/trips'))}
        rightButton={
          // the location track is admin-only on the server
          isAdmin && trip.workflow_execution_uuid
            ? { label: t('tracking.button'), onPress: () => setTrackingOn(true) }
            : undefined
        }
      />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => { setRefreshing(true); load(); }} />}
      >
        {/* summary */}
        <View style={styles.card}>
          <View style={styles.rowBetween}>
            <ThemedText style={styles.cardTitle}>{t('trips.summary')}</ThemedText>
            <View style={[styles.badge, { backgroundColor: badge.bg }]}>
              <ThemedText style={[styles.badgeText, { color: badge.fg }]}>
                {badge.labelKey ? t(badge.labelKey) : trip.status}
              </ThemedText>
            </View>
          </View>
          {/* both, since the header now shows whichever of the two exists */}
          {!!trip.name && <Row label={t('trips.colName')} value={trip.name} />}
          <Row label={t('trips.vehicle')} value={trip.vehicle_plate || '—'} />
          <Row label={t('trips.assigned')} value={trip.assigned_username || '—'} />
          <Row label={t('trips.start')} value={fmt(trip.start_time)} />
          <Row label={t('trips.end')} value={fmt(trip.end_time)} />
          {!!trip.notes && <Row label={t('trips.notes')} value={trip.notes} />}

          {/* audit sign-off: who and when, not just that it happened */}
          <View style={styles.auditRow}>
            <View
              style={[
                styles.badge,
                { backgroundColor: trip.is_audited ? '#D1FAE5' : '#E5E7EB' },
              ]}
            >
              <ThemedText
                style={[styles.badgeText, { color: trip.is_audited ? '#047857' : '#4B5563' }]}
                testID="trip-audit-badge"
              >
                {trip.is_audited ? t('trips.audited') : t('trips.notAudited')}
              </ThemedText>
            </View>
            {canAudit && (
              <TouchableOpacity
                style={[styles.auditBtn, savingAudit && styles.auditBtnDisabled]}
                onPress={toggleAudit}
                disabled={savingAudit}
                testID="trip-audit-toggle"
              >
                {savingAudit ? (
                  <ActivityIndicator size="small" color="#5469D4" />
                ) : (
                  <ThemedText style={styles.auditBtnText}>
                    {trip.is_audited ? t('trips.undoAudit') : t('trips.markAudited')}
                  </ThemedText>
                )}
              </TouchableOpacity>
            )}
          </View>
          <ThemedText style={styles.auditNote} testID="trip-audit-note">
            {!trip.is_audited
              ? t('trips.awaitingReview')
              : trip.audited_by_username
              ? t('trips.auditedByOn', {
                  user: trip.audited_by_username,
                  date: fmt(trip.audited_at),
                })
              : t('trips.auditedOn', { date: fmt(trip.audited_at) })}
          </ThemedText>
        </View>

        {/* cash reconciliation, first after the summary because it is what the
            trip is checked against. Read top to bottom per currency: cash from this
            trip's sales, plus old debt collected at its stops, less what was
            actually paid out on the road, giving what should come back. A cost
            booked but still unpaid took nothing off the van, so it is listed
            under the total rather than deducted */}
        {cashCurrencies.length > 0 && (
          <View style={styles.card}>
            <ThemedText style={styles.cardTitle}>{t('trips.expectedCash')}</ThemedText>
            {cashCurrencies.map((cur) => {
              const collected = Number((trip?.expected_cash || {})[cur] || 0);
              const sales = Number((trip?.cash_from_trip_sales || {})[cur] || 0);
              const debt = Number((trip?.cash_from_debt || {})[cur] || 0);
              const paid = Number((trip?.trip_expenses_paid || {})[cur] || 0);
              const unpaid = Number((trip?.trip_expenses_unpaid || {})[cur] || 0);
              const net = Number((trip?.net_expected_cash || {})[cur] ?? collected - paid);
              return (
                <View key={cur} style={styles.cashBlock} testID={`trip-cash-${cur}`}>
                  <ThemedText style={styles.cashCurrency}>{te(cur)}</ThemedText>
                  <CashRow label={t('trips.cashTripRevenue')} amount={sales} testID={`trip-cash-revenue-${cur}`} />
                  <CashRow
                    label={t('trips.cashDebtCollected')}
                    amount={debt}
                    sign="+"
                    testID={`trip-cash-debt-${cur}`}
                  />
                  <CashRow
                    label={t('trips.tripSpend')}
                    amount={paid}
                    sign="-"
                    tone="spend"
                    testID={`trip-cash-spend-${cur}`}
                  />
                  <View style={styles.cashTotal}>
                    <CashRow
                      label={t('trips.shouldReturn')}
                      amount={net}
                      tone={net < 0 ? 'negative' : 'total'}
                      showZero
                      testID={`trip-cash-net-${cur}`}
                    />
                  </View>
                  {unpaid > 0 && (
                    <CashRow
                      label={t('trips.unpaidSpendNotDeducted')}
                      amount={unpaid}
                      tone="muted"
                      testID={`trip-cash-unpaid-${cur}`}
                    />
                  )}
                </View>
              );
            })}
            {/* once for the card, not per currency: what the two income lines mean */}
            <ThemedText style={styles.cashNote}>{t('trips.cashBreakdownNote')}</ThemedText>
          </View>
        )}

        {/* money totals */}
        <View style={styles.card}>
          <ThemedText style={styles.cardTitle}>{t('trips.money')}</ThemedText>
          <MoneyRow label={t('trips.revenue')} totals={orderTotals.revenue} />
          <MoneyRow label={t('trips.collected')} totals={orderTotals.collected} />
          <MoneyRow label={t('trips.debt')} totals={orderTotals.debt} highlightNonZero />
        </View>

        {/* analytics */}
        <TripAnalyticsCard activity={activity} />

        <TripStopTimelineCard data={timeline} failed={timelineFailed} />

        {isAdmin && <TripLocationChecksCard data={locationChecks} failed={locationChecksFailed} />}

        {/* costs booked to this trip */}
        {tripExpenses.length > 0 && (
          <View style={styles.card}>
            <ThemedText style={styles.cardTitle}>{t('trips.tripExpenses')}</ThemedText>
            {/* the one that is not paid is the one worth spotting: it is the
                cost the cash block reports but does not deduct */}
            {tripExpenses.map((e) => (
              <Row
                key={e.uuid}
                label={`${te(e.category)}${e.description ? ` · ${e.description}` : ''}`}
                value={`${money(e.amount, te(e.currency))}${
                  e.is_paid ? '' : ` · ${t('trips.expenseUnpaid')}`
                }`}
              />
            ))}
          </View>
        )}

        {/* stops with outcomes */}
        <View style={styles.card}>
          <ThemedText style={styles.cardTitle}>
            {t('trips.stops', { count: activity?.stops?.length ?? 0 })}
          </ThemedText>
          {(activity?.stops || []).length === 0 ? (
            <ThemedText style={styles.muted}>{t('trips.noStops')}</ThemedText>
          ) : (
            (activity?.stops || []).map((s, i) => (
              <View key={s.uuid} style={styles.stopRow}>
                <ThemedText style={styles.stopName} numberOfLines={1}>
                  {i + 1}. {s.customer_name || '—'}
                </ThemedText>
                <ThemedText style={styles.stopOutcome} numberOfLines={1}>
                  {s.outcome ? outcomeLabel(s.outcome) : t('trips.noOutcome')}
                </ThemedText>
              </View>
            ))
          )}
        </View>

        {/* activity */}
        <View style={styles.card}>
          <ThemedText style={styles.cardTitle}>{t('trips.activity')}</ThemedText>
          <View style={styles.tabRow}>
            {(['orders', 'fulfillments', 'payments', 'debt'] as const).map((tab) => (
              <TouchableOpacity
                key={tab}
                style={[styles.tabChip, activityTab === tab && styles.tabChipActive]}
                onPress={() => setActivityTab(tab)}
                testID={`trip-activity-tab-${tab}`}
              >
                <ThemedText style={[styles.tabText, activityTab === tab && styles.tabTextActive]}>
                  {t(`trips.tab_${tab}`)}
                </ThemedText>
              </TouchableOpacity>
            ))}
          </View>
          {activityRows.length === 0 ? (
            <ThemedText style={styles.muted}>{t('trips.nothingHere')}</ThemedText>
          ) : (
            // every debt row, uncut: the total printed under the list covers
            // all of them, so the rows must add up to it
            (activityTab === 'debt' ? activityRows : activityRows.slice(0, 25)).map((r: any, i: number) => (
              <View key={i} style={styles.activityRow}>
                <View style={{ flex: 1 }}>
                  <ThemedText style={styles.activityName} numberOfLines={1}>
                    {activityTab === 'fulfillments'
                      ? r.material_name || '—'
                      : r.customer_name || '—'}
                  </ThemedText>
                  <ThemedText style={styles.activityMeta}>
                    {/* for debt, also when it was run up: the order being paid off */}
                    {activityTab === 'debt' && r.order_created_at
                      ? t('trips.debtPaidForOrder', {
                          paid: fmt(r.created_at),
                          ordered: fmt(r.order_created_at),
                        })
                      : fmt(r.created_at)}
                  </ThemedText>
                </View>
                <ThemedText style={styles.activityValue}>
                  {activityTab === 'orders'
                    ? money(r.total || 0, r.currency)
                    : activityTab === 'fulfillments'
                    ? fmtNum(r.quantity || 0)
                    : money(r.amount || 0, r.currency)}
                </ThemedText>
              </View>
            ))
          )}
          {activityTab === 'debt' && Object.keys(debtTotals).length > 0 && (
            <View style={styles.debtTotal} testID="trip-debt-total">
              <ThemedText style={styles.debtTotalLabel}>{t('trips.debtCollectedTotal')}</ThemedText>
              <ThemedText style={styles.debtTotalValue}>
                {Object.entries(debtTotals)
                  .sort(([a], [b]) => a.localeCompare(b))
                  .map(([cur, v]) => money(v, cur))
                  .join(' · ')}
              </ThemedText>
            </View>
          )}
        </View>

        {/* inventory reconciliation */}
        {recon.length > 0 && (
          <View style={styles.card}>
            <ThemedText style={styles.cardTitle}>{t('trips.inventory')}</ThemedText>
            <View style={styles.reconHeader}>
              <ThemedText style={[styles.reconCellHead, { flex: 2 }]}>{t('trips.material')}</ThemedText>
              <ThemedText style={styles.reconCellHead}>{t('trips.reconStart')}</ThemedText>
              <ThemedText style={styles.reconCellHead}>{t('trips.reconSold')}</ThemedText>
              <ThemedText style={styles.reconCellHead}>{t('trips.reconEnd')}</ThemedText>
              <ThemedText style={styles.reconCellHead}>{t('trips.reconVariance')}</ThemedText>
            </View>
            {recon.map(([mat, r]) => (
              <View key={mat} style={styles.reconRow}>
                <ThemedText style={[styles.reconCell, { flex: 2, textAlign: 'left' }]} numberOfLines={1}>
                  {materials[mat] || mat.slice(0, 8)}
                </ThemedText>
                <ThemedText style={styles.reconCell}>{fmtNum(r.start)}</ThemedText>
                <ThemedText style={styles.reconCell}>{fmtNum(r.sold)}</ThemedText>
                <ThemedText style={styles.reconCell}>
                  {r.actual_end == null ? '—' : fmtNum(r.actual_end)}
                </ThemedText>
                <ThemedText
                  style={[
                    styles.reconCell,
                    r.variance != null && r.variance !== 0 && { color: '#DC2626', fontWeight: '700' },
                  ]}
                >
                  {r.variance == null ? '—' : fmtNum(r.variance)}
                </ThemedText>
              </View>
            ))}
          </View>
        )}

        {/* sales & interest funnels of the customers this trip stopped at */}
        <TripTagFunnels data={funnels} failed={funnelsFailed} onRetry={retryFunnels} />
      </ScrollView>
    </ThemedView>
  );
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.rowBetween}>
      <ThemedText style={styles.rowLabel}>{label}</ThemedText>
      <ThemedText style={styles.rowValue} numberOfLines={2}>
        {value}
      </ThemedText>
    </View>
  );
}

/** One line of the expected-cash statement. `sign` prefixes a non-zero amount
 *  so the arithmetic reads off the screen (revenue, + debt, - spend); a zero
 *  line shows a dash instead of disappearing, so the breakdown is always all
 *  three parts. */
function CashRow({
  label,
  amount,
  sign,
  tone = 'plain',
  showZero = false,
  testID,
}: {
  label: string;
  amount: number;
  sign?: '+' | '-';
  tone?: 'plain' | 'spend' | 'total' | 'negative' | 'muted';
  showZero?: boolean;
  testID?: string;
}) {
  const empty = !amount && !showZero;
  return (
    <View style={styles.rowBetween}>
      <ThemedText
        style={[
          styles.rowLabel,
          (tone === 'total' || tone === 'negative') && styles.cashTotalLabel,
          tone === 'muted' && styles.cashMuted,
        ]}
      >
        {label}
      </ThemedText>
      <ThemedText
        style={[
          styles.rowValue,
          empty && styles.cashEmpty,
          !empty && tone === 'spend' && styles.cashSpend,
          tone === 'total' && styles.cashTotalValue,
          tone === 'negative' && [styles.cashTotalValue, styles.cashNegative],
          tone === 'muted' && styles.cashMuted,
        ]}
        testID={testID}
      >
        {empty ? '—' : `${sign ? `${sign} ` : ''}${formatAmount(amount)}`}
      </ThemedText>
    </View>
  );
}

function MoneyRow({
  label,
  totals,
  highlightNonZero,
}: {
  label: string;
  totals: Record<string, number>;
  highlightNonZero?: boolean;
}) {
  const entries = Object.entries(totals).filter(([, v]) => v !== 0);
  return (
    <View style={styles.rowBetween}>
      <ThemedText style={styles.rowLabel}>{label}</ThemedText>
      <ThemedText
        style={[
          styles.rowValue,
          highlightNonZero && entries.length > 0 && { color: '#DC2626', fontWeight: '700' },
        ]}
      >
        {entries.length === 0 ? '0' : entries.map(([c, v]) => money(v, c)).join(' · ')}
      </ThemedText>
    </View>
  );
}

const styles = StyleSheet.create({
  loadErrorText: { fontSize: 15, opacity: 0.7, textAlign: 'center', marginBottom: 16 },
  loadRetry: { backgroundColor: '#5469D4', borderRadius: 10, paddingHorizontal: 20, paddingVertical: 10 },
  loadRetryText: { color: '#fff', fontWeight: '600' },
  container: { flex: 1 },
  centered: { flex: 1, alignItems: 'center', justifyContent: 'center' },
  content: { padding: 16, paddingBottom: 40, gap: 12 },
  cashBlock: { marginBottom: 14 },
  cashCurrency: { fontSize: 13, fontWeight: '700', opacity: 0.6, marginBottom: 2 },
  cashTotal: {
    marginTop: 6, paddingTop: 2, borderTopWidth: 1, borderTopColor: 'rgba(0,0,0,0.08)',
  },
  cashTotalLabel: { color: '#111827', fontWeight: '700' },
  cashTotalValue: { fontSize: 14, fontWeight: '800' },
  cashNegative: { color: '#DC2626' },
  cashSpend: { color: '#B45309' },
  cashEmpty: { color: '#9CA3AF', fontWeight: '400' },
  cashMuted: { color: '#9CA3AF' },
  cashNote: { fontSize: 11, lineHeight: 15, color: '#9CA3AF', marginTop: 2 },
  card: {
    backgroundColor: '#fff', borderRadius: 14, padding: 14,
    shadowColor: '#000', shadowOpacity: 0.06, shadowRadius: 6, shadowOffset: { width: 0, height: 2 },
    elevation: 2, borderWidth: StyleSheet.hairlineWidth, borderColor: 'rgba(0,0,0,0.06)',
  },
  cardTitle: { fontSize: 15, fontWeight: '700', color: '#111827', marginBottom: 8 },
  rowBetween: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginTop: 4 },
  rowLabel: { fontSize: 13, color: '#6B7280' },
  rowValue: { fontSize: 13, fontWeight: '600', color: '#111827', flexShrink: 1, textAlign: 'right' },
  badge: { borderRadius: 10, paddingHorizontal: 10, paddingVertical: 4 },
  auditRow: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
    marginTop: 12, paddingTop: 12, borderTopWidth: 1, borderTopColor: 'rgba(0,0,0,0.06)',
  },
  auditBtn: {
    borderRadius: 10, borderWidth: 1, borderColor: '#5469D4',
    paddingHorizontal: 14, paddingVertical: 7, minWidth: 118, alignItems: 'center',
  },
  auditBtnDisabled: { opacity: 0.5 },
  auditBtnText: { color: '#5469D4', fontSize: 13, fontWeight: '700' },
  auditNote: { fontSize: 12, opacity: 0.6, marginTop: 6 },
  badgeText: { fontSize: 11, fontWeight: '700' },
  muted: { fontSize: 13, color: '#9CA3AF', paddingVertical: 8, textAlign: 'center' },
  stopRow: {
    flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center',
    paddingVertical: 8, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: 'rgba(0,0,0,0.06)',
  },
  stopName: { fontSize: 13, fontWeight: '600', color: '#111827', flex: 1, marginRight: 10 },
  stopOutcome: { fontSize: 12, color: '#6B7280', maxWidth: '45%' },
  // wraps: four chips do not fit one phone-width line, least of all in Arabic
  tabRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginBottom: 8 },
  debtTotal: {
    flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between',
    paddingTop: 10, marginTop: 2,
  },
  debtTotalLabel: { fontSize: 13, fontWeight: '700', color: '#111827' },
  debtTotalValue: { fontSize: 13, fontWeight: '800', color: '#111827', flexShrink: 1, textAlign: 'right' },
  tabChip: {
    borderRadius: 14, paddingHorizontal: 12, paddingVertical: 6,
    backgroundColor: '#F3F4F6',
  },
  tabChipActive: { backgroundColor: '#5469D4' },
  tabText: { fontSize: 12, fontWeight: '600', color: '#4B5563' },
  tabTextActive: { color: '#fff' },
  activityRow: {
    flexDirection: 'row', alignItems: 'center', paddingVertical: 8,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: 'rgba(0,0,0,0.06)',
  },
  activityName: { fontSize: 13, fontWeight: '600', color: '#111827' },
  activityMeta: { fontSize: 11, color: '#9CA3AF', marginTop: 1 },
  activityValue: { fontSize: 13, fontWeight: '700', color: '#111827', marginLeft: 10 },
  reconHeader: { flexDirection: 'row', paddingBottom: 6, borderBottomWidth: 1, borderBottomColor: '#E5E7EB' },
  reconCellHead: { flex: 1, fontSize: 11, fontWeight: '700', color: '#6B7280', textAlign: 'right' },
  reconRow: {
    flexDirection: 'row', paddingVertical: 7,
    borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: 'rgba(0,0,0,0.06)',
  },
  reconCell: { flex: 1, fontSize: 12, color: '#111827', textAlign: 'right' },
});
