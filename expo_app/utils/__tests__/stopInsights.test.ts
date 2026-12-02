// imported explicitly rather than relying on ambient globals — @types/jest is
// not a dependency, @jest/globals ships its own types
import { describe, expect, it } from '@jest/globals';
import { clockTicks, duration, metres, timelineBars, type StopTimeline, type TimelineStop } from '@/utils/stopInsights';

const ORIGIN = '2026-12-01T08:00:00Z';
const at = (minutes: number) => new Date(Date.parse(ORIGIN) + minutes * 60000).toISOString();

function stop(windowStart: number, arrived: number | null, completed: number): TimelineStop {
  return {
    stop_uuid: `s${completed}`, index: 0, customer_name: 'Shop', origin: 'route', status: 'completed',
    outcome: null, window_start: at(windowStart), arrived_at: arrived === null ? null : at(arrived),
    completed_at: at(completed), travel_s: null, on_site_s: null, total_s: (completed - windowStart) * 60,
  };
}

function timeline(stops: TimelineStop[], startsAt: string | null = ORIGIN): StopTimeline {
  return {
    starts_at: startsAt,
    summary: { stops: stops.length, with_arrival: 0, total_on_site_s: 0, average_on_site_s: null,
               median_on_site_s: null, longest_stop_uuid: null },
    stops,
  };
}

describe('metres', () => {
  it.each([
    [null, '—'],
    [12.4, '12 m'],
    [999, '999 m'],
    [2187.4, '2.2 km'],
  ])('formats %p as %p', (value, expected) => {
    expect(metres(value)).toBe(expected);
  });
});

describe('duration', () => {
  it.each([
    [null, '—'],
    [29, '0m'],
    [90, '2m'],
    [3600, '1h 00m'],
    [20580, '5h 43m'],
  ])('formats %p seconds as %p', (seconds, expected) => {
    expect(duration(seconds)).toBe(expected);
  });
});

describe('timelineBars', () => {
  it('places each bar in minutes since the first stop', () => {
    expect(timelineBars(timeline([stop(0, 5, 12)]))[0]).toMatchObject({ start: 0, arrived: 5, end: 12 });
  });

  it('clips the first stop lead-in that began before the axis', () => {
    expect(timelineBars(timeline([stop(-20, 0, 9)]))[0]).toMatchObject({ start: 0, arrived: 0, end: 9 });
  });

  it('keeps an unknown arrival as null so the bar stays unsplit', () => {
    expect(timelineBars(timeline([stop(0, null, 30)]))[0].arrived).toBeNull();
  });

  it('keeps the arrival inside its bar', () => {
    expect(timelineBars(timeline([stop(10, 4, 20)]))[0].arrived).toBe(10);
  });

  it('draws nothing without a start time', () => {
    expect(timelineBars(timeline([stop(0, 5, 12)], null))).toEqual([]);
  });
});

describe('clockTicks', () => {
  it('lands every tick on a round clock time', () => {
    const origin = new Date(2026, 11, 1, 8, 32, 18);
    const ticks = clockTicks(origin, 6 * 60);
    const clock = ticks.map((m) => new Date(origin.getTime() + m * 60000));
    expect(clock.every((d) => d.getMinutes() === 0 && d.getSeconds() === 0)).toBe(true);
    expect(clock[0].getHours()).toBe(9);
  });

  it('uses finer steps for short trips', () => {
    const origin = new Date(2026, 11, 1, 8, 0, 0);
    expect(clockTicks(origin, 60)).toEqual([0, 15, 30, 45, 60]);
  });
});
