import React from 'react';
import { Alert, ScrollView, StyleSheet, TouchableOpacity, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { ThemedText } from '@/components/ThemedText';
import { ThemedView } from '@/components/ThemedView';
import { AttendanceKiosk } from '@/components/attendance/AttendanceKiosk';
import { useAuth } from '@/contexts/AuthContext';
import { useLanguage } from '@/contexts/LanguageContext';
import { LANGUAGE_LABELS, type Lang } from '@/i18n/translations';

const LANGS: Lang[] = ['en', 'ar'];

/**
 * The whole app for an HR (kiosk) user: no menu, no navigation, only the scan
 * panel and today's list. Signing out is the single way off it.
 */
export function KioskScreen() {
  const insets = useSafeAreaInsets();
  const { logout } = useAuth();
  const { t, lang, setLang } = useLanguage();

  const confirmSignOut = () =>
    Alert.alert(t('hr.signOutTitle'), t('hr.signOutDescription'), [
      { text: t('common.cancel'), style: 'cancel' },
      { text: t('hr.signOut'), style: 'destructive', onPress: () => logout() },
    ]);

  return (
    <ThemedView style={[styles.container, { paddingTop: insets.top }]}>
      <View style={styles.topBar}>
        <ThemedText style={styles.title}>{t('hr.kioskTitle')}</ThemedText>
        <View style={styles.actions}>
          {LANGS.map((l) => (
            <TouchableOpacity
              key={l}
              style={[styles.langChip, lang === l && styles.langChipActive]}
              onPress={() => setLang(l)}
              testID={`kiosk-lang-${l}`}
            >
              <ThemedText style={[styles.langText, lang === l && styles.langTextActive]}>
                {LANGUAGE_LABELS[l]}
              </ThemedText>
            </TouchableOpacity>
          ))}
          <TouchableOpacity onPress={confirmSignOut} hitSlop={8} testID="kiosk-sign-out">
            <ThemedText style={styles.signOut}>{t('hr.signOut')}</ThemedText>
          </TouchableOpacity>
        </View>
      </View>
      <ScrollView
        contentContainerStyle={[styles.body, { paddingBottom: 24 + insets.bottom }]}
        keyboardShouldPersistTaps="always"
      >
        <AttendanceKiosk />
      </ScrollView>
    </ThemedView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: '#f1f5f9' },
  topBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: 20,
    paddingVertical: 12,
    gap: 12,
  },
  title: { fontSize: 20, fontWeight: '700', color: '#111827' },
  actions: { flexDirection: 'row', alignItems: 'center', gap: 8 },
  langChip: { paddingHorizontal: 10, paddingVertical: 5, borderRadius: 8, backgroundColor: '#e2e8f0' },
  langChipActive: { backgroundColor: '#5469D4' },
  langText: { fontSize: 12, color: '#334155' },
  langTextActive: { color: '#fff', fontWeight: '600' },
  signOut: { fontSize: 13, color: '#6b7280', marginStart: 4 },
  body: { paddingHorizontal: 20, paddingTop: 4, maxWidth: 820, width: '100%', alignSelf: 'center' },
});
