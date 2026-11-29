import React, { useState } from 'react';
import { ScrollView, StyleSheet, TouchableOpacity, View } from 'react-native';
import { Stack, useRouter } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { ThemedText } from '@/components/ThemedText';
import { ThemedView } from '@/components/ThemedView';
import { ModuleGuard } from '@/components/ModuleGuard';
import { FilterChip } from '@/components/FilterChips';
import { AttendanceKiosk } from '@/components/attendance/AttendanceKiosk';
import { AttendanceAnalytics } from '@/components/attendance/AttendanceAnalytics';
import { useAuth } from '@/contexts/AuthContext';
import { useLanguage } from '@/contexts/LanguageContext';
import { BACK_GLYPH } from '@/utils/rtl';

type Tab = 'kiosk' | 'analytics';

/**
 * The HR module as an admin sees it: the kiosk, plus attendance analytics. HR
 * (kiosk) users never reach this screen; the root layout shows them the kiosk alone.
 */
export default function HrScreen() {
  const router = useRouter();
  const insets = useSafeAreaInsets();
  const { t } = useLanguage();
  const { isAdmin } = useAuth();
  const [tab, setTab] = useState<Tab>('kiosk');

  return (
    <ModuleGuard module="hr">
      <ThemedView style={[styles.container, { paddingTop: insets.top }]}>
        <Stack.Screen options={{ headerShown: false }} />
        <View style={styles.topBar}>
          <TouchableOpacity onPress={() => router.back()} hitSlop={12} testID="hr-back">
            <ThemedText style={styles.back}>{BACK_GLYPH}</ThemedText>
          </TouchableOpacity>
          <ThemedText style={styles.topTitle}>{t('menu.hr')}</ThemedText>
          <View style={styles.backSpacer} />
        </View>
        {isAdmin && (
          <View style={styles.tabs}>
            <FilterChip label={t('hr.tabKiosk')} active={tab === 'kiosk'} onPress={() => setTab('kiosk')}
                        testID="hr-tab-kiosk" />
            <FilterChip label={t('hr.tabAnalytics')} active={tab === 'analytics'}
                        onPress={() => setTab('analytics')} testID="hr-tab-analytics" />
          </View>
        )}
        <ScrollView
          contentContainerStyle={[styles.body, { paddingBottom: 40 + insets.bottom }]}
          keyboardShouldPersistTaps="handled"
        >
          {tab === 'analytics' && isAdmin ? <AttendanceAnalytics /> : <AttendanceKiosk />}
        </ScrollView>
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
  tabs: { flexDirection: 'row', gap: 8, paddingHorizontal: 20, paddingBottom: 10 },
  body: { paddingHorizontal: 20, paddingTop: 6 },
});
