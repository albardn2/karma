import React from 'react';
import { StyleSheet, TouchableOpacity, View } from 'react-native';
import { useRouter } from 'expo-router';
import { ModuleListScreen } from '@/components/ModuleListScreen';
import { StockCountHead, StockCountStatus } from '@/components/StockCountStatus';
import { ThemedText } from '@/components/ThemedText';
import { BottomNavigation } from '@/components/layout/BottomNavigation';
import { useLanguage } from '@/contexts/LanguageContext';
import { useHasEndpoint } from '@/hooks/useModuleAccess';
import { formatMonthDayTime, parseTs } from '@/utils/date';

/** Stock counts: what is on the shelf, checked against the books. */
export default function StockCountsScreen() {
  const router = useRouter();
  const { t } = useLanguage();
  const canStart = useHasEndpoint('stock_count', 'create');

  return (
    <View style={styles.screen}>
      <ModuleListScreen<StockCountHead>
        module="stock-counts"
        title={t('menu.stockCounts')}
        endpoint="/stock-count/"
        itemsKey="stock_counts"
        filters={(['open', 'posted', 'reversed', 'cancelled'] as const).map((s) => ({
          id: s,
          label: t(`stockCount.status.${s}`),
          params: { status: s },
        }))}
        onCreate={canStart ? () => router.push('/stock-counts/create') : undefined}
        keyExtractor={(c) => c.uuid}
        renderItem={(c) => (
          <TouchableOpacity
            style={styles.row}
            onPress={() => router.push(`/stock-counts/${c.uuid}`)}
            testID={`count-${c.uuid}`}
          >
            <View style={styles.left}>
              <ThemedText style={styles.name} numberOfLines={1}>
                {c.warehouse_name}
              </ThemedText>
              <ThemedText style={styles.meta}>
                {t('stockCount.progress', { counted: c.counted_lines, total: c.total_lines })}
              </ThemedText>
              <ThemedText style={styles.meta} numberOfLines={1}>
                {[formatMonthDayTime(parseTs(c.created_at)), c.created_by_name].filter(Boolean).join(' · ')}
              </ThemedText>
            </View>
            <StockCountStatus status={c.status} />
          </TouchableOpacity>
        )}
      />
      <BottomNavigation activeTab="menu" onTabPress={() => router.replace('/(tabs)?tab=menu')} />
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 12 },
  left: { flex: 1 },
  name: { fontSize: 15, fontWeight: '600', color: '#1f2937' },
  meta: { fontSize: 12, opacity: 0.6, marginTop: 2 },
});
