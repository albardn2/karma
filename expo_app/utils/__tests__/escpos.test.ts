import { describe, expect, it } from '@jest/globals';
import { rasterJob, toMonoBitmap } from '../escpos';

const BLACK = [0, 0, 0, 255];
const WHITE = [255, 255, 255, 255];
const TRANSPARENT = [0, 0, 0, 0];

function rgba(pixels: number[][]): Uint8Array {
  return Uint8Array.from(pixels.flat());
}

describe('toMonoBitmap', () => {
  it('sets a bit for each dark pixel, leftmost pixel in the high bit', () => {
    const row = [BLACK, WHITE, WHITE, WHITE, WHITE, WHITE, WHITE, BLACK];
    const bitmap = toMonoBitmap(rgba(row), 8, 1);
    expect(Array.from(bitmap.data)).toEqual([0b1000_0001]);
  });

  it('pads a row that is not a whole number of bytes', () => {
    const row = [BLACK, ...Array(8).fill(WHITE), BLACK];
    const bitmap = toMonoBitmap(rgba(row), 10, 1);
    expect(bitmap.widthBytes).toBe(2);
    expect(Array.from(bitmap.data)).toEqual([0b1000_0000, 0b0100_0000]);
  });

  it('scales to the target width by nearest neighbour', () => {
    const SOURCE_SCALE = 3;
    const row = [...Array(SOURCE_SCALE).fill(BLACK), ...Array(7 * SOURCE_SCALE).fill(WHITE)];
    const threeRows = [...row, ...row, ...row];
    const bitmap = toMonoBitmap(rgba(threeRows), 8 * SOURCE_SCALE, SOURCE_SCALE, 8);
    expect(bitmap.height).toBe(1);
    expect(Array.from(bitmap.data)).toEqual([0b1000_0000]);
  });

  it('treats transparent pixels as blank paper', () => {
    const bitmap = toMonoBitmap(rgba(Array(8).fill(TRANSPARENT)), 8, 1);
    expect(Array.from(bitmap.data)).toEqual([0]);
  });

  const GREYS: [string, number[], number][] = [
    ['dark grey prints', [100, 100, 100, 255], 0x80],
    ['light grey stays blank', [200, 200, 200, 255], 0],
  ];
  it.each(GREYS)('%s', (_name, pixel, expected) => {
    const bitmap = toMonoBitmap(rgba([pixel, ...Array(7).fill(WHITE)]), 8, 1);
    expect(bitmap.data[0]).toBe(expected);
  });
});

describe('rasterJob', () => {
  const RASTER_HEADER_BYTES = 8;
  const INIT = [0x1b, 0x40];
  const FEED = [0x1b, 0x64, 4];

  it('feeds after each copy so the copies tear apart', () => {
    const original = { widthBytes: 1, height: 1, data: Uint8Array.of(0xaa) };
    const merchant = { widthBytes: 1, height: 1, data: Uint8Array.of(0x55) };
    expect(Array.from(rasterJob([original, merchant]))).toEqual([
      ...INIT,
      0x1d, 0x76, 0x30, 0x00, 1, 0, 1, 0, 0xaa,
      ...FEED,
      0x1d, 0x76, 0x30, 0x00, 1, 0, 1, 0, 0x55,
      ...FEED,
    ]);
  });

  it('initializes, sends one raster command, then feeds', () => {
    const bitmap = { widthBytes: 2, height: 3, data: Uint8Array.from([1, 2, 3, 4, 5, 6]) };
    expect(Array.from(rasterJob([bitmap]))).toEqual([
      ...INIT,
      0x1d, 0x76, 0x30, 0x00, 2, 0, 3, 0,
      1, 2, 3, 4, 5, 6,
      ...FEED,
    ]);
  });

  it('splits a tall image into bands of at most 255 rows', () => {
    const height = 300;
    const bitmap = { widthBytes: 1, height, data: new Uint8Array(height) };
    const job = rasterJob([bitmap]);
    const secondBand = INIT.length + RASTER_HEADER_BYTES + 255;
    expect(Array.from(job.subarray(INIT.length + 6, INIT.length + 8))).toEqual([255, 0]);
    expect(Array.from(job.subarray(secondBand, secondBand + RASTER_HEADER_BYTES))).toEqual([
      0x1d, 0x76, 0x30, 0x00, 1, 0, 45, 0,
    ]);
    expect(job.length).toBe(INIT.length + 2 * RASTER_HEADER_BYTES + height + FEED.length);
  });
});
