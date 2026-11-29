import { describe, expect, it } from '@jest/globals';
import { damascusTime, isKioskUser, minuteOfDay, shiftDay, weekdayOf } from '@/utils/attendance';

describe('isKioskUser', () => {
  it.each([
    ['hr', true],
    [' hr ', true],
    ['hr,hr', true],
    ['hr,admin', false],
    ['admin', false],
    ['', false],
    [null, false],
  ] as Array<[string | null, boolean]>)('%p -> %p', (scope, expected) => {
    expect(isKioskUser(scope)).toBe(expected);
  });
});

describe('damascusTime', () => {
  it('shows a UTC timestamp on the Damascus clock (UTC+3)', () => {
    expect(damascusTime('2026-11-29T05:07:00Z')).toBe('08:07');
  });

  it('crosses midnight into the next Damascus day', () => {
    expect(damascusTime('2026-11-29T22:30:00Z')).toBe('01:30');
  });

  it('shows a dash for no timestamp', () => {
    expect(damascusTime(null)).toBe('—');
  });
});

describe('calendar helpers', () => {
  it('shifts a plain day across a month end', () => {
    expect(shiftDay('2026-11-30', 1)).toBe('2026-12-01');
    expect(shiftDay('2026-12-01', -1)).toBe('2026-11-30');
  });

  it('reads the weekday of a plain day, Sunday = 0', () => {
    expect(weekdayOf('2026-11-29')).toBe(0);
    expect(weekdayOf('2026-11-28')).toBe(6);
  });

  it('formats minutes since midnight', () => {
    expect(minuteOfDay(9 * 60 + 5)).toBe('09:05');
    expect(minuteOfDay(null)).toBe('—');
  });
});
