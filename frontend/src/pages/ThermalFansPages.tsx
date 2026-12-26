import React from 'react';
import { Fan, Lock, Thermometer } from 'lucide-react';
import { LiveSeriesPoint } from '../hooks/useTelemetry';
import { SensorDescriptor, UnitPreferences } from '../types';
import { convertTemp, formatNum, formatPct, formatTemp } from '../utils/format';
import { KindBadge } from '../components/Badges';
import { EChartBox } from '../components/EChartBox';

interface ThermalPageProps {
  tfData: Record<string, any>;
  allSensors: SensorDescriptor[];
  units: UnitPreferences;
  onInspect: (id: string) => void;
  getSeries: (key: string) => LiveSeriesPoint[];
}

export const ThermalPage: React.FC<ThermalPageProps> = ({
  tfData,
  allSensors,
  units,
  onInspect,
  getSeries,
}) => {
  const zones: any[] = tfData?.thermal_zones || [];
  const tempSensors = allSensors.filter(
    (s) => s.unit === 'C' && s.availability_status === 'available'
  );

  // Group duplicate thermal exposures
  const dupGroups: Record<string, SensorDescriptor[]> = {};
  for (const ts of tempSensors) {
    if (ts.duplicate_group_id) {
      (dupGroups[ts.duplicate_group_id] = dupGroups[ts.duplicate_group_id] || []).push(ts);
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-base font-semibold text-slate-100 flex items-center gap-2">
            <Thermometer className="w-4 h-4 text-rose-400" />
            Platform Thermal Monitoring & Cross-Interface Duplicate Correlation
          </h1>
          <p className="text-xs text-slate-400">
            Enumerating {tempSensors.length} active thermal channels across coretemp, NVML, NVMe, Dell EC (SMM/DDV/Alienware WMI), ACPI zones, BAT0, and iwlwifi.
          </p>
        </div>
      </div>

      <EChartBox
        title="Multi-Subsystem Live Thermal Telemetry"
        subtitle={`°${units.temperature}`}
        unit={units.temperature === 'K' ? 'K' : `°${units.temperature}`}
        series={[
          {
            name: 'CPU Package',
            color: '#fb7185',
            data: getSeries('ov.cpu_temp_c').map((p) => ({
              ts: p.ts,
              val: convertTemp(p.val, units.temperature) ?? p.val,
            })),
          },
          {
            name: 'RTX 3060 Die',
            color: '#34d399',
            data: getSeries('ov.nvidia_temp_c').map((p) => ({
              ts: p.ts,
              val: convertTemp(p.val, units.temperature) ?? p.val,
            })),
          },
          {
            name: '990 PRO Composite',
            color: '#38bdf8',
            data: getSeries('ov.ssd_composite_temp_c').map((p) => ({
              ts: p.ts,
              val: convertTemp(p.val, units.temperature) ?? p.val,
            })),
          },
          {
            name: '990 PRO ASIC S2',
            color: '#f59e0b',
            data: getSeries('ov.ssd_sensor2_temp_c').map((p) => ({
              ts: p.ts,
              val: convertTemp(p.val, units.temperature) ?? p.val,
            })),
          },
        ]}
      />

      {/* Duplicate Sensor Correlation Groups */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2.5">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          Verified Duplicate Physical Sensor Correlation Groups ({Object.keys(dupGroups).length} Groups)
        </h2>
        <p className="text-[11px] text-slate-400">
          Source-specific raw readings are preserved below while designating one primary logical source to prevent double-counting.
        </p>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
          {Object.entries(dupGroups).map(([gid, items]) => (
            <div key={gid} className="bg-slate-900/70 border border-slate-800 rounded p-2.5 space-y-1.5 text-xs font-mono">
              <div className="text-cyan-300 font-semibold">{gid}</div>
              {items.map((it) => (
                <div
                  key={it.sensor_id}
                  onClick={() => onInspect(it.sensor_id)}
                  className="flex items-center justify-between gap-2 py-0.5 cursor-pointer hover:text-cyan-200"
                >
                  <span className="truncate">
                    {it.is_primary_in_group ? '★ [PRIMARY] ' : '↳ [DUP] '}
                    {it.source} / {it.raw_label}
                  </span>
                  <span className="tabular-nums font-semibold shrink-0">
                    {formatTemp(Number(it.value), units.temperature)}
                  </span>
                </div>
              ))}
            </div>
          ))}
        </div>
      </div>

      {/* ACPI Thermal Zones Table */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          Kernel Thermal Zones (/sys/class/thermal/thermal_zone*)
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
              <tr>
                <th className="py-1.5 pr-3">Zone</th>
                <th className="py-1.5 pr-3">ACPI / Driver Type</th>
                <th className="py-1.5 pr-3">Live Temp</th>
                <th className="py-1.5 pr-3">Kernel Trip Points</th>
                <th className="py-1.5 pr-3">Filtered Sentinels</th>
                <th className="py-1.5">Correlation Note</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {zones.map((z) => (
                <tr key={z.zone}>
                  <td className="py-1.5 pr-3 text-cyan-300">{z.zone}</td>
                  <td className="py-1.5 pr-3 text-slate-100 font-semibold">{z.type}</td>
                  <td className="py-1.5 pr-3 tabular-nums text-rose-300">
                    {formatTemp(z.temperature_c, units.temperature)}
                  </td>
                  <td className="py-1.5 pr-3 text-slate-300">
                    {(z.valid_trip_points || []).length > 0
                      ? z.valid_trip_points
                          .map((tp: any) => `${tp.type}:${formatTemp(tp.temp_c, units.temperature)}`)
                          .join(', ')
                      : 'None active'}
                  </td>
                  <td className="py-1.5 pr-3 text-slate-500">
                    {z.sentinel_trips_filtered > 0
                      ? `${z.sentinel_trips_filtered}× (-274.0°C invalid)`
                      : '0'}
                  </td>
                  <td className="py-1.5 text-slate-400 font-sans">{z.correlation_note || 'Independent zone'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};

interface FansPageProps {
  tfData: Record<string, any>;
  onInspect: (id: string) => void;
  getSeries: (key: string) => LiveSeriesPoint[];
}

export const FansPage: React.FC<FansPageProps> = ({ tfData, onInspect, getSeries }) => {
  const logicalFans: any[] = tfData?.logical_fans || [];
  const rawFans: any[] = tfData?.raw_fan_channels || [];
  const coolingDevs: any[] = tfData?.cooling_devices || [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-base font-semibold text-slate-100 flex items-center gap-2">
            <Fan className="w-4 h-4 text-cyan-400" />
            Dell G15 5520 Dual EC Fans, Raw PWM Duty & Cooling Actuators
          </h1>
          <p className="text-xs text-slate-400">
            Actual Tachometer RPM, EC Target RPM, Raw PWM (0–255), and Driver-Specific Max Limits are maintained as strictly separate measurements.
          </p>
        </div>
        <span className="px-2.5 py-1 rounded bg-emerald-500/15 border border-emerald-500/30 text-xs font-mono text-emerald-300 flex items-center gap-1.5">
          <Lock className="w-3.5 h-3.5" /> Read-Only Policy (Zero PWM/EC Writes)
        </span>
      </div>

      {/* Logical Dual Fan Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {logicalFans.map((f) => (
          <div
            key={f.slot}
            onClick={() => onInspect(`fan.${f.slot}.rpm`)}
            className="bg-[#0e1522] border border-slate-800 hover:border-cyan-500/40 rounded-lg p-4 space-y-3 cursor-pointer"
          >
            <div className="flex items-center justify-between">
              <div>
                <div className="text-xs font-mono uppercase text-cyan-400">EC Slot {f.slot}</div>
                <h2 className="text-base font-semibold text-slate-100">{f.label}</h2>
              </div>
              <div className="text-right font-mono">
                <div className="text-2xl font-bold text-slate-100 tabular-nums">
                  {formatNum(f.rpm, 'RPM', 0)}
                </div>
                <div className="text-[11px] text-slate-400">
                  EC Target: {formatNum(f.target_rpm, 'RPM', 0)}
                </div>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-2.5 text-xs font-mono pt-1">
              <div className="bg-slate-900/80 border border-slate-800 rounded p-2.5">
                <div className="text-[10px] text-slate-500 flex justify-between">
                  <span>RAW PWM REGISTER</span>
                  <KindBadge kind="direct" />
                </div>
                <div className="text-sm text-amber-300 font-semibold mt-1">
                  {f.pwm_raw_0_255 != null ? `${f.pwm_raw_0_255} / 255` : 'N/A'} (Duty{' '}
                  {formatPct(f.pwm_duty_pct)})
                </div>
                <div className="text-[10px] text-slate-500 mt-0.5">
                  PWM mode={f.pwm_enable_mode ?? '—'} (NOT fan speed %)
                </div>
              </div>

              <div className="bg-slate-900/80 border border-slate-800 rounded p-2.5">
                <div className="text-[10px] text-slate-500 flex justify-between">
                  <span>TACHOMETER VS MAX</span>
                  <KindBadge kind="derived" />
                </div>
                <div className="space-y-0.5 mt-1 text-[11px]">
                  {Object.entries(f.reported_limits_by_driver || {}).map(([drv, lim]: [string, any]) => (
                    <div key={drv} className="flex justify-between">
                      <span className="text-slate-400">{drv} ({lim.max_rpm}):</span>
                      <span className="text-cyan-300 font-semibold">{formatPct(lim.derived_tach_pct)}</span>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        ))}
      </div>

      <EChartBox
        title="Live Dual Fan Tachometer History"
        subtitle="RPM (1.5s Polling)"
        unit="RPM"
        minY={0}
        series={[
          { name: 'CPU Fan (fan1)', color: '#38bdf8', data: getSeries('ov.cpu_fan_rpm') },
          { name: 'GPU Fan (fan2)', color: '#a78bfa', data: getSeries('ov.gpu_fan_rpm') },
        ]}
      />

      {/* Raw Fan Hwmon Exposures */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          Source-Specific Raw Fan Hwmon Exposures (alienware_wmi vs dell_ddv vs dell_smm)
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
              <tr>
                <th className="py-1.5 pr-3">Driver Chip</th>
                <th className="py-1.5 pr-3">Channel</th>
                <th className="py-1.5 pr-3">Raw Label</th>
                <th className="py-1.5 pr-3">Actual RPM</th>
                <th className="py-1.5 pr-3">Target RPM</th>
                <th className="py-1.5 pr-3">Reported Max</th>
                <th className="py-1.5 pr-3">Raw PWM</th>
                <th className="py-1.5">Sysfs Path</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {rawFans.map((rf, i) => (
                <tr key={i}>
                  <td className="py-1.5 pr-3 text-cyan-300">{rf.chip}</td>
                  <td className="py-1.5 pr-3 text-slate-200">{rf.channel}</td>
                  <td className="py-1.5 pr-3 text-slate-300">
                    {rf.label || <span className="text-amber-400/80">&lt;{rf.label_error}&gt;</span>}
                  </td>
                  <td className="py-1.5 pr-3 tabular-nums font-semibold">{rf.rpm ?? 'N/A'}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{rf.target_rpm ?? '—'}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{rf.max_rpm ?? '—'}</td>
                  <td className="py-1.5 pr-3 tabular-nums">
                    {rf.pwm_raw_0_255 != null ? `${rf.pwm_raw_0_255} (${rf.pwm_duty_pct}%)` : '—'}
                  </td>
                  <td className="py-1.5 text-slate-500 truncate max-w-xs" title={rf.path}>
                    {rf.path}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Kernel Cooling Devices */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          Kernel Thermal Cooling Devices ({coolingDevs.length})
        </h2>
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2 text-xs font-mono">
          {coolingDevs.map((cd) => (
            <div
              key={cd.device}
              className={`rounded border p-2 ${
                cd.active
                  ? 'border-cyan-500/40 bg-cyan-950/15 text-cyan-200'
                  : 'border-slate-800 bg-slate-900/60 text-slate-400'
              }`}
            >
              <div className="text-[10px] text-slate-500">{cd.device}</div>
              <div className="truncate font-semibold" title={cd.type}>
                {cd.type}
              </div>
              <div className="text-[11px] mt-0.5">
                State: {cd.cur_state} / {cd.max_state}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
