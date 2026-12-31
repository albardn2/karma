import React, { useState } from 'react';
import { Alert, StyleSheet, TouchableOpacity, View } from 'react-native';
import { useRouter } from 'expo-router';
import { FilterChip } from '@/components/FilterChips';
import { PickerField } from '@/components/PickerField';
import { PlainScreen } from '@/components/PlainScreen';
import { SheetButton } from '@/components/SheetButton';
import { ThemedText } from '@/components/ThemedText';
import { useLanguage } from '@/contexts/LanguageContext';
import { useApiQuery } from '@/hooks/useApiQuery';
import { apiCall, apiErrorText, isOk } from '@/utils/api';
import { formatNumericDate, parseTs } from '@/utils/date';

type Scope = 'all' | 'type' | 'pick';
const TYPES = ['raw_material', 'prepared', 'product'];

interface OpenOrders {
  count: number;
  oldest: Array<{ uuid: string; created_at: string }>;
}

/** Start a stock count: a warehouse, and which materials to count in it. */
export default function StartStockCountScreen() {
  const router = useRouter();
  const { t } = useLanguage();
  const [warehouse, setWarehouse] = useState('');
  const [scope, setScope] = useState<Scope>('all');
  const [types, setTypes] = useState<string[]>([]);
  const [picked, setPicked] = useState<Array<{ uuid: string; name: string }>>([]);
  const [saving, setSaving] = useState(false);
  const { data: open } = useApiQuery<{ customer_orders: OpenOrders; purchase_orders: OpenOrders }>(
    '/stock-count/open-orders',
  );

  const ready = !!warehouse && (scope === 'all' || (scope === 'type' ? types.length > 0 : picked.length > 0));

  const start = async () => {
    setSaving(true);
    const res = await apiCall<{ uuid: string }>('/stock-count/', {
      method: 'POST',
      body: JSON.stringify({
        warehouse_uuid: warehouse,
        ...(scope === 'type' ? { material_types: types } : {}),
        ...(scope === 'pick' ? { material_uuids: picked.map((m) => m.uuid) } : {}),
      }),
    });
    setSaving(false);
    if (isOk(res.status) && res.data) router.replace(`/stock-counts/${res.data.uuid}`);
    else Alert.alert(t('form.saveFailed'), apiErrorText(res.error, t('form.tryAgain')));
  };

  const openLine = (label: string, orders?: OpenOrders) =>
    orders?.count ? (
      <ThemedText style={styles.warnText}>
        {label}
        {'\n'}
        {orders.oldest.map((o) => formatNumericDate(parseTs(o.created_at))).join(' · ')}
        {orders.count > orders.oldest.length ? ' …' : ''}
      </ThemedText>
    ) : null;

  return (
    <PlainScreen module="stock-counts" title={t('stockCount.start')}>
      <ThemedText style={styles.hint}>{t('stockCount.startHint')}</ThemedText>

      <ThemedText style={styles.label}>{t('inventory.warehouse')} *</ThemedText>
      <PickerField
        spec={{
          endpoint: '/warehouse/',
          itemsKey: 'warehouses',
          searchParam: 'name',
          label: (w) => w.name ?? '—',
          value: (w) => w.uuid,
        }}
        value={warehouse}
        onChange={setWarehouse}
        testID="count-warehouse"
      />

      <ThemedText style={styles.label}>{t('stockCount.what')}</ThemedText>
      <View style={styles.chips}>
        {(['all', 'type', 'pick'] as const).map((s) => (
          <FilterChip
            key={s}
            label={t(`stockCount.scope.${s}`)}
            active={scope === s}
            onPress={() => setScope(s)}
            testID={`count-scope-${s}`}
          />
        ))}
      </View>

      {scope === 'type' && (
        <View style={styles.chips}>
          {TYPES.map((type) => (
            <FilterChip
              key={type}
              label={t(`inventory.typeTab.${type}`)}
              active={types.includes(type)}
              onPress={() =>
                setTypes((p) => (p.includes(type) ? p.filter((x) => x !== type) : [...p, type]))
              }
              testID={`count-type-${type}`}
            />
          ))}
        </View>
      )}

      {scope === 'pick' && (
        <>
          {picked.map((m) => (
            <View key={m.uuid} style={styles.picked}>
              <ThemedText style={styles.pickedName}>{m.name}</ThemedText>
              <TouchableOpacity
                onPress={() => setPicked((p) => p.filter((x) => x.uuid !== m.uuid))}
                hitSlop={12}
                accessibilityLabel={`${t('stockCount.removePick')} ${m.name}`}
              >
                <ThemedText style={styles.remove}>✕</ThemedText>
              </TouchableOpacity>
            </View>
          ))}
          {/* one picker, emptied after each choice, so any number can be added */}
          <PickerField
            key={picked.length}
            spec={{
              endpoint: '/material/',
              itemsKey: 'materials',
              searchParam: 'name',
              label: (m) => m.name ?? '—',
              value: (m) => m.uuid,
              sublabel: (m) => m.sku || undefined,
            }}
            value=""
            onChange={(uuid, name) =>
              uuid && setPicked((p) => (p.some((m) => m.uuid === uuid) ? p : [...p, { uuid, name }]))
            }
            testID="count-pick"
          />
        </>
      )}

      {open && open.customer_orders.count + open.purchase_orders.count > 0 && (
        <View style={styles.warn} testID="open-orders">
          <ThemedText style={styles.warnTitle}>{t('stockCount.openOrdersTitle')}</ThemedText>
          {openLine(t('stockCount.openCustomer', { count: open.customer_orders.count }), open.customer_orders)}
          {openLine(t('stockCount.openPurchase', { count: open.purchase_orders.count }), open.purchase_orders)}
        </View>
      )}

      <SheetButton label={t('stockCount.start')} onPress={start} disabled={!ready} busy={saving} testID="count-start" />
    </PlainScreen>
  );
}

const styles = StyleSheet.create({
  hint: { fontSize: 13, opacity: 0.65, lineHeight: 19 },
  label: { fontSize: 14, fontWeight: '600', marginTop: 18, marginBottom: 8, opacity: 0.75 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8, marginBottom: 12 },
  picked: {
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: '#fff',
    borderRadius: 10,
    padding: 12,
    marginBottom: 8,
  },
  pickedName: { flex: 1, fontSize: 15, color: '#1f2937' },
  remove: { fontSize: 16, color: '#6b7280' },
  warn: { backgroundColor: '#fffbeb', borderRadius: 12, padding: 12, marginTop: 18, gap: 6 },
  warnTitle: { fontSize: 14, fontWeight: '700', color: '#92400e' },
  warnText: { fontSize: 13, lineHeight: 19, color: '#92400e' },
});
