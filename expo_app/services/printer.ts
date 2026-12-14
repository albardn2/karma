import AsyncStorage from '@react-native-async-storage/async-storage';
import { PermissionsAndroid, Platform } from 'react-native';
import { BleManager, type Characteristic, type Device, State } from 'react-native-ble-plx';

/**
 * Portable thermal printers over Bluetooth Low Energy. iOS reaches no other kind
 * without Apple's MFi program, and most portable ESC/POS printers sold today are
 * dual-mode, so BLE serves iPhones and Android phones alike.
 */

export interface SavedPrinter {
  id: string;
  name: string;
}

export type PrinterFailure =
  | 'permission'
  | 'bluetoothOff'
  | 'unsupported'
  | 'unreachable'
  | 'noPrintChannel'
  | 'sendFailed';

export class PrinterError extends Error {
  constructor(readonly reason: PrinterFailure, cause?: unknown) {
    super(`printer: ${reason}${cause instanceof Error ? ` (${cause.message})` : ''}`);
  }
}

const SAVED_PRINTER_KEY = 'printer.saved.v1';

// The print channels of the common printer chipsets, tried before any other
// writable characteristic the printer exposes.
const PRINT_SERVICES = [
  '000018f0-0000-1000-8000-00805f9b34fb',
  'e7810a71-73ae-499d-8c15-faa9aef0c3f2',
  '49535343-fe7d-4ae5-8fa9-9fafd205e455',
  '0000ff00-0000-1000-8000-00805f9b34fb',
];

const POWER_ON_WAIT_MS = 4000;
const CONNECT_TIMEOUT_MS = 10000;
const SCAN_DURATION_MS = 12000;
const ANDROID_MTU = 185;
const MIN_CHUNK = 20;
const MAX_CHUNK = 180;
// Writes without response are not flow-controlled: pacing them keeps a small
// printer buffer from overflowing and dropping rows.
const WRITE_PACE_MS = 15;
// Lets the last unacknowledged chunks reach the printer before disconnecting.
const DRAIN_MS = 800;

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

let manager: BleManager | null = null;
const ble = () => (manager ??= new BleManager());

export async function loadSavedPrinter(): Promise<SavedPrinter | null> {
  const raw = await AsyncStorage.getItem(SAVED_PRINTER_KEY);
  return raw ? (JSON.parse(raw) as SavedPrinter) : null;
}

export async function savePrinter(printer: SavedPrinter): Promise<void> {
  await AsyncStorage.setItem(SAVED_PRINTER_KEY, JSON.stringify(printer));
}

async function ensureAndroidPermissions(): Promise<void> {
  if (Platform.OS !== 'android') return;
  // Scanning without the neverForLocation assertion also needs location.
  const wanted =
    Platform.Version >= 31
      ? [
          PermissionsAndroid.PERMISSIONS.BLUETOOTH_SCAN,
          PermissionsAndroid.PERMISSIONS.BLUETOOTH_CONNECT,
          PermissionsAndroid.PERMISSIONS.ACCESS_FINE_LOCATION,
        ]
      : [PermissionsAndroid.PERMISSIONS.ACCESS_FINE_LOCATION];
  const results = await PermissionsAndroid.requestMultiple(wanted);
  if (wanted.some((permission) => results[permission] !== PermissionsAndroid.RESULTS.GRANTED)) {
    throw new PrinterError('permission');
  }
}

/** Bluetooth is on and this app may use it; iOS asks for permission on first use. */
async function readyManager(): Promise<BleManager> {
  await ensureAndroidPermissions();
  const manager = ble();
  const state = await new Promise<State>((resolve) => {
    const timer = setTimeout(() => {
      subscription.remove();
      manager.state().then(resolve);
    }, POWER_ON_WAIT_MS);
    const subscription = manager.onStateChange((next) => {
      if (next === State.Unknown || next === State.Resetting) return;
      clearTimeout(timer);
      subscription.remove();
      resolve(next);
    }, true);
  });
  if (state === State.PoweredOn) return manager;
  if (state === State.Unauthorized) throw new PrinterError('permission');
  if (state === State.Unsupported) throw new PrinterError('unsupported');
  throw new PrinterError('bluetoothOff');
}

/**
 * Lists nearby Bluetooth devices that have a name, each once, for a short while.
 * Returns a function that stops early.
 */
export async function scanForPrinters(
  onFound: (printer: SavedPrinter) => void,
  onDone: () => void,
): Promise<() => void> {
  const manager = await readyManager();
  const seen = new Set<string>();
  let stopped = false;
  const stop = () => {
    if (stopped) return;
    stopped = true;
    clearTimeout(timer);
    manager.stopDeviceScan();
    onDone();
  };
  const timer = setTimeout(stop, SCAN_DURATION_MS);
  await manager.startDeviceScan(null, { allowDuplicates: false }, (error, device) => {
    if (error) {
      stop();
      return;
    }
    const name = device?.name ?? device?.localName;
    if (!device || !name || seen.has(device.id)) return;
    seen.add(device.id);
    onFound({ id: device.id, name });
  });
  return stop;
}

async function printChannel(device: Device): Promise<Characteristic> {
  const services = await device.services();
  const rank = (uuid: string) => {
    const index = PRINT_SERVICES.indexOf(uuid.toLowerCase());
    return index === -1 ? PRINT_SERVICES.length : index;
  };
  services.sort((a, b) => rank(a.uuid) - rank(b.uuid));
  for (const service of services) {
    const characteristics = await service.characteristics();
    const writable = characteristics.find(
      (c) => c.isWritableWithoutResponse || c.isWritableWithResponse,
    );
    if (writable) return writable;
  }
  throw new PrinterError('noPrintChannel');
}

function toBase64(bytes: Uint8Array): string {
  return btoa(String.fromCharCode(...bytes));
}

/** Sends one print job, connecting for it and disconnecting after. */
export async function sendToPrinter(
  printer: SavedPrinter,
  job: Uint8Array,
  onProgress: (fraction: number) => void,
): Promise<void> {
  const manager = await readyManager();
  let device: Device;
  try {
    device = await manager.connectToDevice(printer.id, { timeout: CONNECT_TIMEOUT_MS });
    device = await device.discoverAllServicesAndCharacteristics();
  } catch (error) {
    throw new PrinterError('unreachable', error);
  }
  try {
    if (Platform.OS === 'android') {
      device = await device.requestMTU(ANDROID_MTU).catch(() => device);
    }
    const channel = await printChannel(device);
    const chunkSize = Math.max(MIN_CHUNK, Math.min(device.mtu - 3, MAX_CHUNK));
    for (let offset = 0; offset < job.length; offset += chunkSize) {
      const chunk = toBase64(job.subarray(offset, offset + chunkSize));
      try {
        if (channel.isWritableWithoutResponse) {
          await channel.writeWithoutResponse(chunk);
          await sleep(WRITE_PACE_MS);
        } else {
          await channel.writeWithResponse(chunk);
        }
      } catch (error) {
        throw new PrinterError('sendFailed', error);
      }
      onProgress(Math.min(1, (offset + chunkSize) / job.length));
    }
    await sleep(DRAIN_MS);
  } finally {
    await manager.cancelDeviceConnection(printer.id).catch(() => undefined);
  }
}
