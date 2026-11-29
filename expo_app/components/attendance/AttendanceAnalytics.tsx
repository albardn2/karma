import React, { useMemo, useState } from 'react';
import { ActivityIndicator, StyleSheet, TouchableOpacity, View } from 'react-native';
import { useRouter } from 'expo-router';
import { ThemedText } from '@/components/ThemedText';
import { FilterChip, ScrollingChipRow } from '@/components/FilterChips';
import { DateField } from '@/components/DateField';
import { PickerField } from '@/components/PickerField';
import { useLanguage } from '@/contexts/LanguageContext';
import { useApiQuery } from '@/hooks/useApiQuery';
import { plainDate } from '@/utils/date';
import {
  damascusTime,
  damascusToday,
  minuteOfDay,
  shiftDay,
  weekdayOf,
  type AttendanceAnalytics as Analytics,
  type AttendanceFigures,
  type AttendanceGroupBy,
  type AttendancePeriod,
  type EmployeePeriod,
} from '@/utils/attendance';

type RangePreset = 'thisWeek' | 'thisMonth' | 'lastMonth' | 'custom';
const PRESETS: RangePreset[] = ['thisWeek', 'thisMonth', 'lastMonth', 'custom'];
const GROUPS: AttendanceGroupBy[] = ['day', 'week', 'month'];
const SATURDAY = 6; // JavaScript getUTCDay()

function presetRange(preset: Exclude<RangePreset, 'custom'>): [string, string] {
  const today = damascusToday();
  if (preset === 'thisWeek') {
    return [shiftDay(today, -((weekdayOf(today) - SATURDAY + 7) % 7)), today];
  }
  const firstOfThis = `${today.slice(0, 7)}-01`;
  if (preset === 'thisMonth') return [firstOfThis, today];
  const lastOfPrevious = shiftDay(firstOfThis, -1);
  return [`${lastOfPrevious.slice(0, 7)}-01`, lastOfPrevious];
}

function sumFigures(periods: AttendancePeriod[]): AttendanceFigures {
  let firstInSum = 0;
  let firstInCount = 0;
  const total: AttendanceFigures = {
    workdays: 0, days_present: 0, days_absent: 0, days_late: 0,
    late_minutes: 0, missing_out_days: 0, worked_minutes: 0, avg_first_in_minute: null,
  };
  for (const { totals: f } of periods) {
    total.workdays += f.workdays;
    total.days_present += f.days_present;
    total.days_absent += f.days_absent;
    total.days_late += f.days_late;
    total.late_minutes += f.late_minutes;
    total.missing_out_days += f.missing_out_days;
    total.worked_minutes += f.worked_minutes;
    if (f.avg_first_in_minute !== null) {
      firstInSum += f.avg_first_in_minute * f.days_present;
      firstInCount += f.days_present;
    }
  }
  total.avg_first_in_minute = firstInCount ? Math.round(firstInSum / firstInCount) : null;
  return total;
}

function useDuration() {
  const { t } = useLanguage();
  return (minutes: number) => t('hr.hoursMinutes', { h: Math.floor(minutes / 60), m: minutes % 60 });
}

function SummaryTiles({ totals }: { totals: AttendanceFigures }) {
  const { t } = useLanguage();
  const duration = useDuration();
  const tiles: Array<[string, string | number]> = [
    [t('hr.daysPresent'), totals.days_present],
    [t('hr.daysAbsent'), totals.days_absent],
    [t('hr.daysLate'), totals.days_late],
    [t('hr.timePresent'), duration(totals.worked_minutes)],
    [t('hr.missingOut'), totals.missing_out_days],
    [t('hr.avgFirstIn'), minuteOfDay(totals.avg_first_in_minute)],
  ];
  return (
    <View style={styles.tiles}>
      {tiles.map(([label, value]) => (
        <View key={label} style={styles.tile}>
          <ThemedText style={styles.tileLabel}>{label}</ThemedText>
          <ThemedText style={styles.tileValue}>{value}</ThemedText>
        </View>
      ))}
    </View>
  );
}

function Fact({ label, value, tone }: { label: string; value: string; tone?: 'bad' | 'warn' }) {
  return (
    <View style={styles.fact}>
      <ThemedText style={styles.factLabel}>{label}</ThemedText>
      <ThemedText style={[styles.factValue, tone === 'bad' && styles.bad, tone === 'warn' && styles.warn]}>
        {value}
      </ThemedText>
    </View>
  );
}

function EmployeeRow({ row, single, day }: { row: EmployeePeriod; single: boolean; day: string }) {
  const { t } = useLanguage();
  const router = useRouter();
  const duration = useDuration();
  const absent = single && row.days_absent > 0;
  const late = row.days_late
    ? single
      ? t('hr.lateBy', { m: row.late_minutes })
      : t('hr.lateDays', { n: row.days_late, m: row.late_minutes })
    : '—';
  const missing = row.missing_out_days ? (single ? t('hr.yes') : String(row.missing_out_days)) : '—';
  return (
    <View style={styles.employee}>
      <View style={styles.employeeHead}>
        <ThemedText style={[styles.employeeName, absent && styles.bad]}>
          {row.full_name}
          {absent ? ` · ${t('hr.absent')}` : ''}
        </ThemedText>
        <TouchableOpacity
          hitSlop={8}
          onPress={() =>
            router.push({
              pathname: '/hr/corrections',
              params: { employee_uuid: row.employee_uuid, name: row.full_name, day },
            })
          }
          testID={`hr-corrections-${row.employee_uuid}`}
        >
          <ThemedText style={styles.link}>{t('hr.corrections')}</ThemedText>
        </TouchableOpacity>
      </View>
      <View style={styles.facts}>
        {single ? (
          <>
            <Fact label={t('hr.firstIn')} value={damascusTime(row.first_in)} />
            <Fact label={t('hr.lastOut')} value={damascusTime(row.last_out)} />
          </>
        ) : (
          <>
            <Fact label={t('hr.daysPresent')} value={t('hr.ofWorkdays', { n: row.days_present, total: row.workdays })} />
            <Fact label={t('hr.daysAbsent')} value={String(row.days_absent)} tone={row.days_absent ? 'bad' : undefined} />
            <Fact label={t('hr.avgFirstIn')} value={minuteOfDay(row.avg_first_in_minute)} />
          </>
        )}
        <Fact label={t('hr.timePresent')} value={duration(row.worked_minutes)} />
        <Fact label={t('hr.late')} value={late} tone={row.days_late ? 'warn' : undefined} />
        <Fact label={t('hr.missingOut')} value={missing} tone={row.missing_out_days ? 'warn' : undefined} />
      </View>
    </View>
  );
}

function PeriodBlock({ period }: { period: AttendancePeriod }) {
  const single = period.start === period.end;
  const title = single ? plainDate(period.start) : `${plainDate(period.start)} – ${plainDate(period.end)}`;
  return (
    <View style={styles.block}>
      <ThemedText style={styles.blockTitle}>{title}</ThemedText>
      {period.rows.map((r) => (
        <EmployeeRow key={r.employee_uuid} row={r} single={single} day={period.end} />
      ))}
    </View>
  );
}

/** Admin-only attendance analytics; the backend refuses every other role. */
export function AttendanceAnalytics() {
  const { t } = useLanguage();
  const router = useRouter();
  const [preset, setPreset] = useState<RangePreset>('thisMonth');
  const [custom, setCustom] = useState<[string, string]>(presetRange('thisMonth'));
  const [groupBy, setGroupBy] = useState<AttendanceGroupBy>('week');
  const [employee, setEmployee] = useState<{ uuid: string; name: string }>({ uuid: '', name: '' });

  const [start, end] = preset === 'custom' ? custom : presetRange(preset);
  const validRange = !!start && !!end && start <= end;
  const query = new URLSearchParams({ start, end, group_by: groupBy });
  if (employee.uuid) query.set('employee_uuid', employee.uuid);
  const data = useApiQuery<Analytics>(validRange ? `/attendance/analytics?${query.toString()}` : null);

  const totals = useMemo(() => (data.data ? sumFigures(data.data.periods) : null), [data.data]);
  // newest period first: the one an admin usually opens this for
  const periods = useMemo(() => [...(data.data?.periods ?? [])].reverse(), [data.data]);

  return (
    <View style={styles.root}>
      <ScrollingChipRow inset={20}>
        {PRESETS.map((p) => (
          <FilterChip key={p} label={t(`hr.range_${p}`)} active={preset === p} onPress={() => setPreset(p)}
                      testID={`hr-range-${p}`} />
        ))}
      </ScrollingChipRow>
      {preset === 'custom' && (
        <View style={styles.dates}>
          <View style={styles.dateField}>
            <DateField title={t('hr.from')} value={custom[0]} onChange={(v) => setCustom([v, custom[1]])} />
          </View>
          <View style={styles.dateField}>
            <DateField title={t('hr.to')} value={custom[1]} onChange={(v) => setCustom([custom[0], v])} />
          </View>
        </View>
      )}
      <ScrollingChipRow inset={20}>
        {GROUPS.map((g) => (
          <FilterChip key={g} label={t(`hr.group_${g}`)} active={groupBy === g} onPress={() => setGroupBy(g)}
                      testID={`hr-group-${g}`} />
        ))}
      </ScrollingChipRow>
      <ThemedText style={styles.fieldLabel}>{t('hr.employee')}</ThemedText>
      <View style={styles.employeePicker}>
        <View style={styles.pickerField}>
          <PickerField
            spec={{
              endpoint: '/employee/',
              itemsKey: 'employees',
              searchParam: 'full_name',
              label: (e) => e.full_name,
              value: (e) => e.uuid,
            }}
            value={employee.uuid}
            initialLabel={employee.name || t('hr.allEmployees')}
            onChange={(uuid, name) => setEmployee({ uuid, name })}
            testID="hr-employee"
          />
        </View>
        {!!employee.uuid && (
          <TouchableOpacity onPress={() => setEmployee({ uuid: '', name: '' })} hitSlop={8}>
            <ThemedText style={styles.link}>{t('hr.allEmployees')}</ThemedText>
          </TouchableOpacity>
        )}
      </View>

      {!validRange ? (
        <ThemedText style={styles.bad}>{t('hr.invalidRange')}</ThemedText>
      ) : data.isPending ? (
        <ActivityIndicator size="large" color="#5469D4" style={styles.spinner} />
      ) : data.isError ? (
        <View style={styles.centre}>
          <ThemedText style={styles.muted}>{t('hr.loadFailed')}</ThemedText>
          <TouchableOpacity style={styles.retry} onPress={() => data.refetch()}>
            <ThemedText style={styles.retryText}>{t('moduleList.retry')}</ThemedText>
          </TouchableOpacity>
        </View>
      ) : data.data && totals ? (
        <>
          <SummaryTiles totals={totals} />
          <TouchableOpacity
            style={styles.policyButton}
            onPress={() => router.push('/hr/policy')}
            testID="hr-working-hours"
          >
            <ThemedText style={styles.policyButtonText}>{t('hr.workingHours')}</ThemedText>
          </TouchableOpacity>
          {!data.data.policy.is_custom && <ThemedText style={styles.note}>{t('hr.defaultPolicyNote')}</ThemedText>}
          {periods.map((p) => (
            <PeriodBlock key={p.start} period={p} />
          ))}
        </>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  root: { gap: 12 },
  dates: { flexDirection: 'row', gap: 10 },
  dateField: { flex: 1 },
  fieldLabel: { fontSize: 13, fontWeight: '600', color: '#374151', textAlign: 'left', marginBottom: -6 },
  employeePicker: { flexDirection: 'row', alignItems: 'center', gap: 10 },
  pickerField: { flex: 1 },
  link: { color: '#5469D4', fontSize: 13, fontWeight: '600' },
  spinner: { marginTop: 32 },
  centre: { alignItems: 'center', gap: 10, padding: 24 },
  muted: { color: '#6b7280', fontSize: 14, textAlign: 'center' },
  retry: { backgroundColor: '#5469D4', paddingHorizontal: 20, paddingVertical: 10, borderRadius: 10 },
  retryText: { color: '#fff', fontWeight: '600' },
  tiles: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  tile: { backgroundColor: '#fff', borderRadius: 12, padding: 12, flexGrow: 1, flexBasis: '30%' },
  tileLabel: { fontSize: 12, color: '#6b7280', textAlign: 'left' },
  tileValue: { fontSize: 20, fontWeight: '700', color: '#111827', textAlign: 'left' },
  policyButton: {
    alignSelf: 'flex-start',
    borderWidth: 1,
    borderColor: '#5469D4',
    borderRadius: 10,
    paddingHorizontal: 14,
    paddingVertical: 8,
  },
  policyButtonText: { color: '#5469D4', fontWeight: '600' },
  note: { fontSize: 12, color: '#6b7280', lineHeight: 17, textAlign: 'left' },
  block: { backgroundColor: '#fff', borderRadius: 12, padding: 14, gap: 10 },
  blockTitle: { fontSize: 14, fontWeight: '700', color: '#111827', textAlign: 'left' },
  employee: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: '#e5e7eb', paddingTop: 10, gap: 6 },
  employeeHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  employeeName: { flex: 1, fontSize: 15, fontWeight: '600', color: '#111827', textAlign: 'left' },
  facts: { flexDirection: 'row', flexWrap: 'wrap', rowGap: 6 },
  fact: { width: '33%', paddingEnd: 6 },
  factLabel: { fontSize: 11, color: '#6b7280', textAlign: 'left' },
  factValue: { fontSize: 13, color: '#111827', fontVariant: ['tabular-nums'], textAlign: 'left' },
  bad: { color: '#b91c1c' },
  warn: { color: '#b45309' },
});
