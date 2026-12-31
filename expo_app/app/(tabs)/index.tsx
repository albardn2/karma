import React, { useCallback, useEffect, useState, useMemo } from 'react';
import { Platform, RefreshControl } from 'react-native';
import { StyleSheet, ScrollView, TouchableOpacity, View, Alert } from 'react-native';
import { useQueryClient } from '@tanstack/react-query';
import { usePullToRefresh } from '@/hooks/usePullToRefresh';
import { API_QUERY_ROOT } from '@/utils/queryClient';
import { useAuth } from '@/contexts/AuthContext';
import { ThemedText } from '@/components/ThemedText';
import { ThemedView } from '@/components/ThemedView';
import { HomeDashboards } from '@/components/HomeDashboards';
import { BottomNavigation } from '@/components/layout/BottomNavigation';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { useRouter, useLocalSearchParams } from 'expo-router';
import { useLanguage } from '@/contexts/LanguageContext';
import { Lang, LANGUAGE_LABELS } from '@/i18n/translations';
import { useCanOpenTrips, useGrantedModules } from '@/hooks/useModuleAccess';
import { rememberTabForReload, takeTabAfterReload } from '@/utils/tabAfterReload';

interface MenuItem {
  id: number;
  titleKey: string;
  icon: string;
  section: string;
  color: string;
  adminOnly?: boolean;
  /**
   * Platform-owner only. Separate from adminOnly because `isAdmin` is true for a tenant
   * admin as well as the platform owner, and this must not be: the super-admin routes
   * 403 a tenant admin, so showing them the tile would offer a screen that cannot load.
   */
  superAdminOnly?: boolean;
  /** Menu-module id this tile needs, matching the ids in the backend's MODULES. */
  module: string;
}

const ALL_MENU_ITEMS: MenuItem[] = [
  { id: 17, titleKey: 'menu.dashboards', icon: '📊', section: 'dashboards', color: '#334155', module: 'dashboard' },
  { id: 1, titleKey: 'menu.customers', icon: '👥', section: 'customers', color: '#5469D4', module: 'customers' },
  { id: 2, titleKey: 'menu.customerOrders', icon: '📋', section: 'customer_orders', color: '#e74c3c', module: 'customer-orders' },
  { id: 3, titleKey: 'menu.distribution', icon: '🚚', section: 'distribution', color: '#16a34a', module: 'workflow-execution' },
  { id: 4, titleKey: 'menu.trips', icon: '🗺️', section: 'trips', color: '#d97706', module: 'trips' },
  { id: 5, titleKey: 'menu.inventory', icon: '📦', section: 'inventory', color: '#0891b2', module: 'inventory' },
  { id: 6, titleKey: 'menu.materials', icon: '🧱', section: 'materials', color: '#7c3aed', module: 'materials' },
  { id: 7, titleKey: 'menu.payments', icon: '💵', section: 'payments', color: '#16a34a', module: 'payments' },
  { id: 8, titleKey: 'menu.inventoryEvents', icon: '🔄', section: 'inventory_events', color: '#0284c7', module: 'inventory-events' },
  { id: 27, titleKey: 'menu.stockCounts', icon: '✅', section: 'stock_counts', color: '#15803d', module: 'stock-counts' },
  { id: 9, titleKey: 'menu.vendors', icon: '🏭', section: 'vendors', color: '#b45309', module: 'vendors' },
  { id: 10, titleKey: 'menu.warehouses', icon: '🏬', section: 'warehouses', color: '#0f766e', module: 'warehouses' },
  { id: 11, titleKey: 'menu.employees', icon: '🧑‍🔧', section: 'employees', color: '#be185d', module: 'employees' },
  { id: 26, titleKey: 'menu.hr', icon: '🪪', section: 'hr', color: '#0e7490', module: 'hr' },
  { id: 12, titleKey: 'menu.vehicles', icon: '🚐', section: 'vehicles', color: '#4338ca', module: 'vehicles' },
  { id: 13, titleKey: 'menu.financialAccounts', icon: '🏦', section: 'financial_accounts', color: '#065f46', module: 'financial-accounts' },
  { id: 14, titleKey: 'menu.expenses', icon: '🧾', section: 'expenses', color: '#c2410c', module: 'expenses' },
  { id: 15, titleKey: 'menu.payouts', icon: '💸', section: 'payouts', color: '#9f1239', module: 'payouts' },
  { id: 16, titleKey: 'menu.purchaseOrders', icon: '📥', section: 'purchase_orders', color: '#1d4ed8', module: 'purchase-orders' },
  { id: 18, titleKey: 'menu.pricing', icon: '🏷️', section: 'pricing', color: '#7c2d12', module: 'pricing' },
  { id: 19, titleKey: 'menu.serviceAreas', icon: '🗺️', section: 'service_areas', color: '#0369a1', module: 'service-areas' },
  { id: 20, titleKey: 'menu.transactions', icon: '🔁', section: 'transactions', color: '#155e75', module: 'transactions' },
  { id: 21, titleKey: 'menu.processes', icon: '🏭', section: 'processes', color: '#6d28d9', module: 'processes' },
  { id: 22, titleKey: 'menu.liveMap', icon: '📍', section: 'live-map', color: '#be123c', module: 'live-map' },
  { id: 23, titleKey: 'menu.exchangeRates', icon: '💱', section: 'exchange-rates', color: '#0f766e', module: 'exchange-rates' },
  { id: 24, titleKey: 'menu.superAdmin', icon: '🛠️', section: 'super-admin', color: '#1f2937', module: '', superAdminOnly: true },
  // module: '' rather than 'users' — the backend has a `users` id in MODULES but nothing
  // can grant it (RESOURCES has no `auth` entry by design, because user management stays
  // admin-only), so gating on it would hide the tile from everyone. adminOnly is the real
  // gate and matches the routes, which accept an admin or the platform owner.
  { id: 25, titleKey: 'menu.users', icon: '👤', section: 'users', color: '#a21caf', module: '', adminOnly: true },
];

const LANGS: Lang[] = ['en', 'ar'];

// The sections field crew may see. Distribution is the trip flow itself; the price list
// is part of doing that job — a rep standing in a shop taking an order needs the price,
// and before this they were expected to remember it.
//
// This is an allowlist of SECTIONS, not a widening of permissions. Every entry still
// passes through the module filter below, so revoking `pricing` from a driver removes
// the tile exactly as revoking Distribution does. Anything not listed here stays hidden
// from field crew no matter what their API grants say — which is the whole point of the
// cap, and also the trap it set: a new tile is invisible to drivers and reps unless it
// is named here, however generous their permissions are.
const FIELD_SECTIONS = new Set(['distribution', 'pricing', 'customer_orders']);

// Field crews only work the trip flow, so their menu is capped at Distribution — capped,
// not fixed: it is still subject to the module filter below, so revoking Distribution
// from a driver empties their menu rather than being quietly ignored.
//
// sales_associate is here because a sales associate IS field crew — the rep visiting
// shops — and leaving it out would have handed them the full menu instead of the
// focused one `sales` gets.
//
// sales_manager is deliberately NOT here. A manager wants the wider menu, and that is
// the one place the two new sales roles genuinely differ: their API permissions are
// identical, their app menu is not.
//
// warehouse_keeper is not field crew either, and does not need to be listed: its
// preset grants none of the modules below, so the module filter leaves it with an
// empty menu — which is the honest answer, since the app is a distribution tool and
// its permissions deny customers, orders and trips outright.
//
// The cap is for people who follow their role. Once an admin customises someone's
// checklist, the checklist is the menu: capping it as well meant ticking a module for
// a driver did nothing in the app, with no sign of why.
const FIELD_ROLES = new Set(['sales', 'sales_associate', 'driver']);

export default function HomeScreen() {
  // isAdmin here is for the Account-section row below; the menu filter derives its own
  // from `scopes` inside the useMemo, which also needs the superuser distinction
  const { user, logout, isAdmin } = useAuth();
  const { t, lang, setLang } = useLanguage();
  const router = useRouter();
  // modules navigate back here with ?tab=menu so the menu view is restored
  const { tab } = useLocalSearchParams<{ tab?: string }>();
  const [activeTab, setActiveTab] = useState<'home' | 'menu'>(tab === 'menu' ? 'menu' : 'home');

  useEffect(() => {
    takeTabAfterReload().then((restored) => {
      if (restored) setActiveTab(restored);
    });
  }, []);
  const insets = useSafeAreaInsets();

  const granted = useGrantedModules();
  const canOpenTrips = useCanOpenTrips();
  const customised = user?.has_custom_permissions === true;

  const menuItems: MenuItem[] = useMemo(() => {
    const scopes: string[] = (user?.permission_scope || '')
      .split(',')
      .map((s: string) => s.trim())
      .filter(Boolean);
    const fieldOnly = scopes.length > 0 && scopes.every((s) => FIELD_ROLES.has(s));
    const isAdmin = scopes.includes('admin') || scopes.includes('superuser');
    // deliberately NOT isAdmin: a tenant admin is refused by the super-admin routes
    const isSuperAdmin = scopes.includes('superuser');

    // Show only what this user's permissions will actually answer. The menu was
    // role-name-driven alone, so a role whose preset denies a resource was still
    // offered its tile: a warehouse keeper was shown Customers, and tapping it lands
    // on a screen whose every request 403s. Operator and operation_manager were being
    // offered Customer Orders on the same footing, which their presets also deny.
    //
    // Same rule as the web sidebar: the user's own grants intersected with the
    // account's feature cap, with null meaning unrestricted (admins, platform owner).
    return ALL_MENU_ITEMS.filter((i) => {
      // Field crew work the trip flow alone. This narrows the menu, it does not widen
      // it: an admin who revokes Distribution from a driver must actually lose the
      // tile. Returning early here instead — as this did — made the field menu an
      // override rather than an intersection, so a driver's menu was the one thing in
      // the app the console could never change.
      if (fieldOnly && !customised && !FIELD_SECTIONS.has(i.section)) return false;
      if (i.adminOnly && !isAdmin) return false;
      if (i.module === 'trips') return canOpenTrips;
      if (i.superAdminOnly && !isSuperAdmin) return false;
      // a tile with no module is gated by scope alone — the platform-owner console has
      // no MODULES entry because it is not a tenant feature an account could be granted
      if (!i.module) return true;
      return granted ? granted.includes(i.module) : true;
    });
  }, [user?.permission_scope, granted, canOpenTrips, customised]);

  const handleLogout = () => {
    Alert.alert(
      t('menu.logout'),
      t('menu.logoutConfirm'),
      [
        { text: t('common.cancel'), style: 'cancel' },
        {
          text: t('menu.logout'),
          style: 'destructive',
          onPress: () => logout()
        },
      ]
    );
  };

  // Every tile's route is its section with underscores swapped for hyphens — verified
  // against all sixteen branches this replaced, which were mechanically identical. The
  // tile list is now the only place a module is declared, so a new one cannot be added
  // to the menu and then silently fail to navigate.
  const handleMenuPress = (item: MenuItem) => {
    router.push(`/${item.section.replace(/_/g, '-')}` as never);
  };

  const bottomPadding = useMemo(() => 
    Platform.OS === 'ios' 
      ? 60 + Math.max(insets.bottom, 8)
      : 68,
    [insets.bottom]
  );

  // the Home panels are embedded and have no scroller of their own, so one pull here
  // refetches every one of them that is on screen
  const queryClient = useQueryClient();
  const refetchPanels = useCallback(
    () => queryClient.refetchQueries({ queryKey: [API_QUERY_ROOT], type: 'active' }),
    [queryClient],
  );
  const { refreshing, onRefresh } = usePullToRefresh(refetchPanels);

  return (
    <ThemedView style={[styles.container, { paddingTop: insets.top }]}>
      <ScrollView
        // one scroller for both tabs; re-keyed per tab so each opens at its top rather
        // than at the offset the other tab was left at
        key={activeTab}
        style={styles.scrollView}
        contentContainerStyle={[styles.scrollContent, { paddingBottom: bottomPadding }]}
        showsVerticalScrollIndicator={false}
        refreshControl={
          activeTab === 'home' ? (
            <RefreshControl refreshing={refreshing} onRefresh={onRefresh} />
          ) : undefined
        }
      >
        {activeTab === 'home' ? (
          // Home: the role's dashboards stacked (falls back to the old welcome
          // screen when the role has none) — the app twin of the web "/" feed
          <HomeDashboards />
        ) : (
          <View style={styles.menuContainer}>
            <View style={styles.menuSection}>
              <View style={styles.menuHeader}>
                <ThemedText style={styles.menuTitle}>{t('menu.modules')}</ThemedText>
              </View>

              <View style={styles.menuGrid}>
                {/* A role whose permissions cover none of the tiles above — a
                    warehouse keeper, say — would otherwise land on a blank screen
                    with no way to tell a missing grant from a broken app. */}
                {menuItems.length === 0 && (
                  <ThemedText style={styles.emptyMenu} testID="menu-empty">
                    {t('menu.nothingAvailable')}
                  </ThemedText>
                )}
                {menuItems.map((item) => (
                  <TouchableOpacity
                    key={item.id}
                    style={styles.menuItem}
                    onPress={() => handleMenuPress(item)}
                    activeOpacity={0.7}
                  >
                    <View style={styles.moduleIcon}>
                      <ThemedText style={styles.moduleIconText}>{item.icon}</ThemedText>
                    </View>
                    <ThemedText style={styles.moduleTitle}>{t(item.titleKey)}</ThemedText>
                  </TouchableOpacity>
                ))}
              </View>
            </View>

            <View style={styles.menuSection}>
              <View style={styles.menuHeader}>
                <ThemedText style={styles.menuTitle}>{t('menu.account')}</ThemedText>
              </View>

              <View style={styles.accountItems}>
                {/* The company's own subscription and bill. A row here rather than a tile
                    in the grid above: it is not a module — there is no account, billing or
                    settings id anywhere in the backend MODULES registry — and it belongs
                    beside the other two account-level controls. Gated on isAdmin, not on a
                    module, because the admin of a tenant whose feature set is capped still
                    gets a 200 from this route and most needs to read their bill. */}
                {isAdmin && (
                  <TouchableOpacity
                    style={styles.accountItem}
                    onPress={() => router.push('/account-settings')}
                    activeOpacity={0.7}
                    testID="menu-account-settings"
                  >
                    <View style={styles.accountContent}>
                      <ThemedText style={styles.languageLabel}>
                        {t('menu.accountSettings')}
                      </ThemedText>
                    </View>
                  </TouchableOpacity>
                )}

                {/* preferred language — persisted to the user profile */}
                <View style={styles.accountItem}>
                  <View style={styles.accountContent}>
                    <ThemedText style={styles.languageLabel}>{t('menu.language')}</ThemedText>
                    <View style={styles.langRow}>
                      {LANGS.map((l) => (
                        <TouchableOpacity
                          key={l}
                          style={[styles.langChip, lang === l && styles.langChipActive]}
                          onPress={async () => {
                            await rememberTabForReload('menu');
                            await setLang(l);
                          }}
                          testID={`lang-${l}`}
                        >
                          <ThemedText style={[styles.langChipText, lang === l && styles.langChipTextActive]}>
                            {LANGUAGE_LABELS[l]}
                          </ThemedText>
                        </TouchableOpacity>
                      ))}
                    </View>
                  </View>
                </View>

                <TouchableOpacity
                  style={styles.accountItem}
                  onPress={handleLogout}
                  activeOpacity={0.7}
                >
                  <View style={styles.accountContent}>
                    <ThemedText style={styles.logoutTitle}>{t('menu.logout')}</ThemedText>
                  </View>
                </TouchableOpacity>
              </View>
            </View>
          </View>
        )}
      </ScrollView>

      <BottomNavigation activeTab={activeTab} onTabPress={setActiveTab} />
    </ThemedView>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    backgroundColor: '#f1f5f9',
  },
  scrollView: {
    flex: 1,
  },
  scrollContent: {
    flexGrow: 1,
  },
  menuContainer: {
    flex: 1,
    backgroundColor: '#f1f5f9',
  },
  menuSection: {
    padding: 20,
  },
  menuHeader: {
    alignItems: 'flex-start',
    marginBottom: 24,
  },
  menuTitle: {
    fontSize: 20,
    fontWeight: '700',
    color: '#1f2937',
    textAlign: 'left',
  },
  menuGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
  },
  emptyMenu: {
    fontSize: 15,
    opacity: 0.6,
    textAlign: 'center',
    paddingHorizontal: 24,
    paddingVertical: 32,
    lineHeight: 22,
  },
  menuItem: {
    width: '47%',
    backgroundColor: '#ffffff',
    borderRadius: 12,
    padding: 20,
    marginBottom: 16,
    alignItems: 'center',
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.1,
    shadowRadius: 4,
    elevation: 3,
  },
  moduleIcon: {
    width: 48,
    height: 48,
    borderRadius: 24,
    backgroundColor: '#f3f4f6',
    justifyContent: 'center',
    alignItems: 'center',
    marginBottom: 12,
  },
  moduleIconText: {
    fontSize: 20,
  },
  moduleTitle: {
    fontSize: 14,
    fontWeight: '600',
    color: '#1f2937',
    textAlign: 'center',
  },
  accountItems: {
    backgroundColor: '#ffffff',
    borderRadius: 16,
    overflow: 'hidden',
    shadowColor: '#000',
    shadowOffset: { width: 0, height: 2 },
    shadowOpacity: 0.1,
    shadowRadius: 4,
    elevation: 3,
  },
  accountItem: {
    flexDirection: 'row',
    alignItems: 'center',
    padding: 16,
    borderBottomWidth: 1,
    borderBottomColor: '#f3f4f6',
  },
  accountContent: {
    flex: 1,
  },
  logoutTitle: {
    fontSize: 16,
    fontWeight: '600',
    color: '#ef4444',
    textAlign: 'center',
  },
  languageLabel: {
    fontSize: 15,
    fontWeight: '600',
    color: '#1f2937',
    marginBottom: 10,
  },
  langRow: {
    flexDirection: 'row',
    gap: 10,
  },
  langChip: {
    flex: 1,
    paddingVertical: 10,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: 'rgba(0,0,0,0.12)',
    alignItems: 'center',
  },
  langChipActive: {
    backgroundColor: '#5469D4',
    borderColor: '#5469D4',
  },
  langChipText: {
    fontSize: 14,
    color: '#374151',
    fontWeight: '600',
  },
  langChipTextActive: {
    color: '#fff',
  },
});
