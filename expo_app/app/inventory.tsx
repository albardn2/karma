import React, { useEffect, useMemo, useState } from 'react';
import { StyleSheet, TouchableOpacity, View } from 'react-native';
import { useRouter } from 'expo-router';
import { ThemedText } from '@/components/ThemedText';
import { ModuleListScreen } from '@/components/ModuleListScreen';
import { BottomNavigation } from '@/components/layout/BottomNavigation';
import { CostCurrencyToggle, CostCcy } from '@/components/CostCurrencyToggle';
import { FilterChip, ScrollingChipRow } from '@/components/FilterChips';
import { useLanguage } from '@/contexts/LanguageContext';
import { useHasEndpoint } from '@/hooks/useModuleAccess';
import { apiCall, isOk } from '@/utils/api';
import { money } from '@/utils/money';

interface SummaryLot {
  uuid: string;
  lot_id: string | null;
  current_quantity: number;
  original_quantity: number;
  is_active: boolean;
  /** derived server-side, already converted into the requested reporting currency */
  cost_per_unit?: number | null;
  /** from a batch whose output is not final yet, so this cost will still move */
  cost_is_estimated?: boolean;
  value?: number | null;
  /** the lot sales and production draw from next (FIFO across every warehouse) */
  is_next_out: boolean;
}

interface MaterialSummary {
  material_uuid: string;
  material_name: string;
  sku?: string | null;
  material_type?: string | null;
  unit?: string | null;
  on_hand: number;
  lots_in_stock: number;
  value?: number | null;
  value_partial: boolean;
  lots: SummaryLot[];
}

const EPS = 1e-9;

/**
 * One colour per material type, on the card's leading edge and its badge, so raw
 * materials and finished goods can be told apart while scrolling the full list.
 */
const TYPE_COLORS: Record<string, { edge: string; bg: string; fg: string }> = {
  raw_material: { edge: '#f59e0b', bg: '#fef3c7', fg: '#92400e' },
  prepared: { edge: '#0ea5e9', bg: '#e0f2fe', fg: '#075985' },
  product: { edge: '#10b981', bg: '#d1fae5', fg: '#065f46' },
};
const OTHER_TYPE = { edge: '#cbd5e1', bg: '#f1f5f9', fg: '#334155' };

const qty = (n: number) => (Number.isInteger(n) ? String(n) : Number(n).toFixed(2));

/**
 * Stock on hand, one card per material with its lots folded inside.
 *
 * The lot-per-card list made a material with six lots six cards spread over pages,
 * so nobody could say how much of it there was. Now the card carries the total, and
 * the lots open underneath in the order stock leaves them (oldest first).
 *
 * This is also the module `warehouse_keeper` has permissions for, so it stays the
 * keeper's screen too: tap a lot to open it, as before.
 */
export default function InventoryScreen() {
  const router = useRouter();
  const { t, te } = useLanguage();
  const canAddStock = useHasEndpoint('inventory', 'create');
  const [ccy, setCcy] = useState<CostCcy>('USD');
  const [wh, setWh] = useState('');
  const [warehouses, setWarehouses] = useState<Array<{ uuid: string; name: string }>>([]);
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  const [showEmpty, setShowEmpty] = useState<Set<string>>(new Set());

  useEffect(() => {
    (async () => {
      const res = await apiCall<{ warehouses: Array<{ uuid: string; name: string }> }>(
        '/warehouse/?page=1&per_page=100',
      );
      if (isOk(res.status)) setWarehouses(res.data?.warehouses ?? []);
    })();
  }, []);

  // memoised: ModuleListScreen dep-tracks `params` by identity, so a fresh literal
  // each render would re-fetch forever
  const params = useMemo(
    () => ({ cost_currency: ccy, ...(wh ? { warehouse_uuid: wh } : {}) }),
    [ccy, wh],
  );

  const flip = (set: React.Dispatch<React.SetStateAction<Set<string>>>, id: string) =>
    set((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const typeLabel = (type?: string | null) =>
    type && TYPE_COLORS[type] ? t(`inventory.kind.${type}`) : te(type);

  const renderLot = (l: SummaryLot, unit?: string | null) => {
    const empty = Math.abs(l.current_quantity) < EPS;
    const negative = l.current_quantity < -EPS;
    return (
      <TouchableOpacity
        key={l.uuid}
        style={styles.lot}
        activeOpacity={0.7}
        onPress={() => router.push(`/inventory/${l.uuid}`)}
        testID={`lot-${l.uuid}`}
      >
        <View style={styles.lotTop}>
          <ThemedText style={[styles.lotId, empty && styles.muted]} numberOfLines={1}>
            {/* isolated left-to-right: a dashed lot number is reordered in Arabic */}
            {`\u2066${l.lot_id || '—'}\u2069`}
          </ThemedText>
          <ThemedText style={[styles.lotQty, negative && styles.qtyNegative, empty && styles.muted]}>
            {qty(l.current_quantity)}
            {unit ? ` ${unit}` : ''}
            <ThemedText style={styles.ofOriginal}>
              {' '}
              {t('inventory.ofOriginal', { original: qty(l.original_quantity) })}
            </ThemedText>
          </ThemedText>
        </View>
        <View style={styles.lotBottom}>
          <View style={styles.badges}>
            {l.is_next_out && (
              <ThemedText style={[styles.badge, styles.badgeNext]}>{t('inventory.nextOut')}</ThemedText>
            )}
            {negative && (
              <ThemedText style={[styles.badge, styles.badgeRed]}>{t('inventory.negative')}</ThemedText>
            )}
            {!l.is_active && (
              <ThemedText style={[styles.badge, styles.badgeGrey]}>{t('inventory.inactive')}</ThemedText>
            )}
          </View>
        </View>
        {!empty && (
          /* `!= null`: a recorded cost of 0.00 is a fact, "not recorded" is a different one */
          <ThemedText style={styles.costLine} numberOfLines={1}>
            {l.cost_per_unit != null
              ? `${money(l.cost_per_unit, ccy)}${unit ? `/${unit}` : ''} · ${t('inventory.valueOnHand')} ${money(l.value, ccy)}`
              : t('inventory.costUnknown')}
            {l.cost_is_estimated ? ` · ${t('batchOutput.costEstimated')}` : ''}
          </ThemedText>
        )}
      </TouchableOpacity>
    );
  };

  return (
    <View style={styles.root}>
      <ModuleListScreen<MaterialSummary>
        module="inventory"
        title={t('menu.inventory')}
        endpoint="/inventory/summary"
        itemsKey="materials"
        params={params}
        searchParam="search"
        searchPlaceholder={t('inventory.searchMaterial')}
        onCreate={canAddStock ? () => router.push('/inventory/add-stock') : undefined}
        header={
          <View style={styles.headerBlock}>
            <CostCurrencyToggle value={ccy} onChange={setCcy} testIDPrefix="inventory-list" />
            {warehouses.length > 1 && (
              <ScrollingChipRow>
                <FilterChip
                  label={t('inventory.allWarehouses')}
                  active={!wh}
                  onPress={() => setWh('')}
                  testID="inventory-wh-all"
                />
                {warehouses.map((w) => (
                  <FilterChip
                    key={w.uuid}
                    label={w.name}
                    active={wh === w.uuid}
                    onPress={() => setWh(w.uuid)}
                    testID={`inventory-wh-${w.uuid}`}
                  />
                ))}
              </ScrollingChipRow>
            )}
          </View>
        }
        filters={[
          { id: 'product', label: t('inventory.typeTab.product'), params: { material_type: 'product' } },
          { id: 'prepared', label: t('inventory.typeTab.prepared'), params: { material_type: 'prepared' } },
          { id: 'raw', label: t('inventory.typeTab.raw_material'), params: { material_type: 'raw_material' } },
          { id: 'out', label: t('inventory.outOfStock'), params: { in_stock: 'false' } },
        ]}
        keyExtractor={(m) => m.material_uuid}
        renderItem={(m) => {
          const colors = (m.material_type && TYPE_COLORS[m.material_type]) || OTHER_TYPE;
          const open = expanded.has(m.material_uuid);
          const outOfStock = m.on_hand <= EPS;
          const emptyCount = m.lots.filter((l) => Math.abs(l.current_quantity) < EPS).length;
          const withEmpty = showEmpty.has(m.material_uuid);
          const lots = withEmpty ? m.lots : m.lots.filter((l) => Math.abs(l.current_quantity) >= EPS);
          return (
            <View style={[styles.card, { borderStartColor: colors.edge }, outOfStock && styles.cardOut]}>
              <TouchableOpacity
                activeOpacity={0.7}
                onPress={() => flip(setExpanded, m.material_uuid)}
                testID={`material-${m.material_uuid}`}
                accessibilityState={{ expanded: open }}
              >
                <View style={styles.cardTop}>
                  <View style={styles.titleCol}>
                    <ThemedText style={styles.material} numberOfLines={1}>
                      {m.material_name}
                    </ThemedText>
                    <View style={styles.typeRow}>
                      <ThemedText style={[styles.badge, { backgroundColor: colors.bg, color: colors.fg }]}>
                        {typeLabel(m.material_type)}
                      </ThemedText>
                      {outOfStock && (
                        <ThemedText style={[styles.badge, styles.badgeGrey]}>{t('inventory.outOfStock')}</ThemedText>
                      )}
                    </View>
                  </View>
                  <ThemedText style={[styles.qty, m.on_hand < -EPS && styles.qtyNegative, outOfStock && styles.muted]}>
                    {qty(m.on_hand)}
                    {m.unit ? ` ${m.unit}` : ''}
                  </ThemedText>
                </View>

                <ThemedText style={styles.summaryLine} numberOfLines={1}>
                  {t('inventory.lotsSummary', { lots: m.lots_in_stock })}
                  {m.value != null
                    ? ` · ${money(m.value, ccy)}${m.value_partial ? '*' : ''}`
                    : m.lots_in_stock > 0
                      ? ` · ${t('inventory.costUnknown')}`
                      : ''}
                </ThemedText>
                <ThemedText style={styles.toggle}>
                  {open ? t('inventory.hideLots') : t('inventory.showLots')}
                </ThemedText>
              </TouchableOpacity>

              {open && (
                <View style={styles.lots}>
                  {lots.length === 0 ? (
                    <ThemedText style={styles.noLots}>{t('inventory.noLotsWithStock')}</ThemedText>
                  ) : (
                    lots.map((l) => renderLot(l, m.unit))
                  )}
                  {emptyCount > 0 && (
                    <TouchableOpacity onPress={() => flip(setShowEmpty, m.material_uuid)}>
                      <ThemedText style={styles.toggle}>
                        {withEmpty
                          ? t('inventory.hideEmptyLots')
                          : t('inventory.showEmptyLots', { count: emptyCount })}
                      </ThemedText>
                    </TouchableOpacity>
                  )}
                  {m.value_partial && <ThemedText style={styles.note}>{t('inventory.valuePartial')}</ThemedText>}
                </View>
              )}
            </View>
          );
        }}
      />
      <BottomNavigation activeTab="menu" onTabPress={() => router.replace('/(tabs)?tab=menu')} />
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  headerBlock: { marginBottom: 8, gap: 4 },
  card: {
    backgroundColor: '#fff',
    borderRadius: 12,
    borderStartWidth: 4,
    padding: 16,
    marginBottom: 12,
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.06,
    shadowRadius: 4,
    elevation: 2,
  },
  cardOut: { opacity: 0.75 },
  cardTop: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'flex-start', gap: 12 },
  titleCol: { flex: 1, gap: 6 },
  typeRow: { flexDirection: 'row', flexWrap: 'wrap', gap: 6 },
  material: { fontSize: 16, fontWeight: '600', color: '#1f2937' },
  qty: { fontSize: 18, fontWeight: '700', color: '#1f2937' },
  qtyNegative: { color: '#991b1b' },
  muted: { opacity: 0.5 },
  summaryLine: { fontSize: 13, opacity: 0.65, marginTop: 10 },
  toggle: { fontSize: 13, color: '#5469D4', fontWeight: '600', marginTop: 10 },
  lots: { marginTop: 8, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: '#e5e7eb' },
  lot: { paddingVertical: 10, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: '#f1f5f9' },
  lotTop: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center', gap: 8 },
  lotId: { flex: 1, fontSize: 13, fontWeight: '600', color: '#374151' },
  lotQty: { fontSize: 14, fontWeight: '700', color: '#1f2937' },
  ofOriginal: { fontSize: 12, fontWeight: '400', opacity: 0.55 },
  lotBottom: { flexDirection: 'row', alignItems: 'center', marginTop: 4 },
  costLine: { fontSize: 12, opacity: 0.55, marginTop: 4 },
  noLots: { fontSize: 13, opacity: 0.6, paddingVertical: 10 },
  note: { fontSize: 12, color: '#92400e', marginTop: 8 },
  badges: { flexDirection: 'row', flexWrap: 'wrap', gap: 6, alignItems: 'center' },
  badge: {
    fontSize: 11,
    lineHeight: 15,
    fontWeight: '600',
    // a pill sized to its text: stretched to the row's height, Android draws it as an oval
    alignSelf: 'flex-start',
    includeFontPadding: false,
    textAlignVertical: 'center',
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 999,
    overflow: 'hidden',
  },
  badgeNext: { backgroundColor: '#e0e7ff', color: '#3730a3' },
  badgeRed: { backgroundColor: '#fee2e2', color: '#991b1b' },
  badgeGrey: { backgroundColor: '#f3f4f6', color: '#4b5563' },
});
