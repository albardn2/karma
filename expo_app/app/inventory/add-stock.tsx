import React from 'react';
import { useLocalSearchParams } from 'expo-router';
import { ModuleForm, FormField } from '@/components/ModuleForm';
import { useLanguage } from '@/contexts/LanguageContext';

/**
 * Add opening stock: a lot, its quantity and its cost in one request. The one form for
 * stock that no purchase order or batch brought in.
 *
 * Opened from a warehouse, a material or a lot, what that screen already knows arrives
 * as params and is filled in; from the inventory list both sides are picked.
 *
 * Cost and currency are required: stock without a cost makes every margin it touches
 * wrong, and free goods are entered as 0.
 */
export default function AddOpeningStockScreen() {
  const { material_uuid, material_name, warehouse_uuid, warehouse_name } =
    useLocalSearchParams<{
      material_uuid?: string;
      material_name?: string;
      warehouse_uuid?: string;
      warehouse_name?: string;
    }>();
  const { t, tef } = useLanguage();

  const fields: FormField[] = [
    {
      name: 'material_uuid',
      label: t('inventory.material'),
      required: true,
      kind: 'picker',
      picker: {
        endpoint: '/material/',
        itemsKey: 'materials',
        searchParam: 'name',
        label: (m) => m.name ?? '—',
        value: (m) => m.uuid,
        sublabel: (m) =>
          [m.sku, m.measure_unit ?? m.unit].filter(Boolean).join(' · ') || undefined,
      },
      pickerInitialLabel: material_name || undefined,
    },
    {
      name: 'warehouse_uuid',
      label: t('inventory.warehouse'),
      required: true,
      kind: 'picker',
      picker: {
        endpoint: '/warehouse/',
        itemsKey: 'warehouses',
        searchParam: 'name',
        label: (w) => w.name ?? '—',
        value: (w) => w.uuid,
      },
      pickerInitialLabel: warehouse_name || undefined,
    },
    { name: 'quantity', label: t('inventory.quantity'), required: true, kind: 'number', min: 0.0001 },
    {
      name: 'cost_per_unit',
      label: t('inventory.costPerUnit'),
      placeholder: t('openingStock.costHint'),
      required: true,
      kind: 'number',
      min: 0,
    },
    {
      name: 'currency',
      label: t('financialAccounts.currency'),
      required: true,
      kind: 'select',
      options: ['USD', 'SYP'].map((v) => ({ value: v, label: tef(v) })),
    },
    { name: 'lot_id', label: t('inventory.lotId'), placeholder: t('openingStock.lotEmpty') },
    { name: 'expiration_date', label: t('inventory.expiry'), kind: 'date' },
    { name: 'notes', label: t('inventory.notes'), kind: 'multiline' },
  ];

  return (
    <ModuleForm
      module="inventory"
      title={t('openingStock.add')}
      note={t('openingStock.hint')}
      fields={fields}
      initial={{
        material_uuid: material_uuid ?? '',
        warehouse_uuid: warehouse_uuid ?? '',
      }}
      transform={(body) => {
        const out = { ...body };
        // NAIVE local midnight, no Z and no offset: on this route an offset is
        // honoured, so +03:00 midnight stores as the previous day's 21:00 and the
        // expiry silently reads a day early
        if (out.expiration_date) out.expiration_date = `${out.expiration_date}T00:00:00`;
        return out;
      }}
      method="POST"
      endpoint="/inventory/manual-add"
    />
  );
}
