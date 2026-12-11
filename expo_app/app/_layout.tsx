import { DarkTheme, DefaultTheme, ThemeProvider } from '@react-navigation/native';
import { QueryClientProvider } from '@tanstack/react-query';
import { useFonts } from 'expo-font';
import { Stack, useRouter, useSegments } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';
import { ActivityIndicator, Appearance, View } from 'react-native';
import 'react-native-reanimated';

import { useColorScheme } from '@/hooks/useColorScheme';
import { AuthProvider, useAuth } from '@/contexts/AuthContext';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { LocationTrackingProvider } from '@/contexts/LocationTrackingContext';
import { AccountUnverifiedNotice } from '@/components/AccountUnverifiedNotice';
import { KioskScreen } from '@/components/attendance/KioskScreen';
import { isKioskUser } from '@/utils/attendance';
import { AssistantFab } from '@/components/assistant/AssistantFab';
import { queryClient } from '@/utils/queryClient';

// Screens are designed for light mode only (white cards, dark text), so the app
// ignores the device's dark appearance. app.json's userInterfaceStyle does the
// same for native UI in store builds; this also covers dev clients built before it.
Appearance.setColorScheme('light');

function NavigationContent() {
  const { isAuthenticated, loading, isVerified, user } = useAuth();
  const segments = useSegments();
  const router = useRouter();

  useEffect(() => {
    if (loading) return;
    // the kiosk renders instead of the navigator, so there is nothing to route
    if (isAuthenticated && isKioskUser(user?.permission_scope)) return;

    // the screens a signed-out user may be on
    const inAuthGroup = segments[0] === 'login' || segments[0] === 'signup';

    if (!isAuthenticated && !inAuthGroup) {
      router.replace('/login');
    } else if (isAuthenticated && inAuthGroup) {
      router.replace('/(tabs)');
    }
  }, [isAuthenticated, loading, segments, user?.permission_scope]);

  if (loading) {
    return (
      <View style={{ flex: 1, justifyContent: 'center', alignItems: 'center' }}>
        <ActivityIndicator size="large" />
      </View>
    );
  }

  // An unverified company gets the notice INSTEAD of the navigator.
  //
  // This has to sit at the root. There are only two layouts in the app, and the
  // (tabs) group declares just `index` and `explore` — every module screen
  // (customers, trips, distribution, …) is a sibling of (tabs) on this Stack, so
  // a deep link like myapp://customers never passes through the tab layout. A
  // gate anywhere below here would be bypassable by exactly the deep links this
  // app is driven by.
  //
  // Rendering instead of redirecting also means no module screen ever mounts, so
  // none of their fetch-on-mount effects fire against an API that would 403.
  if (isAuthenticated && !isVerified) {
    return <AccountUnverifiedNotice />;
  }

  // The kiosk replaces the navigator for an HR user, for the same reason as the
  // notice above: no deep link can reach another screen. The device stands in
  // front of employees, so it must lead nowhere but the scan panel.
  if (isAuthenticated && isKioskUser(user?.permission_scope)) {
    return <KioskScreen />;
  }

  return (
    <View style={{ flex: 1 }}>
      <Stack>
        <Stack.Screen name="login" options={{ headerShown: false }} />
        <Stack.Screen name="signup" options={{ headerShown: false }} />
        <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
        {/* pushed on top of the current screen, so back returns to the same spot */}
        <Stack.Screen name="assistant" options={{ title: 'Karma Assistant', headerBackTitle: 'Back' }} />
        <Stack.Screen name="+not-found" />
      </Stack>
      {/* above every screen; hides itself when signed out, on login/signup, on
          the assistant screen, and when the build has no ASSISTANT_URL */}
      {isAuthenticated && <AssistantFab />}
    </View>
  );
}

export default function RootLayout() {
  const colorScheme = useColorScheme();
  const [loaded] = useFonts({
    SpaceMono: require('../assets/fonts/SpaceMono-Regular.ttf'),
  });

  if (!loaded) {
    return null;
  }

  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <LanguageProvider>
          <LocationTrackingProvider>
            <ThemeProvider value={colorScheme === 'dark' ? DarkTheme : DefaultTheme}>
              <NavigationContent />
              <StatusBar style="auto" />
            </ThemeProvider>
          </LocationTrackingProvider>
        </LanguageProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
}
