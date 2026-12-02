import * as Location from 'expo-location';

/** The backend's DeviceLocation: one GPS fix sent with the action it vouches for. */
export interface DeviceLocation {
  lat: number;
  lon: number;
  accuracy_m: number | null;
  // when the phone took the fix (ISO, UTC); a last-known position can be old
  recorded_at: string;
}

// a cold GPS fix can take long; an action waits at most this for a fresh one
export const ACTION_FIX_TIMEOUT_MS = 3000;

export function toDeviceLocation(pos: Location.LocationObject): DeviceLocation {
  return {
    lat: pos.coords.latitude,
    lon: pos.coords.longitude,
    accuracy_m: pos.coords.accuracy ?? null,
    recorded_at: new Date(pos.timestamp).toISOString(),
  };
}

/**
 * The phone's current position, or its last known one when a fresh fix does
 * not come within `timeoutMs`. Never prompts for permission and never throws:
 * no permission or no fix gives null, and the action goes ahead without it.
 */
export async function getDeviceFix(timeoutMs: number = ACTION_FIX_TIMEOUT_MS): Promise<DeviceLocation | null> {
  try {
    const { status } = await Location.getForegroundPermissionsAsync();
    if (status !== 'granted') return null;
    const pos =
      (await Promise.race([
        Location.getCurrentPositionAsync({ accuracy: Location.Accuracy.Balanced }),
        new Promise<null>((resolve) => setTimeout(() => resolve(null), timeoutMs)),
      ])) || (await Location.getLastKnownPositionAsync());
    return pos ? toDeviceLocation(pos) : null;
  } catch {
    return null;
  }
}
