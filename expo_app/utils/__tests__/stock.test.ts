import { countEdit, daysSince, fmtQty, outputEntries, parseQty } from '../stock';

describe('parseQty', () => {
  it('keeps blank and zero apart', () => {
    expect(parseQty('')).toBeNull();
    expect(parseQty('  ')).toBeNull();
    expect(parseQty('0')).toBe(0);
  });
  it('reads a decimal comma and refuses text', () => {
    expect(parseQty('1,5')).toBe(1.5);
    expect(parseQty('abc')).toBeNull();
  });
});

describe('countEdit', () => {
  it('does nothing when the field was not touched or holds the saved value', () => {
    expect(countEdit(null, 5)).toEqual({ kind: 'none' });
    expect(countEdit('5', 5)).toEqual({ kind: 'none' });
    expect(countEdit('5.0', 5)).toEqual({ kind: 'none' });
    expect(countEdit('', null)).toEqual({ kind: 'none' });
  });
  it('saves a typed zero, and clears to not counted', () => {
    expect(countEdit('0', null)).toEqual({ kind: 'save', quantity: 0 });
    expect(countEdit('', 5)).toEqual({ kind: 'save', quantity: null });
    expect(countEdit('', 0)).toEqual({ kind: 'save', quantity: null });
  });
  it('refuses negatives and text', () => {
    expect(countEdit('-1', null)).toEqual({ kind: 'bad' });
    expect(countEdit('1.2.3', 4)).toEqual({ kind: 'bad' });
  });
});

describe('outputEntries', () => {
  it('waits until every product has a value', () => {
    expect(outputEntries(['a', 'b'], { a: '10' }, 'total')).toBeNull();
    expect(outputEntries([], {}, 'total')).toBeNull();
  });
  it('sends the total or what is left, never both', () => {
    expect(outputEntries(['a', 'b'], { a: '10', b: '2,5' }, 'total')).toEqual([
      { material_uuid: 'a', quantity: 10 },
      { material_uuid: 'b', quantity: 2.5 },
    ]);
    expect(outputEntries(['a'], { a: '0' }, 'left')).toEqual([{ material_uuid: 'a', left_now: 0 }]);
  });
  it('refuses a zero total and a negative remainder', () => {
    expect(outputEntries(['a'], { a: '0' }, 'total')).toBeNull();
    expect(outputEntries(['a'], { a: '-1' }, 'left')).toBeNull();
  });
});

describe('daysSince', () => {
  it('counts whole days and never goes negative', () => {
    const now = new Date('2026-12-31T12:00:00Z');
    expect(daysSince(new Date('2026-12-24T11:00:00Z'), now)).toBe(7);
    expect(daysSince(new Date('2026-12-30T13:00:00Z'), now)).toBe(0);
    expect(daysSince(new Date('2027-01-02T00:00:00Z'), now)).toBe(0);
  });
});

it('fmtQty shows a missing quantity as a dash, not 0', () => {
  expect(fmtQty(null)).toBe('—');
  expect(fmtQty(0)).toBe('0');
  expect(fmtQty(1234.5678)).toBe('1,234.568');
});
