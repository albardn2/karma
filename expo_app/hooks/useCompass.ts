import { useEffect, useRef, useState } from 'react';
import * as Location from 'expo-location';
import { useIsFocused } from '@react-navigation/native';
import { compassHeading, turnToward } from '@/utils/navigation';

const STEP_MS = 60;
const RETRY_MS = 3000;

/**
 * The way the top of the phone points, in degrees from north, or null while that is
 * not known (no compass, or no location permission). Only runs on the screen in front.
 *
 * Readings jump by a few degrees, so the value glides to the latest one. It does so on
 * a timer, not per reading: the phone stops sending them once it is held still, which
 * would leave the value short of where the phone really points.
 */
export function useCompass(): number | null {
  const isFocused = useIsFocused();
  const [shown, setShown] = useState<number | null>(null);
  const latest = useRef<number | null>(null);

  useEffect(() => {
    if (!isFocused) return;
    let stopped = false;
    let sub: Location.LocationSubscription | null = null;
    let retry: ReturnType<typeof setTimeout> | null = null;
    const again = () => {
      if (!stopped) retry = setTimeout(start, RETRY_MS);
    };
    const start = async () => {
      try {
        // never asks: the screens do. Until it is granted Android sends nothing at all.
        const { granted } = await Location.getForegroundPermissionsAsync();
        if (stopped) return;
        if (!granted) return again();
        const watcher = await Location.watchHeadingAsync((h) => {
          const next = compassHeading(h);
          if (next != null) latest.current = next;
        });
        if (stopped) watcher.remove();
        else sub = watcher;
      } catch {
        // a phone without a compass: the caller falls back to the direction of travel
      }
    };
    start();
    const timer = setInterval(() => {
      const to = latest.current;
      if (to != null) setShown((from) => (from == null ? to : turnToward(from, to)));
    }, STEP_MS);
    return () => {
      stopped = true;
      if (retry) clearTimeout(retry);
      clearInterval(timer);
      sub?.remove();
    };
  }, [isFocused]);

  return shown;
}
