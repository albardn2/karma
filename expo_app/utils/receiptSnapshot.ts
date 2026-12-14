import type { View } from 'react-native';
import { captureRef } from 'react-native-view-shot';
import UPNG from 'upng-js';
import { type MonoBitmap, toMonoBitmap } from '@/utils/escpos';

function base64ToBytes(base64: string): Uint8Array {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  return bytes;
}

/**
 * Snapshots a drawn receipt as the printer's bitmap, `widthDots` wide. The
 * capture is taken at the screen's own resolution, whose scale differs by
 * platform and phone, then scaled to the printable width exactly.
 */
export async function snapshotReceipt(view: View, widthDots: number): Promise<MonoBitmap> {
  const base64 = await captureRef(view, { format: 'png', result: 'base64' });
  const image = UPNG.decode(base64ToBytes(base64).buffer as ArrayBuffer);
  const rgba = new Uint8Array(UPNG.toRGBA8(image)[0]);
  return toMonoBitmap(rgba, image.width, image.height, widthDots);
}
