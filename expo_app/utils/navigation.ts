/**
 * Geometry for the driver's navigation view: where the van is along the road
 * path to the current stop, and whether it has left that path.
 *
 * Pure on purpose, so the rules a driver depends on can be tested without a map
 * or a GPS. Distances use a flat projection around the van, which is accurate to
 * well under a metre over the few hundred metres these decisions look at.
 */
export interface LatLng {
  latitude: number;
  longitude: number;
}

/** Close enough to the customer to call it arrived; a stop's pin is often the
 *  building, not the kerb the van parks at. */
export const ARRIVED_M = 60;
/** Further from the path than this counts as off it. Wide enough for a dual
 *  carriageway drawn as one line plus normal city GPS drift. */
export const OFF_ROUTE_M = 60;
/** Below this speed (m/s) a GPS heading is noise, and the map would spin while parked. */
export const MIN_HEADING_SPEED = 1.5;

const M_PER_DEG = 111320;
const rad = (d: number) => (d * Math.PI) / 180;

/** metres east / north of `origin` */
const offset = (origin: LatLng, p: LatLng) => ({
  x: (p.longitude - origin.longitude) * M_PER_DEG * Math.cos(rad(origin.latitude)),
  y: (p.latitude - origin.latitude) * M_PER_DEG,
});

export function distanceM(a: LatLng, b: LatLng): number {
  const h =
    Math.sin(rad(b.latitude - a.latitude) / 2) ** 2 +
    Math.cos(rad(a.latitude)) * Math.cos(rad(b.latitude)) * Math.sin(rad(b.longitude - a.longitude) / 2) ** 2;
  return 2 * 6371008.8 * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** compass bearing from a to b, 0-360 */
export function bearing(a: LatLng, b: LatLng): number {
  const { x, y } = offset(a, b);
  return ((Math.atan2(x, y) * 180) / Math.PI + 360) % 360;
}

/** server [lat, lon] pairs -> map points, dropping anything unusable */
export function toPath(pairs: unknown): LatLng[] {
  if (!Array.isArray(pairs)) return [];
  return pairs
    .filter(
      (p) =>
        Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[1]) &&
        Math.abs(p[0]) <= 90 && Math.abs(p[1]) <= 180,
    )
    .map((p) => ({ latitude: p[0], longitude: p[1] }));
}

export interface PathProgress {
  /** metres between the van and the nearest point of the path */
  offPathM: number;
  /** what is left to drive: the nearest point, then the rest of the path */
  remaining: LatLng[];
  remainingM: number;
}

/** Where `here` is along `path`; null when there is no path to be on. */
export function progressAlong(path: LatLng[], here: LatLng): PathProgress | null {
  if (path.length < 2) return null;
  let best = { d: Infinity, i: 0, point: path[0] };
  for (let i = 0; i < path.length - 1; i++) {
    const a = offset(here, path[i]);
    const b = offset(here, path[i + 1]);
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const len2 = dx * dx + dy * dy;
    const k = len2 === 0 ? 0 : Math.max(0, Math.min(1, -(a.x * dx + a.y * dy) / len2));
    const d = Math.hypot(a.x + k * dx, a.y + k * dy);
    if (d < best.d) {
      best = {
        d,
        i,
        point: {
          latitude: path[i].latitude + k * (path[i + 1].latitude - path[i].latitude),
          longitude: path[i].longitude + k * (path[i + 1].longitude - path[i].longitude),
        },
      };
    }
  }
  const remaining = [best.point, ...path.slice(best.i + 1)];
  let remainingM = 0;
  for (let i = 0; i < remaining.length - 1; i++) remainingM += distanceM(remaining[i], remaining[i + 1]);
  return { offPathM: best.d, remaining, remainingM };
}

/** The way the road goes over its next `lookM` metres, or null without a road. The
 *  first segment alone will not do: it can be a metre long and point anywhere. */
export function roadBearing(remaining: LatLng[], lookM = 40): number | null {
  if (remaining.length < 2) return null;
  const ahead = remaining.find((p) => distanceM(remaining[0], p) >= lookM) ?? remaining[remaining.length - 1];
  return bearing(remaining[0], ahead);
}

/** A poor fix must not read as leaving the road, so its own error widens the limit. */
export function isOffRoute(offPathM: number, accuracyM: number | null | undefined): boolean {
  return offPathM > Math.max(OFF_ROUTE_M, (accuracyM ?? 0) * 1.5);
}

/** The heading to turn the map to, or null to leave it as it is (parked, or no
 *  heading: iOS reports -1 and Android 0 with no speed). */
export function usableHeading(heading: number | null | undefined, speed: number | null | undefined): number | null {
  if (heading == null || heading < 0 || speed == null || speed < MIN_HEADING_SPEED) return null;
  return heading;
}

/** Rounded for a glance: 10 m steps, then 0.1 km, then whole km. */
export function roundDistance(m: number): { unit: 'm' | 'km'; value: string } {
  const tens = Math.round(m / 10) * 10;
  if (tens < 1000) return { unit: 'm', value: String(tens) };
  return { unit: 'km', value: m < 10000 ? (m / 1000).toFixed(1) : String(Math.round(m / 1000)) };
}

/** The compass reading to use: true north, or magnetic north while the phone does not
 *  know where it is (it then reports true north as -1). */
export function compassHeading(h: { trueHeading: number; magHeading: number }): number | null {
  if (h.trueHeading >= 0) return h.trueHeading;
  return h.magHeading >= 0 ? h.magHeading : null;
}

/** One step of a smooth turn, the short way round; `from` itself once it is there, so
 *  that nothing redraws while the phone is held still. */
export function turnToward(from: number, to: number, share = 0.35): number {
  const turn = ((((to - from) % 360) + 540) % 360) - 180;
  if (Math.abs(turn) < 1) return from;
  return (from + turn * share + 360) % 360;
}
