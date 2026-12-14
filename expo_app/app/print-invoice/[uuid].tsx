import React, { useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  PixelRatio,
  ScrollView,
  StyleSheet,
  TouchableOpacity,
  useWindowDimensions,
  View,
} from 'react-native';
import { Stack, useLocalSearchParams } from 'expo-router';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { ThemedText } from '@/components/ThemedText';
import { ThemedView } from '@/components/ThemedView';
import { NativeHeader } from '@/components/layout/NativeHeader';
import { BottomSheetModal } from '@/components/BottomSheetModal';
import { ReceiptView } from '@/components/invoicePrinting/ReceiptView';
import { useLanguage } from '@/contexts/LanguageContext';
import { useApiQuery } from '@/hooks/useApiQuery';
import { type InvoiceReceipt, type InvoiceTemplatePage, receiptCopies } from '@/utils/invoiceReceipt';
import { rasterJob } from '@/utils/escpos';
import { snapshotReceipt } from '@/utils/receiptSnapshot';
import {
  loadSavedPrinter,
  PrinterError,
  type PrinterFailure,
  savePrinter,
  type SavedPrinter,
  scanForPrinters,
  sendToPrinter,
} from '@/services/printer';

type PrintStatus =
  | { kind: 'idle' }
  | { kind: 'preparing' }
  | { kind: 'sending'; progress: number }
  | { kind: 'done' }
  | { kind: 'failed'; reason: PrinterFailure };

const PRIMARY = '#5469D4';
const SCREEN_PADDING = 16;

/** Prints one invoice on the driver's Bluetooth printer, with the chosen template. */
export default function PrintInvoiceScreen() {
  const { t } = useLanguage();
  const insets = useSafeAreaInsets();
  const { width: screenWidth } = useWindowDimensions();
  const { uuid } = useLocalSearchParams<{ uuid: string }>();

  const [templateUuid, setTemplateUuid] = useState<string | null>(null);
  const receiptPath = uuid
    ? `/invoice/${uuid}/receipt${templateUuid ? `?template_uuid=${templateUuid}` : ''}`
    : null;
  const receiptQuery = useApiQuery<InvoiceReceipt>(receiptPath);
  const templatesQuery = useApiQuery<InvoiceTemplatePage>('/invoice-template/?per_page=100');
  const receipt = receiptQuery.data;
  const templates = templatesQuery.data?.invoice_templates ?? [];

  const [printer, setPrinter] = useState<SavedPrinter | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [status, setStatus] = useState<PrintStatus>({ kind: 'idle' });
  useEffect(() => {
    loadSavedPrinter().then(setPrinter);
  }, []);

  // What the printer gets, one view per copy: one screen pixel per dot, drawn off screen.
  const captureViews = useRef<(View | null)[]>([]);
  const copies = receipt ? receiptCopies(receipt.template) : [];

  const busy = status.kind === 'preparing' || status.kind === 'sending';

  const print = async () => {
    const views = captureViews.current.slice(0, copies.length);
    if (!receipt || views.length < copies.length || views.some((view) => !view)) return;
    if (!printer) {
      setPickerOpen(true);
      return;
    }
    setStatus({ kind: 'preparing' });
    try {
      const bitmaps = [];
      for (const view of views as View[]) {
        bitmaps.push(await snapshotReceipt(view, receipt.template.printable_dots));
      }
      setStatus({ kind: 'sending', progress: 0 });
      await sendToPrinter(printer, rasterJob(bitmaps), (progress) =>
        setStatus({ kind: 'sending', progress }),
      );
      setStatus({ kind: 'done' });
    } catch (error) {
      setStatus({ kind: 'failed', reason: error instanceof PrinterError ? error.reason : 'sendFailed' });
    }
  };

  const choosePrinter = async (chosen: SavedPrinter) => {
    await savePrinter(chosen);
    setPrinter(chosen);
    setPickerOpen(false);
    setStatus({ kind: 'idle' });
  };

  const previewDot = receipt
    ? Math.min(1, (screenWidth - 4 * SCREEN_PADDING) / receipt.template.printable_dots)
    : 1;

  return (
    <ThemedView style={styles.container}>
      <Stack.Screen options={{ headerShown: false }} />
      <NativeHeader title={t('print.title')} />

      {receiptQuery.isLoading ? (
        <View style={styles.centre}>
          <ActivityIndicator size="large" color={PRIMARY} />
        </View>
      ) : receiptQuery.isError || !receipt ? (
        <View style={styles.centre}>
          <ThemedText style={styles.stateText} testID="print-load-error">
            {t('moduleList.failed')}
          </ThemedText>
          <TouchableOpacity style={styles.retry} onPress={() => receiptQuery.refetch()}>
            <ThemedText style={styles.retryText}>{t('moduleList.retry')}</ThemedText>
          </TouchableOpacity>
        </View>
      ) : (
        <>
          <ScrollView contentContainerStyle={[styles.body, { paddingBottom: 140 + insets.bottom }]}>
            {templates.length > 1 && (
              <View style={styles.chips}>
                {templates.map((template) => {
                  const selected = template.uuid === receipt.template.uuid;
                  return (
                    <TouchableOpacity
                      key={template.uuid}
                      style={[styles.chip, selected && styles.chipSelected]}
                      onPress={() => setTemplateUuid(template.uuid)}
                      testID={`print-template-${template.uuid}`}
                    >
                      <ThemedText style={[styles.chipText, selected && styles.chipTextSelected]}>
                        {template.name}
                      </ThemedText>
                    </TouchableOpacity>
                  );
                })}
              </View>
            )}

            <View style={styles.previewBox} testID="print-preview">
              <ReceiptView receipt={receipt} dot={previewDot} copy={copies[0]} />
            </View>
            {copies.length > 1 && (
              <ThemedText style={styles.copiesNote} testID="print-copies-note">
                {t('print.twoCopies')}
              </ThemedText>
            )}

            <View style={styles.card}>
              <View style={styles.printerText}>
                <ThemedText style={styles.cardLabel}>{t('print.printer')}</ThemedText>
                <ThemedText style={styles.printerName} testID="print-printer-name">
                  {printer?.name ?? t('print.noPrinter')}
                </ThemedText>
              </View>
              <TouchableOpacity
                style={styles.secondaryBtn}
                onPress={() => setPickerOpen(true)}
                disabled={busy}
                testID="print-choose-printer"
              >
                <ThemedText style={styles.secondaryBtnText}>
                  {printer ? t('print.change') : t('print.choose')}
                </ThemedText>
              </TouchableOpacity>
            </View>
          </ScrollView>

          <View style={[styles.footer, { paddingBottom: 12 + insets.bottom }]}>
            <StatusLine status={status} />
            <TouchableOpacity
              style={[styles.printBtn, busy && styles.printBtnBusy]}
              onPress={print}
              disabled={busy}
              testID="print-button"
            >
              {busy ? (
                <ActivityIndicator color="#fff" />
              ) : (
                <ThemedText style={styles.printBtnText}>
                  {status.kind === 'done' ? t('print.printAgain') : t('print.print')}
                </ThemedText>
              )}
            </TouchableOpacity>
          </View>

          <View style={styles.offscreen} pointerEvents="none">
            {copies.map((copy, index) => (
              <ReceiptView
                key={copy ?? 'single'}
                ref={(view) => {
                  captureViews.current[index] = view;
                }}
                receipt={receipt}
                dot={1 / PixelRatio.get()}
                copy={copy}
              />
            ))}
          </View>
        </>
      )}

      <PrinterPicker
        visible={pickerOpen}
        onClose={() => setPickerOpen(false)}
        onChoose={choosePrinter}
      />
    </ThemedView>
  );
}

function StatusLine({ status }: { status: PrintStatus }) {
  const { t } = useLanguage();
  if (status.kind === 'idle') return null;
  const text =
    status.kind === 'preparing'
      ? t('print.preparing')
      : status.kind === 'sending'
        ? t('print.sending', { percent: Math.round(status.progress * 100) })
        : status.kind === 'done'
          ? t('print.done')
          : t(`print.failed.${status.reason}`);
  return (
    <ThemedText
      style={[styles.status, status.kind === 'failed' && styles.statusFailed]}
      testID="print-status"
    >
      {text}
    </ThemedText>
  );
}

function PrinterPicker({
  visible,
  onClose,
  onChoose,
}: {
  visible: boolean;
  onClose: () => void;
  onChoose: (printer: SavedPrinter) => void;
}) {
  const { t } = useLanguage();
  const [found, setFound] = useState<SavedPrinter[]>([]);
  const [scanning, setScanning] = useState(false);
  const [failure, setFailure] = useState<PrinterFailure | null>(null);
  const stopScan = useRef<(() => void) | null>(null);

  const scan = async () => {
    stopScan.current?.();
    setFound([]);
    setFailure(null);
    setScanning(true);
    try {
      stopScan.current = await scanForPrinters(
        (printer) => setFound((list) => [...list, printer]),
        () => setScanning(false),
      );
    } catch (error) {
      setScanning(false);
      setFailure(error instanceof PrinterError ? error.reason : 'unreachable');
    }
  };

  useEffect(() => {
    if (!visible) return;
    scan();
    return () => {
      stopScan.current?.();
      stopScan.current = null;
    };
    // a fresh scan each time the sheet opens
  }, [visible]);

  return (
    <BottomSheetModal visible={visible} onClose={onClose} title={t('print.choosePrinter')}>
      <ThemedText style={styles.pickerHint}>{t('print.pickerHint')}</ThemedText>
      {failure && (
        <ThemedText style={[styles.status, styles.statusFailed]}>{t(`print.failed.${failure}`)}</ThemedText>
      )}
      <ScrollView style={styles.pickerList}>
        {found.map((printer) => (
          <TouchableOpacity
            key={printer.id}
            style={styles.pickerRow}
            onPress={() => onChoose(printer)}
            testID={`print-found-${printer.id}`}
          >
            <ThemedText style={styles.printerName}>{printer.name}</ThemedText>
          </TouchableOpacity>
        ))}
        {!scanning && !failure && found.length === 0 && (
          <ThemedText style={styles.pickerEmpty}>{t('print.noneFound')}</ThemedText>
        )}
      </ScrollView>
      {scanning ? (
        <View style={styles.scanningRow}>
          <ActivityIndicator color={PRIMARY} />
          <ThemedText style={styles.pickerHint}>{t('print.scanning')}</ThemedText>
        </View>
      ) : (
        <TouchableOpacity style={styles.secondaryBtn} onPress={scan} testID="print-scan-again">
          <ThemedText style={styles.secondaryBtnText}>{t('print.scanAgain')}</ThemedText>
        </TouchableOpacity>
      )}
    </BottomSheetModal>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1 },
  centre: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 12, padding: 24 },
  stateText: { textAlign: 'center' },
  retry: { paddingHorizontal: 18, paddingVertical: 10, borderRadius: 8, backgroundColor: PRIMARY },
  retryText: { color: '#fff', fontWeight: '600' },
  body: { padding: SCREEN_PADDING, gap: 14 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  chip: {
    paddingHorizontal: 12,
    paddingVertical: 7,
    borderRadius: 16,
    borderWidth: 1,
    borderColor: '#d0d5dd',
    backgroundColor: '#fff',
  },
  chipSelected: { backgroundColor: PRIMARY, borderColor: PRIMARY },
  chipText: { fontSize: 14 },
  chipTextSelected: { color: '#fff', fontWeight: '600' },
  previewBox: {
    alignItems: 'center',
    backgroundColor: '#eef0f3',
    borderRadius: 10,
    padding: SCREEN_PADDING,
  },
  card: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    padding: 14,
    borderRadius: 10,
    borderWidth: 1,
    borderColor: '#e4e7ec',
    backgroundColor: '#fff',
  },
  printerText: { flex: 1 },
  cardLabel: { fontSize: 13, color: '#667085' },
  printerName: { fontSize: 16, fontWeight: '600' },
  secondaryBtn: {
    paddingHorizontal: 14,
    paddingVertical: 9,
    borderRadius: 8,
    borderWidth: 1,
    borderColor: PRIMARY,
    alignItems: 'center',
  },
  secondaryBtnText: { color: PRIMARY, fontWeight: '600' },
  footer: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: 0,
    paddingHorizontal: SCREEN_PADDING,
    paddingTop: 10,
    gap: 8,
    backgroundColor: '#fff',
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: '#d0d5dd',
  },
  status: { textAlign: 'center', fontSize: 14, color: '#475467' },
  statusFailed: { color: '#d92d20' },
  printBtn: { backgroundColor: PRIMARY, borderRadius: 10, paddingVertical: 14, alignItems: 'center' },
  printBtnBusy: { opacity: 0.7 },
  printBtnText: { color: '#fff', fontWeight: '700', fontSize: 16 },
  offscreen: { position: 'absolute', top: 0, left: -10000 },
  copiesNote: { textAlign: 'center', fontSize: 14, color: '#475467' },
  pickerHint: { fontSize: 13, color: '#667085', marginBottom: 8 },
  pickerList: { maxHeight: 280 },
  pickerRow: { paddingVertical: 14, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: '#e4e7ec' },
  pickerEmpty: { paddingVertical: 14, color: '#667085' },
  scanningRow: { flexDirection: 'row', alignItems: 'center', gap: 10, marginTop: 8 },
});
