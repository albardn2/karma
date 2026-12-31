import type { NavigationMapProps } from '@/components/NavigationMap';

// react-native-maps has no web support and the trip screen does not offer
// navigation there; this only keeps the native import out of the web bundle.
export function NavigationMap(_props: NavigationMapProps) {
  return null;
}
