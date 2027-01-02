import React, { useCallback, useState } from 'react';
import { useFocusEffect } from '@react-navigation/native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { ModuleDetailScreen, DetailAction, DetailRow } from '@/components/ModuleDetailScreen';
import { useLanguage } from '@/contexts/LanguageContext';
import { useHasModule } from '@/hooks/useModuleAccess';
import { formatMonthDayTime, parseTs } from '@/utils/date';
import { money } from '@/utils/money';

interface InventoryEvent {
  uuid: string;
  event_type?: string | null;
  material_name?: string | null;
  lot_id?: string | null;
  quantity: number;
  created_at: string;
  notes?: string | null;
  cost_per_unit?: number | null;
  currency?: string | null;
  affect_original?: boolean | null;
  inventory_uuid?: string | null;
  reason?: string | null;
  stock_count_uuid?: string | null;
}

/**
 * One stock movement — the row that explains why a lot's quantity is what it is.
 *
 * Read-only: stock changes through purchase orders, batches, sales, stock counts and
 * write-offs, each of which can be undone where it was made. Editing or deleting one
 * movement here would leave that record saying something else.
 */
export default function MovementDetailScreen() {
  const { uuid } = useLocalSearchParams<{ uuid: string }>();
  const router = useRouter();
  const { t, tef } = useLanguage();
  const canSeeCounts = useHasModule('stock-counts');
  const [reloadKey, setReloadKey] = useState(0);

  useFocusEffect(
    useCallback(() => {
      setReloadKey((k) => k + 1);
    }, []),
  );


  const qty = (n?: number | null) =>
    n == null ? '—' : Number.isInteger(n) ? String(n) : Number(n).toFixed(2);

  const rows = (e: InventoryEvent): DetailRow[] => {
    return [
      [t('inventoryEvents.type'), e.event_type ? tef(e.event_type) : '—'],
      ...(e.reason ? [[t('stockCount.reason'), t(`stockReason.${e.reason}`)] as DetailRow] : []),
      [t('inventory.material'), e.material_name || t('inventory.unknownMaterial')],
      [t('inventory.lotId'), e.lot_id || '—'],
      [
        t('inventoryEvents.costPerUnit'),
        e.cost_per_unit != null
          ? money(e.cost_per_unit, e.currency)
          : t('inventory.costUnknown'),
      ],
      // what separates an opening balance from a correction, and why zeroing a lot
      // leaves its cost intact
      [
        t('inventoryEvents.affectsOriginal'),
        e.affect_original === true ? t('common.yes') : t('common.no'),
      ],
      [t('inventoryEvents.when'), formatMonthDayTime(parseTs(e.created_at))],
      [t('inventory.notes'), e.notes || '—', 'text'],
      [t('materials.uuid'), e.uuid],
    ];
  };

  const actions: DetailAction<InventoryEvent>[] = [
    {
      label: t('inventoryEvents.viewLot'),
      testID: 'movement-view-lot',
      visible: (e) => !!e.inventory_uuid,
      onPress: (e) => router.push(`/inventory/${e.inventory_uuid}`),
    },
    {
      label: t('stockCount.openCount'),
      testID: 'movement-view-count',
      visible: (e) => !!e.stock_count_uuid && canSeeCounts,
      onPress: (e) => router.push(`/stock-counts/${e.stock_count_uuid}`),
    },
  ];

  return (
    <ModuleDetailScreen<InventoryEvent>
      module="inventory-events"
      title={t('menu.inventoryEvents')}
      endpoint={`/inventory-event/${uuid}`}
      reloadKey={reloadKey}
      heading={(e) =>
        `${Number(e.quantity) > 0 ? '+' : ''}${qty(e.quantity)}`
      }
      rows={rows}
      actions={actions}
    />
  );
}
