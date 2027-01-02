import React, { useEffect, useState, type RefObject } from 'react';
import { Platform, View } from 'react-native';
import MapView, { Marker } from 'react-native-maps';
import Svg, { Circle, Path } from 'react-native-svg';
import { useCompass } from '@/hooks/useCompass';
import type { LatLng } from '@/utils/navigation';

const POINTER = 52;
const MAP_HEADING_MS = 200;

/** Where the user is: an arrow, or a plain dot while the way they face is not known. */
function Pointer({ known }: { known: boolean }) {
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

interface ArrowProps {
  /** the way they are travelling; null when not moving, and the compass decides */
  course: number | null;
  /** used when there is no course and the phone has no compass */
  fallback?: number | null;
}

// Both arrows read the compass themselves: it changes many times a second, and only
// the arrow should redraw for it, not the map and its pins.

/** The arrow as a fixed drawing over a map whose top is `up` degrees from north. */
export function FixedArrow({ course, fallback = null, up }: ArrowProps & { up: number }) {
  const compass = useCompass();
  const facing = course ?? compass ?? fallback;
  return (
    <View style={{ transform: [{ rotate: `${(facing ?? up) - up}deg` }] }} testID="location-arrow">
      <Pointer known={facing != null} />
    </View>
  );
}

/** The arrow as a marker that stays on its place when the map is moved. */
export function ArrowMarker({
  mapRef,
  at,
  course,
  fallback = null,
  zIndex,
}: ArrowProps & { mapRef: RefObject<MapView | null>; at: LatLng; zIndex: number }) {
  const compass = useCompass();
  const facing = course ?? compass ?? fallback;
  const [mapHeading, setMapHeading] = useState(0);

  // Only iOS needs it (see below). Read on a timer because the map stops sending
  // region changes there once two animateCamera calls have overlapped.
  useEffect(() => {
    if (Platform.OS !== 'ios') return;
    const read = async () => {
      const camera = await mapRef.current?.getCamera().catch(() => null);
      if (camera) setMapHeading(camera.heading);
    };
    read();
    const timer = setInterval(read, MAP_HEADING_MS);
    return () => clearInterval(timer);
  }, [mapRef]);

  return (
    <Marker
      coordinate={{ latitude: at.latitude, longitude: at.longitude }}
      anchor={{ x: 0.5, y: 0.5 }}
      zIndex={zIndex}
      flat
      // Google turns a flat marker with the map. Apple maps cannot turn a
      // marker at all, so there the drawing is turned instead.
      rotation={Platform.OS === 'android' ? (facing ?? 0) : 0}
    >
      {/* Clipped, though nothing shows outside it: the corners of a turned square
          stick out, React Native takes that for a new layout of the marker, and on
          iOS that throws the marker into the corner of the map. */}
      <View style={{ width: POINTER, height: POINTER, overflow: 'hidden' }}>
        <View style={Platform.OS === 'ios' && { transform: [{ rotate: `${(facing ?? 0) - mapHeading}deg` }] }}>
          <Pointer known={facing != null} />
        </View>
      </View>
    </Marker>
  );
}
