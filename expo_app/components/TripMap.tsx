import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Platform, StyleSheet, Text, TouchableOpacity, View } from 'react-native';
import MapView, { Marker, Polygon, Polyline, PROVIDER_GOOGLE, Region } from 'react-native-maps';
import { MaterialIcons } from '@expo/vector-icons';
import { ArrowMarker } from '@/components/LocationArrow';
import { useLanguage } from '@/contexts/LanguageContext';
import { useMyPosition } from '@/hooks/useMyPosition';
import type { PolygonRings } from '@/utils/wkt';
import type { CheckBand } from '@/utils/stopInsights';

export interface TripMapStop {
  taskExecutionUuid: string;
  tripStopUuid: string;
  customerName: string;
  status: string;
  lat: number | null;
  lng: number | null;
  index: number;
  // the stop's location check, when the screen has one: colors its pin
  band?: CheckBand;
  distanceM?: number | null;
  // where the driver was when the distance was measured
  measuredFrom?: { lat: number; lng: number } | null;
}

// a service area drawn as translucent polygon(s) under the stop pins
/** Road path through the remaining stops, [lat, lon] pairs, as planned by the
 *  last re-sort. Empty while nothing has been planned — the map then shows
 *  pins only rather than an invented straight-line route. */
export type TripMapPath = number[][];

export interface TripMapArea {
  uuid: string;
  name: string;
  polygons: PolygonRings[];
}

const statusColor = (status: string, isCurrent: boolean) => {
  if (isCurrent) return '#5469D4';
  if (status === 'completed') return '#16a34a';
  if (status === 'cancelled' || status === 'failed') return '#dc2626';
  return '#9ca3af';
};

// Damascus fallback (matches the rest of the app)
const DEFAULT_REGION: Region = {
  latitude: 33.5138,
  longitude: 36.2765,
  latitudeDelta: 0.08,
  longitudeDelta: 0.08,
};

export function TripMap({
  stops,
  currentStopUuid,
  onStopPress,
  armedStopUuid = null,
  onArm,
  onSetCurrent,
  areas = [],
  routePath = [],
  frameAllStops = false,
}: {
  stops: TripMapStop[];
  currentStopUuid: string | null;
  onStopPress: (stop: TripMapStop) => void;
  armedStopUuid?: string | null;
  onArm?: (uuid: string | null) => void;
  onSetCurrent?: (stop: TripMapStop) => void;
  areas?: TripMapArea[];
  routePath?: TripMapPath;
  /** Frame every stop instead of centring on the current one. Used by the
   *  start-trip preview, whose whole job is showing the shape of the day —
   *  and which has no current stop, so the default framing would centre on
   *  whichever stop happened to be first. */
  frameAllStops?: boolean;
}) {
  const { t } = useLanguage();
  // [lat, lon] pairs -> map coordinates, dropping anything unusable so one bad
  // point cannot blank the whole line
  const validPath = useMemo(
    () =>
      (routePath || [])
        .filter(
          (p) =>
            Array.isArray(p) && p.length >= 2 &&
            Number.isFinite(p[0]) && Number.isFinite(p[1]) &&
            Math.abs(p[0]) <= 90 && Math.abs(p[1]) <= 180
        )
        .map((p) => ({ latitude: p[0], longitude: p[1] })),
    [routePath]
  );
  const mapRef = useRef<MapView>(null);
  const me = useMyPosition();
  const [ready, setReady] = useState(false);
  // On iOS (Apple provider) a marker tap ALSO fires MapView.onPress, which would
  // instantly clear the arm we just set. Record when a marker was tapped so the
  // map's onPress can ignore that paired event and only dismiss on a real
  // background tap.
  const lastMarkerTapRef = useRef(0);

  const pinned = useMemo(() => stops.filter((s) => s.lat != null && s.lng != null), [stops]);
  const current = useMemo(
    () => pinned.find((s) => s.tripStopUuid === currentStopUuid) || pinned[0] || null,
    [pinned, currentStopUuid]
  );
  // the upcoming stop the user tapped → shows a floating "Set current" button
  const armedStop = useMemo(
    () =>
      pinned.find(
        (s) =>
          s.taskExecutionUuid === armedStopUuid &&
          s.status === 'not_started' &&
          s.tripStopUuid !== currentStopUuid
      ) || null,
    [pinned, armedStopUuid, currentStopUuid]
  );

  const initialRegion = useMemo<Region>(() => {
    if (current && current.lat != null && current.lng != null) {
      return { latitude: current.lat, longitude: current.lng, latitudeDelta: 0.05, longitudeDelta: 0.05 };
    }
    return DEFAULT_REGION;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []); // only for the very first frame; recentering happens imperatively below

  // react-native-maps ignores initialRegion after mount, so recenter imperatively
  // once the map is ready and the stops/current stop resolve.
  useEffect(() => {
    if (!ready || !mapRef.current) return;
    if (frameAllStops && pinned.length > 0) {
      // Everything in view. A lone stop has no extent to fit, so it gets a
      // tight region instead of fitToCoordinates' maximum zoom; padding is
      // modest because the preview is a small card, not a full screen with a
      // sheet over the bottom of it.
      if (pinned.length === 1) {
        mapRef.current.animateToRegion(
          {
            latitude: pinned[0].lat as number,
            longitude: pinned[0].lng as number,
            latitudeDelta: 0.01,
            longitudeDelta: 0.01,
          },
          500
        );
      } else {
        mapRef.current.fitToCoordinates(
          pinned.map((s) => ({ latitude: s.lat as number, longitude: s.lng as number })),
          { edgePadding: { top: 40, right: 40, bottom: 40, left: 40 }, animated: true }
        );
      }
      return;
    }
    if (current && current.lat != null && current.lng != null) {
      mapRef.current.animateToRegion(
        { latitude: current.lat, longitude: current.lng, latitudeDelta: 0.05, longitudeDelta: 0.05 },
        500
      );
    } else if (pinned.length > 0) {
      mapRef.current.fitToCoordinates(
        pinned.map((s) => ({ latitude: s.lat as number, longitude: s.lng as number })),
        { edgePadding: { top: 90, right: 80, bottom: 280, left: 80 }, animated: true }
      );
    } else if (areas.length > 0) {
      // no stops yet (fresh manual trip) — frame the picked service areas
      mapRef.current.fitToCoordinates(
        areas.flatMap((a) => a.polygons.flatMap((p) => p.coordinates)),
        { edgePadding: { top: 90, right: 80, bottom: 280, left: 80 }, animated: true }
      );
    }
  }, [ready, frameAllStops, current?.tripStopUuid, current?.lat, current?.lng, pinned.length, areas.length]);

  return (
    <View style={StyleSheet.absoluteFill}>
      <MapView
        ref={mapRef}
        style={StyleSheet.absoluteFill}
        provider={Platform.OS === 'android' ? PROVIDER_GOOGLE : undefined}
        initialRegion={initialRegion}
        onMapReady={() => setReady(true)}
        onPress={() => {
          // ignore the map press that iOS pairs with a marker tap; only a
          // genuine background tap (no recent marker tap) dismisses.
          if (Date.now() - lastMarkerTapRef.current < 350) return;
          onArm?.(null);
        }}
        // our own arrow below instead of the system's dot, which does not turn with the phone
        loadingEnabled
      >
        {/* picked service-area boundaries, under the stop pins */}
        {areas.map((a) =>
          a.polygons.map((p, i) => (
            <Polygon
              key={`${a.uuid}:${i}`}
              coordinates={p.coordinates}
              holes={p.holes.length ? p.holes : undefined}
              fillColor="rgba(84,105,212,0.16)"
              strokeColor="rgba(84,105,212,0.85)"
              strokeWidth={2}
              tappable={false}
            />
          ))
        )}

        {/* the planned road path, drawn UNDER the pins so markers stay tappable.
            Only ever what the server planned — no straight-line stand-in. */}
        {validPath.length > 1 && (
          <Polyline coordinates={validPath} strokeColor="#5469D4" strokeWidth={4} />
        )}

        {/* under the pins: a driver stands AT the stop they need to tap */}
        {me && <ArrowMarker mapRef={mapRef} at={me} course={null} zIndex={0} />}

        {pinned.map((s) => {
          const isCurrent = s.tripStopUuid === currentStopUuid;
          return (
            <Marker
              // Key every marker on the current stop id so ALL markers remount
              // whenever the current stop changes. react-native-maps on the iOS
              // (Apple) provider does NOT reliably redraw a custom marker view
              // when its props change in place (the promoted pin stays gray /
              // vanishes), so we force a fresh render — which works on mount.
              key={`${s.taskExecutionUuid}:${currentStopUuid ?? 'none'}`}
              coordinate={{ latitude: s.lat as number, longitude: s.lng as number }}
              title={s.customerName}
              description={isCurrent ? t('map.currentStop') : s.status}
              // keep the current (blue) pin on top; stops render in chain order,
              // so an early-drawn current pin would otherwise be hidden under the
              // later upcoming pins in a dense cluster.
              zIndex={isCurrent ? 999 : 1}
              onPress={() => {
                lastMarkerTapRef.current = Date.now();
                const upcoming = s.status === 'not_started' && !isCurrent;
                if (upcoming) onArm?.(s.taskExecutionUuid);
                else { onArm?.(null); onStopPress(s); }
              }}
            >
              <View style={[styles.pin, { backgroundColor: statusColor(s.status, isCurrent) }, isCurrent && styles.pinCurrent]}>
                <View style={styles.pinInner} />
              </View>
            </Marker>
          );
        })}
      </MapView>

      {/* Google's own button comes only with the system dot, and Apple maps have none */}
      {me && (
        <TouchableOpacity
          style={styles.locate}
          onPress={() => mapRef.current?.animateCamera({ center: me }, { duration: 500 })}
          accessibilityRole="button"
          accessibilityLabel={t('map.myLocation')}
          testID="map-my-location"
        >
          <MaterialIcons name="my-location" size={22} color="#5469D4" />
        </TouchableOpacity>
      )}

      {/* floating "Set current" for a tapped upcoming pin; taps elsewhere on the
          map dismiss it via the MapView onPress above */}
      {armedStop && (
        <View style={styles.armedWrap} pointerEvents="box-none">
          <View style={styles.armedCard}>
            <Text style={styles.armedName} numberOfLines={1}>{armedStop.customerName}</Text>
            <TouchableOpacity
              style={styles.armedBtn}
              onPress={() => { onSetCurrent?.(armedStop); onArm?.(null); }}
              testID={`map-set-current-${armedStop.tripStopUuid}`}
            >
              <Text style={styles.armedBtnText}>{t('map.setCurrent')}</Text>
            </TouchableOpacity>
          </View>
        </View>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  pin: {
    width: 26, height: 26, borderRadius: 13, borderWidth: 3, borderColor: '#fff',
    alignItems: 'center', justifyContent: 'center',
    shadowColor: '#000', shadowOpacity: 0.3, shadowRadius: 2, shadowOffset: { width: 0, height: 1 },
  },
  pinCurrent: { width: 32, height: 32, borderRadius: 16 },
  pinInner: { width: 6, height: 6, borderRadius: 3, backgroundColor: '#fff' },
  // below the trip screen's tracking button, which owns the corner
  locate: {
    position: 'absolute', top: 60, right: 12, width: 42, height: 42, borderRadius: 21, backgroundColor: '#fff',
    alignItems: 'center', justifyContent: 'center',
    shadowColor: '#000', shadowOpacity: 0.2, shadowRadius: 4, shadowOffset: { width: 0, height: 1 }, elevation: 4,
  },
  armedWrap: { position: 'absolute', top: 12, left: 0, right: 0, alignItems: 'center' },
  armedCard: {
    flexDirection: 'row', alignItems: 'center', backgroundColor: '#fff', borderRadius: 12,
    paddingLeft: 14, paddingRight: 6, paddingVertical: 6, maxWidth: '90%',
    shadowColor: '#000', shadowOpacity: 0.18, shadowRadius: 6, shadowOffset: { width: 0, height: 2 }, elevation: 6,
  },
  armedName: { fontSize: 14, fontWeight: '600', color: '#111827', marginRight: 10, flexShrink: 1 },
  armedBtn: { backgroundColor: '#5469D4', borderRadius: 8, paddingHorizontal: 12, paddingVertical: 8 },
  armedBtnText: { color: '#fff', fontWeight: '700', fontSize: 13 },
});
