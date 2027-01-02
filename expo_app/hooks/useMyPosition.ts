import { useEffect, useState } from 'react';
import * as Location from 'expo-location';
import { useIsFocused } from '@react-navigation/native';
import type { LatLng } from '@/utils/navigation';

const RETRY_MS = 3000;

/** Where the phone is while this screen is in front, or null. Never asks for
 *  permission: it waits for the screen's own request to be answered. */
export function useMyPosition(): LatLng | null {
  const isFocused = useIsFocused();
  const [at, setAt] = useState<LatLng | null>(null);

  useEffect(() => {
    if (!isFocused) return;
    let stopped = false;
    let sub: Location.LocationSubscription | null = null;
    let retry: ReturnType<typeof setTimeout> | null = null;
    // also after an error: expo-location ends the watch on any passing one
    const again = () => {
      if (!stopped) retry = setTimeout(start, RETRY_MS);
    };
    const start = async () => {
      try {
        const { granted } = await Location.getForegroundPermissionsAsync();
        if (stopped) return;
        if (!granted) return again();
        const watcher = await Location.watchPositionAsync(
          { accuracy: Location.Accuracy.High, timeInterval: 2000, distanceInterval: 3 },
          ({ coords }) => setAt({ latitude: coords.latitude, longitude: coords.longitude }),
          again,
        );
        if (stopped) watcher.remove();
        else sub = watcher;
      } catch {
        again(); // location services are off for now
      }
    };
    start();
    return () => {
      stopped = true;
      if (retry) clearTimeout(retry);
      sub?.remove();
    };
  }, [isFocused]);

  return at;
}
