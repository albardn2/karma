/**
 * ESC/POS raster printing: a receipt is sent as one black-and-white bitmap, so
 * Arabic shaping and any font print exactly as the phone drew them, on printers
 * that have no Arabic code page.
 */

/** A 1-bit image, rows packed 8 pixels to a byte, most significant bit leftmost, 1 = black. */
export interface MonoBitmap {
  widthBytes: number;
  height: number;
  data: Uint8Array;
}

// Thermal heads are binary: anything darker than this prints, anti-aliased text
// edges included, which keeps small glyphs from breaking up.
const DARK_BELOW = 160;

/**
 * Packs RGBA pixels into a 1-bit bitmap `targetWidth` dots wide, scaling by
 * nearest neighbour; transparent pixels count as paper.
 */
export function toMonoBitmap(
  rgba: Uint8Array,
  width: number,
  height: number,
  targetWidth: number = width,
): MonoBitmap {
  const scale = width / targetWidth;
  const targetHeight = Math.round(height / scale);
  const widthBytes = Math.ceil(targetWidth / 8);
  const data = new Uint8Array(widthBytes * targetHeight);
  for (let y = 0; y < targetHeight; y++) {
    const sourceRow = Math.min(height - 1, Math.floor(y * scale)) * width;
    for (let x = 0; x < targetWidth; x++) {
      const i = (sourceRow + Math.min(width - 1, Math.floor(x * scale))) * 4;
      const alpha = rgba[i + 3] / 255;
      // composite over white paper, then ITU-R BT.601 luma
      const luma =
        (0.299 * rgba[i] + 0.587 * rgba[i + 1] + 0.114 * rgba[i + 2]) * alpha + 255 * (1 - alpha);
      if (luma < DARK_BELOW) data[y * widthBytes + (x >> 3)] |= 0x80 >> (x & 7);
    }
  }
  return { widthBytes, height: targetHeight, data };
}

const ESC = 0x1b;
const GS = 0x1d;

// Many portable printers buffer one raster command at a time and drop rows
// past this height, so tall receipts go out in bands.
const BAND_ROWS = 255;
const FEED_LINES_AFTER = 4;

/**
 * The bytes that print each bitmap in turn, feeding the paper clear of the
 * tear bar after each one so the copies tear apart.
 */
export function rasterJob(bitmaps: MonoBitmap[]): Uint8Array {
  const parts: Uint8Array[] = [Uint8Array.of(ESC, 0x40)]; // initialize
  for (const bitmap of bitmaps) {
    for (let top = 0; top < bitmap.height; top += BAND_ROWS) {
      const rows = Math.min(BAND_ROWS, bitmap.height - top);
      // GS v 0 m xL xH yL yH: raster bit image, normal density
      parts.push(
        Uint8Array.of(
          GS, 0x76, 0x30, 0x00,
          bitmap.widthBytes & 0xff, bitmap.widthBytes >> 8,
          rows & 0xff, rows >> 8,
        ),
        bitmap.data.subarray(top * bitmap.widthBytes, (top + rows) * bitmap.widthBytes),
      );
    }
    parts.push(Uint8Array.of(ESC, 0x64, FEED_LINES_AFTER)); // print and feed n lines
  }

  const job = new Uint8Array(parts.reduce((sum, part) => sum + part.length, 0));
  let offset = 0;
  for (const part of parts) {
    job.set(part, offset);
    offset += part.length;
  }
  return job;
}
