// imported explicitly: @types/jest is not a dependency of this project
import { describe, expect, it } from '@jest/globals';
import {
  bearing,
  compassHeading,
  distanceM,
  isOffRoute,
  progressAlong,
  roadBearing,
  roundDistance,
  toPath,
  turnToward,
  usableHeading,
} from '../navigation';

// east along a street, then north: ~929 m + ~1113 m in Damascus
const A = { latitude: 33.5, longitude: 36.27 };
const B = { latitude: 33.5, longitude: 36.28 };
const C = { latitude: 33.51, longitude: 36.28 };
const path = [A, B, C];

describe('progressAlong', () => {
  it('starts with the whole path left', () => {
    const p = progressAlong(path, A)!;
    expect(p.offPathM).toBeCloseTo(0);
    expect(p.remainingM).toBeCloseTo(distanceM(A, B) + distanceM(B, C), 3);
  });

  it('drops what has been driven and starts the rest at the van', () => {
    const p = progressAlong(path, { latitude: 33.505, longitude: 36.28 })!;
    expect(p.remaining).toHaveLength(2);
    expect(p.remaining[0].latitude).toBeCloseTo(33.505);
    expect(p.remainingM).toBeCloseTo(distanceM(B, C) / 2, 0);
  });

  it('measures how far off the road the van is', () => {
    const p = progressAlong(path, { latitude: 33.499, longitude: 36.275 })!;
    expect(p.offPathM).toBeGreaterThan(110);
    expect(p.offPathM).toBeLessThan(113);
  });

  it('is near zero at the end of the path', () => {
    expect(progressAlong(path, C)!.remainingM).toBeCloseTo(0);
  });

  it('survives a repeated point and says nothing without a path', () => {
    expect(progressAlong([A, A, B], A)!.remainingM).toBeCloseTo(distanceM(A, B), 3);
    expect(progressAlong([], A)).toBeNull();
    expect(progressAlong([A], A)).toBeNull();
  });
});

describe('isOffRoute', () => {
  it('ignores normal drift and catches a wrong turn', () => {
    expect(isOffRoute(40, 10)).toBe(false);
    expect(isOffRoute(90, 10)).toBe(true);
  });
  it('gives a poor fix the benefit of the doubt', () => {
    expect(isOffRoute(90, 80)).toBe(false);
    expect(isOffRoute(90, null)).toBe(true);
  });
});

describe('usableHeading', () => {
  it('only turns the map while driving', () => {
    expect(usableHeading(90, 10)).toBe(90);
    expect(usableHeading(0, 10)).toBe(0);
    expect(usableHeading(90, 0.3)).toBeNull();
    expect(usableHeading(-1, 10)).toBeNull();
    expect(usableHeading(90, null)).toBeNull();
  });
});

it('bearing follows the compass', () => {
  expect(bearing(A, B)).toBeCloseTo(90);
  expect(bearing(B, C)).toBeCloseTo(0);
  expect(bearing(C, B)).toBeCloseTo(180);
  expect(bearing(B, A)).toBeCloseTo(270);
});

it('roadBearing looks past a tiny first segment', () => {
  const stub = { latitude: 33.49998, longitude: 36.27 }; // 2 m south, then the street east
  expect(Math.abs(roadBearing([A, stub, B])! - 90)).toBeLessThan(1);
  expect(roadBearing([A])).toBeNull();
});

it('roundDistance never shows 1000 m', () => {
  expect(roundDistance(4)).toEqual({ unit: 'm', value: '0' });
  expect(roundDistance(347)).toEqual({ unit: 'm', value: '350' });
  expect(roundDistance(996)).toEqual({ unit: 'km', value: '1.0' });
  expect(roundDistance(2340)).toEqual({ unit: 'km', value: '2.3' });
  expect(roundDistance(14600)).toEqual({ unit: 'km', value: '15' });
});

it('toPath drops unusable points', () => {
  expect(toPath([[33.5, 36.2], [null, 36], ['x'], [95, 10], [33.6, 36.3]])).toHaveLength(2);
  expect(toPath(undefined)).toEqual([]);
});

describe('compassHeading', () => {
  it('prefers true north, and uses magnetic north while that is unknown', () => {
    expect(compassHeading({ trueHeading: 94, magHeading: 89 })).toBe(94);
    expect(compassHeading({ trueHeading: 0, magHeading: 355 })).toBe(0);
    expect(compassHeading({ trueHeading: -1, magHeading: 89 })).toBe(89);
    expect(compassHeading({ trueHeading: -1, magHeading: -1 })).toBeNull();
  });
});

describe('turnToward', () => {
  it('turns the short way across north', () => {
    expect(turnToward(350, 10, 0.5)).toBeCloseTo(0);
    expect(turnToward(10, 350, 0.25)).toBeCloseTo(5);
    expect(turnToward(5, 345, 0.5)).toBeCloseTo(355);
  });
  it('arrives, then stays put', () => {
    let at = 0;
    for (let i = 0; i < 30; i++) at = turnToward(at, 200);
    expect(Math.abs(at - 200)).toBeLessThan(1);
    expect(turnToward(at, 200)).toBe(at);
  });
});
