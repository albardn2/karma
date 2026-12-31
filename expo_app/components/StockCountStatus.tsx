import React from 'react';
import { StyleSheet } from 'react-native';
import { ThemedText } from '@/components/ThemedText';
import { useLanguage } from '@/contexts/LanguageContext';

export interface StockCountHead {
  uuid: string;
  created_at: string;
  created_by_name: string | null;
  warehouse_name: string | null;
  status: 'open' | 'posted' | 'reversed' | 'cancelled';
  posted_at: string | null;
  posted_by_name: string | null;
  total_lines: number;
  counted_lines: number;
}

const COLORS: Record<StockCountHead['status'], { backgroundColor: string; color: string }> = {
  open: { backgroundColor: '#dbeafe', color: '#1e40af' },
  posted: { backgroundColor: '#dcfce7', color: '#166534' },
  reversed: { backgroundColor: '#fef3c7', color: '#92400e' },
  cancelled: { backgroundColor: '#f3f4f6', color: '#4b5563' },
};

export function StockCountStatus({ status }: { status: StockCountHead['status'] }) {
  const { t } = useLanguage();
  return (
    <ThemedText style={[styles.badge, COLORS[status]]} testID="count-status">
      {t(`stockCount.status.${status}`)}
    </ThemedText>
  );
}

const styles = StyleSheet.create({
  badge: {
    alignSelf: 'flex-start',
    fontSize: 11,
    lineHeight: 15,
    fontWeight: '600',
    paddingHorizontal: 8,
    paddingVertical: 3,
    borderRadius: 999,
    overflow: 'hidden',
  },
});
