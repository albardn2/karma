import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, Linking, Platform, StyleSheet, TouchableOpacity, View } from 'react-native';
import MapView, { Marker, Polyline, PROVIDER_GOOGLE } from 'react-native-maps';
import * as Location from 'expo-location';
import Svg, { Circle, Path } from 'react-native-svg';
import { useIsFocused } from '@react-navigation/native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { ThemedText } from '@/components/ThemedText';
import { useLanguage } from '@/contexts/LanguageContext';
import { useScreenAwake } from '@/hooks/useScreenAwake';
import { apiCall } from '@/utils/api';
import type { TripMapStop } from '@/components/TripMap';
import {
  ARRIVED_M,
  distanceM,
  isOffRoute,
  progressAlong,
  roadBearing,
  roundDistance,
  toPath,
  usableHeading,
  type LatLng,
} from '@/utils/navigation';

export interface NavigationMapProps {
  executionUuid: string;
  /** the stop being driven to; when it changes the view routes to the new one */
  stop: TripMapStop;
  stopCount: number;
  onOpenStop: (stop: TripMapStop) => void;
  onClose: () => void;
}

interface Leg {
  stopUuid: string;
  path: LatLng[];
  distanceM: number;
  durationS: number;
}

interface Fix extends LatLng {
  accuracy: number | null;
}

// Street level, tilted. Google maps read `zoom`, Apple maps read `altitude`.
const FOLLOW_VIEW = { pitch: 50, zoom: 17.5, altitude: 600 };
// The router is a shared public server: never ask again sooner than this,
// whether the last answer failed or the van has left the road.
const REROUTE_GAP_MS = 20000;
const POINTER = 52;
// further than a finger wobbles in a tap
const DRAG_PX = 12;
const MAP_HEADING_MS = 200;
const NO_PATH: LatLng[] = [];
const WATCH_RESTART_MS = 1500;
// one stray fix is not a wrong turn
const OFF_ROUTE_FIXES = 3;

/** The van: an arrow, or a plain dot while the way it faces is not known. */
function VanPointer({ known }: { known: boolean }) {
  return (
    <Svg width={POINTER} height={POINTER} viewBox="0 0 48 48">
      <Circle cx={24} cy={24} r={22} fill="#5469D4" fillOpacity={0.18} />
      {known ? (
        <Path
          d="M24 6 L38 39 L24 32 L10 39 Z"
          fill="#5469D4"
          stroke="#fff"
          strokeWidth={3}
          strokeLinejoin="round"
        />
      ) : (
        <Circle cx={24} cy={24} r={9} fill="#5469D4" stroke="#fff" strokeWidth={3} />
      )}
    </Svg>
  );
}

/**
 * The driving view: the map stays centred on the van, turned the way it is
 * heading, with the road to the current stop drawn ahead of it.
 *
 * It drives stop by stop. Opening the stop and completing it changes the current
 * stop, and this view, still mounted underneath, routes to the next one.
 */
export function NavigationMap({ executionUuid, stop, stopCount, onOpenStop, onClose }: NavigationMapProps) {
  const { t } = useLanguage();
  const insets = useSafeAreaInsets();
  const isFocused = useIsFocused();
  const mapRef = useRef<MapView>(null);
  const [ready, setReady] = useState(false);
  const [fix, setFix] = useState<Fix | null>(null);
  const [heading, setHeading] = useState<number | null>(null);
  const [following, setFollowing] = useState(true);
  // which way is up on the map once the driver has moved it themselves
  const [mapHeading, setMapHeading] = useState(0);
  const touchRef = useRef<{ x: number; y: number } | null>(null);
  const [denied, setDenied] = useState(false);
  const [leg, setLeg] = useState<Leg | null>(null);
  const [routing, setRouting] = useState(false);
  const [watchTick, setWatchTick] = useState(0);
  const lastAskRef = useRef<{ stopUuid: string; at: number } | null>(null);
  const requestRef = useRef(0);
  const offRouteRef = useRef(0);
  // true until the camera has been set to street level for this follow
  const enterRef = useRef(true);

  useScreenAwake(isFocused, 'trip-navigation');

  const target = useMemo<LatLng | null>(
    () => (stop.lat != null && stop.lng != null ? { latitude: stop.lat, longitude: stop.lng } : null),
    [stop.lat, stop.lng],
  );

  // ---- the van's position, only while this view is the one on screen
  useEffect(() => {
    if (!isFocused) return;
    let stopped = false;
    let sub: Location.LocationSubscription | null = null;
    // iOS reports a passing "position unknown" (a tunnel, a weak signal) as an
    // error, and expo-location ends the watch on any error without a word. Left
    // alone the map freezes for the rest of the drive, so the watch is restarted.
    let restart: ReturnType<typeof setTimeout> | null = null;
    (async () => {
      try {
        const { granted } = await Location.requestForegroundPermissionsAsync();
        if (stopped) return;
        setDenied(!granted);
        if (!granted) return;
        const watcher = await Location.watchPositionAsync(
          { accuracy: Location.Accuracy.BestForNavigation, timeInterval: 1000, distanceInterval: 2 },
          ({ coords }) => {
            setFix({ latitude: coords.latitude, longitude: coords.longitude, accuracy: coords.accuracy });
            const h = usableHeading(coords.heading, coords.speed);
            if (h != null) setHeading(h);
          },
          (reason) => {
            if (!stopped) restart = setTimeout(() => setWatchTick((n) => n + 1), WATCH_RESTART_MS);
          },
        );
        if (stopped) watcher.remove();
        else sub = watcher;
      } catch {
        // location services switched off for the whole phone
        if (!stopped) setDenied(true);
      }
    })();
    return () => {
      stopped = true;
      if (restart) clearTimeout(restart);
      sub?.remove();
    };
  }, [isFocused, watchTick]);

  // ---- the road to the current stop
  const currentLeg = leg?.stopUuid === stop.tripStopUuid ? leg : null;
  const progress = useMemo(
    () => (currentLeg && fix ? progressAlong(currentLeg.path, fix) : null),
    [currentLeg, fix],
  );
  const straightM = fix && target ? distanceM(fix, target) : null;
  const arrived = straightM != null && straightM <= ARRIVED_M;

  const askForLeg = useCallback(
    async (from: LatLng) => {
      const id = ++requestRef.current;
      lastAskRef.current = { stopUuid: stop.tripStopUuid, at: Date.now() };
      offRouteRef.current = 0;
      setRouting(true);
      const res = await apiCall<{ path: number[][]; distance_m: number | null; duration_s: number | null }>(
        `/workflow-execution/${executionUuid}/navigation-leg`,
        {
          method: 'POST',
          body: JSON.stringify({
            task_execution_uuid: stop.taskExecutionUuid,
            latitude: from.latitude,
            longitude: from.longitude,
          }),
        },
      );
      if (id !== requestRef.current) return; // a newer stop or re-route has taken over
      setRouting(false);
      const path = toPath(res.data?.path);
      // a failed re-route keeps the old line: it still shows the way back to it
      if (path.length < 2) return;
      setLeg({
        stopUuid: stop.tripStopUuid,
        path,
        distanceM: res.data?.distance_m ?? 0,
        durationS: res.data?.duration_s ?? 0,
      });
    },
    [executionUuid, stop.taskExecutionUuid, stop.tripStopUuid],
  );

  useEffect(() => {
    if (!fix || !target || arrived || !isFocused) return;
    if (progress) {
      offRouteRef.current = isOffRoute(progress.offPathM, fix.accuracy) ? offRouteRef.current + 1 : 0;
      if (offRouteRef.current < OFF_ROUTE_FIXES) return;
    }
    const last = lastAskRef.current;
    if (last && last.stopUuid === stop.tripStopUuid && Date.now() - last.at < REROUTE_GAP_MS) return;
    askForLeg(fix);
    // once per GPS fix (and per new stop): each fix is what the decision is about
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fix, stop.tripStopUuid, isFocused]);

  // ---- the camera
  const remaining = progress?.remaining;
  // Before the van has moved there is no heading; face along the road instead.
  const facing = heading ?? (remaining ? roadBearing(remaining) : null);
  useEffect(() => {
    if (!ready || !fix || !following) return;
    mapRef.current?.animateCamera(
      {
        center: { latitude: fix.latitude, longitude: fix.longitude },
        ...(facing != null ? { heading: facing } : {}),
        // only on entering: nothing changes the zoom or tilt while following
        ...(enterRef.current ? FOLLOW_VIEW : {}),
      },
      { duration: enterRef.current ? 600 : 900 },
    );
    enterRef.current = false;
  }, [ready, fix, facing, following]);

  // Only iOS needs it (see the marker below). Read on a timer because the map stops
  // sending region changes there once two animateCamera calls have overlapped.
  useEffect(() => {
    if (following || Platform.OS !== 'ios') return;
    const read = async () => {
      const camera = await mapRef.current?.getCamera().catch(() => null);
      if (camera) setMapHeading(camera.heading);
    };
    read();
    const timer = setInterval(read, MAP_HEADING_MS);
    return () => clearInterval(timer);
  }, [following]);

  const recentre = () => {
    enterRef.current = true;
    setFollowing(true);
  };

  // ---- what the card says
  const distanceText = (m: number) => {
    const { unit, value } = roundDistance(m);
    return t(unit === 'km' ? 'tripNav.km' : 'tripNav.m', { n: value });
  };
  let status: string;
  if (!target) status = t('tripNav.noStopLocation');
  else if (denied) status = t('tripNav.needsLocation');
  else if (!fix) status = t('tripNav.findingYou');
  else if (arrived) status = t('tripNav.arrived');
  else if (progress && currentLeg) {
    // the router's time for the whole leg, scaled to what is left of it
    const share = currentLeg.distanceM > 0 ? Math.min(1, progress.remainingM / currentLeg.distanceM) : 0;
    const minutes = Math.max(1, Math.round((currentLeg.durationS * share) / 60));
    status = `${distanceText(progress.remainingM)} · ${t('tripNav.minutes', { n: minutes })}`;
  } else if (routing) status = t('tripNav.findingRoute');
  // said as what it is: a straight line, not a drive
  else status = t('tripNav.straight', { distance: distanceText(straightM ?? 0) });

  return (
    <View style={StyleSheet.absoluteFill}>
      <MapView
        ref={mapRef}
        style={StyleSheet.absoluteFill}
        provider={Platform.OS === 'android' ? PROVIDER_GOOGLE : undefined}
        initialRegion={{
          latitude: target?.latitude ?? 33.5138, // Damascus, as on the other maps
          longitude: target?.longitude ?? 36.2765,
          latitudeDelta: 0.02,
          longitudeDelta: 0.02,
        }}
        onMapReady={() => setReady(true)}
        showsMyLocationButton={false}
        showsCompass={false}
        toolbarEnabled={false}
      >
        {/* mounted from the start, empty until there is a road: on iOS a line added
            later stays invisible until its points next change, so a parked driver
            saw no route at all */}
        <Polyline coordinates={remaining ?? NO_PATH} strokeColor="#5469D4" strokeWidth={7} />
        {target && (
          // keyed by stop: a marker moved in place is not reliably redrawn on iOS
          <Marker key={stop.tripStopUuid} coordinate={target} title={stop.customerName} />
        )}
        {fix && !following && (
          <Marker
            coordinate={{ latitude: fix.latitude, longitude: fix.longitude }}
            anchor={{ x: 0.5, y: 0.5 }}
            zIndex={10}
            flat
            // Google turns a flat marker with the map. Apple maps cannot turn a
            // marker at all, so there the drawing is turned instead.
            rotation={Platform.OS === 'android' ? (facing ?? 0) : 0}
          >
            <View
              style={
                Platform.OS === 'ios' && { transform: [{ rotate: `${(facing ?? 0) - mapHeading}deg` }] }
              }
            >
              <VanPointer known={facing != null} />
            </View>
          </Marker>
        )}
      </MapView>

      {/* While following, the van is always the middle of the map and its heading
          always up, so the arrow is fixed there and the map glides under it. A
          marker would jump ahead on every GPS fix and wait for the map to catch up.
          This layer also takes the touches: an iOS map ignores them while its camera is
          moving, which on the road is nearly always, so a driver could not look around.
          The first drag lets go of the map, the next one moves it. */}
      {fix && following && (
        <View
          onTouchStart={(e) => {
            touchRef.current = { x: e.nativeEvent.pageX, y: e.nativeEvent.pageY };
          }}
          onTouchMove={(e) => {
            const from = touchRef.current;
            const { pageX, pageY } = e.nativeEvent;
            if (from && Math.hypot(pageX - from.x, pageY - from.y) > DRAG_PX) setFollowing(false);
          }}
          // Apple maps centre on the part above the home indicator
          style={[styles.pointer, { bottom: Platform.OS === 'ios' ? insets.bottom : 0 }]}
          testID="nav-pointer"
        >
          <VanPointer known={facing != null} />
        </View>
      )}

      {!following && (
        <TouchableOpacity
          style={[styles.recentre, { bottom: insets.bottom + 176 }]}
          onPress={recentre}
          testID="nav-recentre"
        >
          <ThemedText style={styles.recentreText}>{t('tripNav.recentre')}</ThemedText>
        </TouchableOpacity>
      )}

      <View style={[styles.card, { paddingBottom: insets.bottom + 14 }]}>
        <View style={styles.cardTop}>
          <View style={styles.cardText}>
            <ThemedText style={styles.count}>
              {t('tripNav.stopOf', { n: stop.index + 1, total: stopCount })}
            </ThemedText>
            <ThemedText style={styles.name} numberOfLines={1}>
              {stop.customerName}
            </ThemedText>
            <ThemedText style={[styles.status, arrived && styles.statusArrived]} testID="nav-status">
              {status}
            </ThemedText>
          </View>
          {routing && <ActivityIndicator color="#5469D4" />}
        </View>
        <View style={styles.actions}>
          <TouchableOpacity style={styles.exit} onPress={onClose} testID="nav-exit">
            <ThemedText style={styles.exitText}>{t('tripNav.exit')}</ThemedText>
          </TouchableOpacity>
          {denied && target ? (
            <TouchableOpacity
              style={styles.open}
              onPress={async () => {
                // once refused for good the system no longer asks; only Settings can change it
                const { canAskAgain, granted } = await Location.getForegroundPermissionsAsync();
                if (granted || canAskAgain) setWatchTick((n) => n + 1);
                else Linking.openSettings();
              }}
              testID="nav-allow-location"
            >
              <ThemedText style={styles.openText}>{t('tripNav.allowLocation')}</ThemedText>
            </TouchableOpacity>
          ) : (
            <TouchableOpacity
              style={[styles.open, arrived && styles.openArrived]}
              onPress={() => onOpenStop(stop)}
              testID="nav-open-stop"
            >
              <ThemedText style={styles.openText}>{t('tripNav.openStop')}</ThemedText>
            </TouchableOpacity>
          )}
        </View>
      </View>
    </View>
  );
}

const shadow = {
  shadowColor: '#000',
  shadowOpacity: 0.18,
  shadowRadius: 8,
  shadowOffset: { width: 0, height: 2 },
  elevation: 8,
};

const styles = StyleSheet.create({
  pointer: { position: 'absolute', top: 0, left: 0, right: 0, alignItems: 'center', justifyContent: 'center' },
  recentre: {
    position: 'absolute', alignSelf: 'center', backgroundColor: '#fff', borderRadius: 22,
    paddingHorizontal: 20, paddingVertical: 11, ...shadow,
  },
  recentreText: { color: '#5469D4', fontWeight: '700', fontSize: 15 },
  card: {
    position: 'absolute', left: 0, right: 0, bottom: 0, backgroundColor: '#fff',
    borderTopLeftRadius: 20, borderTopRightRadius: 20, paddingHorizontal: 16, paddingTop: 14, ...shadow,
  },
  cardTop: { flexDirection: 'row', alignItems: 'center', gap: 12 },
  cardText: { flex: 1 },
  count: { fontSize: 12, lineHeight: 17, opacity: 0.6, fontWeight: '600' },
  name: { fontSize: 17, lineHeight: 24, fontWeight: '700', color: '#111827' },
  // the one thing read at a glance while driving
  status: { fontSize: 20, lineHeight: 28, fontWeight: '700', color: '#5469D4' },
  statusArrived: { color: '#16a34a' },
  actions: { flexDirection: 'row', gap: 10, marginTop: 10 },
  exit: {
    borderRadius: 12, borderWidth: 1, borderColor: 'rgba(0,0,0,0.12)',
    paddingHorizontal: 20, paddingVertical: 13, alignItems: 'center',
  },
  exitText: { fontWeight: '700', fontSize: 15, color: '#111827' },
  open: { flex: 1, borderRadius: 12, backgroundColor: '#5469D4', paddingVertical: 14, alignItems: 'center' },
  openArrived: { backgroundColor: '#16a34a' },
  openText: { color: '#fff', fontWeight: '700', fontSize: 15 },
});
