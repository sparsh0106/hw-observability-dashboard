import React, { useState } from 'react';
import { BatteryCharging, Cpu, PlugZap } from 'lucide-react';
import { SensorDescriptor, UnitPreferences } from '../types';
import { formatNum, formatPct, formatTemp } from '../utils/format';
import { KindBadge } from '../components/Badges';
import { MetricCard } from '../components/MetricCard';

interface BatteryPageProps {
  batData: Record<string, any>;
  sensorsByMetric: Record<string, SensorDescriptor>;
  units: UnitPreferences;
  onInspect: (id: string) => void;
}

export const BatteryPage: React.FC<BatteryPageProps> = ({
  batData,
  sensorsByMetric,
  units,
  onInspect,
}) => {
  const b0 = batData?.batteries?.[0];
  const pdom = batData?.power_domains || {};
  const usbPd: any[] = batData?.usb_pd_sources || [];
  const s = (m: string) => sensorsByMetric[m];

  if (!b0) {
    return <div className="text-xs font-mono text-slate-400">Discovering power_supply interfaces...</div>;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-base font-semibold text-slate-100 flex items-center gap-2">
            <BatteryCharging className="w-4 h-4 text-emerald-400" />
            {b0.manufacturer} {b0.model_name} ({b0.name}) & Platform Power Domains
          </h1>
          <p className="text-xs font-mono text-slate-400">
            Chemistry: {b0.technology} · Manufactured: {b0.manufacture_date || '—'} · AC Mains:{' '}
            <span className={batData.ac_online ? 'text-emerald-300' : 'text-amber-300'}>
              {batData.ac_online ? 'ONLINE' : 'OFFLINE (Battery)'}
            </span>
          </p>
        </div>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2.5">
        <MetricCard
          label="Charge Level"
          valueDisplay={formatPct(b0.capacity_pct, 0)}
          subtext={b0.status}
          sensor={s('battery.bat0.percentage')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Derived Health"
          valueDisplay={formatPct(b0.derived_health_pct, 2)}
          subtext="Full / Design * 100"
          sensor={s('battery.bat0.derived_health_pct')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Terminal Voltage"
          valueDisplay={formatNum(b0.voltage_now_v, 'V', 3)}
          subtext={`Design Min: ${b0.voltage_min_design_v} V`}
          sensor={s('battery.bat0.voltage_v')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Current"
          valueDisplay={formatNum(b0.current_now_a, 'A', 3)}
          subtext={`Rate: ${formatNum(b0.power_rate_w, 'W', 2)} (${b0.power_rate_kind})`}
          sensor={s('battery.bat0.current_a')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Remaining Charge"
          valueDisplay={formatNum(b0.charge_now_ah, 'Ah', 3)}
          subtext={`~${formatNum(b0.estimated_now_wh, 'Wh', 1)} nominal`}
          sensor={s('battery.bat0.charge_now_ah')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Full vs Design"
          valueDisplay={`${formatNum(b0.charge_full_ah, '', 2)} / ${formatNum(b0.charge_design_ah, 'Ah', 2)}`}
          subtext={`~${b0.estimated_full_wh} / ${b0.estimated_design_wh} Wh`}
          sensor={s('battery.bat0.charge_full_ah')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Pack Temp"
          valueDisplay={formatTemp(b0.temperature_c, units.temperature)}
          subtext="0.1°C BMS sensor"
          sensor={s('battery.bat0.temperature')}
          onInspect={onInspect}
        />
        <MetricCard
          label="BMS Cycle Count"
          valueDisplay={b0.cycle_count_verified ? String(b0.raw_cycle_count) : 'N/A'}
          unavailableReason={`Raw BMS value=0 unverified on ${b0.manufacture_date} battery`}
          sensor={s('battery.bat0.cycle_count')}
          onInspect={onInspect}
        />
      </div>

      {/* Battery Capacity Health Derivation & Power Domains */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2.5 text-xs">
          <div className="flex items-center justify-between">
            <h2 className="font-semibold uppercase tracking-wider text-slate-200">
              Derived Battery Capacity Health Analysis
            </h2>
            <KindBadge kind="derived" />
          </div>
          <div className="bg-slate-900/80 border border-slate-800 rounded p-3 font-mono space-y-1">
            <div className="text-slate-400">Formula: (Full Charge Capacity / Design Capacity) × 100</div>
            <div className="text-cyan-300">{b0.derived_health_formula} = {b0.derived_health_pct}%</div>
          </div>
          <p className="text-slate-400 leading-relaxed">
            This is a <strong className="text-slate-200">derived estimate</strong> from BMS Coulomb-counter registers (
            <code>charge_full</code> vs <code>charge_full_design</code>). Notice the Dell/BYD BMS reports{' '}
            <code>POWER_SUPPLY_CYCLE_COUNT=0</code> despite a {b0.manufacture_date} manufacture date; the dashboard flags
            cycle count as unverified rather than falsely claiming 0 cycles.
          </p>
          {b0.time_remaining_hours != null && (
            <div className="font-mono text-emerald-300">
              Estimated Time Remaining ({b0.status}): {b0.time_remaining_hours} hours
            </div>
          )}
        </div>

        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2.5 text-xs">
          <h2 className="font-semibold uppercase tracking-wider text-slate-200 flex items-center gap-1.5">
            <PlugZap className="w-4 h-4 text-amber-400" />
            Subsystem Power Domains & Whole-System Power Policy
          </h2>
          <div className="grid grid-cols-2 gap-2 font-mono">
            <div className="bg-slate-900/70 border border-slate-800 rounded p-2.5">
              <div className="text-slate-500 text-[10px]">NVIDIA RTX 3060 Board Power</div>
              <div className="text-base text-slate-100 font-semibold">
                {formatNum(pdom.nvidia_gpu_board_w, 'W', 2)}
              </div>
            </div>
            <div className="bg-slate-900/70 border border-slate-800 rounded p-2.5">
              <div className="text-slate-500 text-[10px]">Intel CPU RAPL Package Power</div>
              <div className="text-base text-slate-100 font-semibold">
                {pdom.cpu_package_rapl_w != null
                  ? formatNum(pdom.cpu_package_rapl_w, 'W', 2)
                  : `N/A (${pdom.cpu_package_status})`}
              </div>
            </div>
            <div className="bg-slate-900/70 border border-slate-800 rounded p-2.5">
              <div className="text-slate-500 text-[10px]">Battery Terminal Power Rate</div>
              <div className="text-base text-slate-100 font-semibold">
                {formatNum(pdom.battery_rate_w, 'W', 3)}
              </div>
            </div>
            <div className="bg-slate-900/70 border border-slate-800 rounded p-2.5">
              <div className="text-slate-500 text-[10px]">Authoritative Whole-System Power</div>
              <div className="text-base text-amber-300 font-semibold">
                {pdom.authoritative_whole_system_w != null
                  ? formatNum(pdom.authoritative_whole_system_w, 'W', 2)
                  : 'N/A (On AC Mains)'}
              </div>
            </div>
          </div>
          <p className="text-[11px] text-slate-400 leading-relaxed">{pdom.whole_system_note}</p>
        </div>
      </div>

      {/* USB-C PD Source */}
      {usbPd.length > 0 && (
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2 text-xs font-mono">
          <h2 className="font-sans font-semibold uppercase tracking-wider text-slate-200">
            USB Type-C Power Delivery Controller (UCSI)
          </h2>
          {usbPd.map((u) => (
            <div key={u.name} className="flex flex-wrap gap-4 text-slate-300">
              <span className="text-cyan-300">{u.name}</span>
              <span>Online: {u.online ? 'Yes' : 'No'}</span>
              <span>Status: {u.status}</span>
              <span>Voltage: {u.voltage_v} V</span>
              <span>Current Limit/Now: {u.current_a} A</span>
              <span>Capabilities: {u.usb_type}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

interface MotherboardPageProps {
  mbData: Record<string, any>;
}

export const MotherboardPage: React.FC<MotherboardPageProps> = ({ mbData }) => {
  const chips: any[] = mbData?.hwmon_chips || [];
  const [selectedChip, setSelectedChip] = useState<string>('ALL');
  const [selectedType, setSelectedType] = useState<string>('ALL');

  const visibleChips = chips.filter((c) => selectedChip === 'ALL' || c.chip_name === selectedChip);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-base font-semibold text-slate-100 flex items-center gap-2">
            <Cpu className="w-4 h-4 text-cyan-400" />
            Motherboard Voltage, Current & Raw Linux Hwmon Channel Inspector
          </h1>
          <p className="text-xs text-slate-400">{mbData?.provenance_policy}</p>
        </div>

        <div className="flex gap-2 text-xs font-mono">
          <select
            value={selectedChip}
            onChange={(e) => setSelectedChip(e.target.value)}
            className="bg-slate-900 border border-slate-700 rounded px-2.5 py-1 text-slate-200"
          >
            <option value="ALL">All Hwmon Chips ({chips.length})</option>
            {chips.map((c) => (
              <option key={c.volatile_hwmon_id} value={c.chip_name}>
                {c.chip_name} ({c.volatile_hwmon_id})
              </option>
            ))}
          </select>
          <select
            value={selectedType}
            onChange={(e) => setSelectedType(e.target.value)}
            className="bg-slate-900 border border-slate-700 rounded px-2.5 py-1 text-slate-200"
          >
            <option value="ALL">All Channel Types</option>
            <option value="in">Voltage (in*)</option>
            <option value="curr">Current (curr*)</option>
            <option value="temp">Temperature (temp*)</option>
            <option value="fan">Fan (fan*)</option>
            <option value="pwm">PWM (pwm*)</option>
          </select>
        </div>
      </div>

      {visibleChips.map((chip) => {
        const chans = (chip.channels || []).filter(
          (ch: any) => selectedType === 'ALL' || ch.type === selectedType
        );
        return (
          <div
            key={chip.volatile_hwmon_id}
            className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2"
          >
            <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-slate-800 pb-2">
              <div className="font-mono text-xs">
                <span className="text-cyan-300 font-semibold text-sm">{chip.chip_name}</span>
                <span className="text-slate-500 ml-2">
                  (boot index: {chip.volatile_hwmon_id} · driver: {chip.driver})
                </span>
              </div>
              <span className="text-[11px] font-mono text-slate-500 break-all">
                {chip.resolved_device_path}
              </span>
            </div>

            {chans.length === 0 ? (
              <div className="text-xs font-mono text-slate-500 py-1">
                No exposed measurement channels matching filter on this hwmon node.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs font-mono text-left">
                  <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
                    <tr>
                      <th className="py-1.5 pr-3">Raw Channel</th>
                      <th className="py-1.5 pr-3">Type</th>
                      <th className="py-1.5 pr-3">Hardware Label</th>
                      <th className="py-1.5 pr-3">Raw Sysfs Int</th>
                      <th className="py-1.5 pr-3">Normalized</th>
                      <th className="py-1.5 pr-3">Validated Limits</th>
                      <th className="py-1.5">Sysfs Source Path</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60">
                    {chans.map((ch: any) => (
                      <tr key={ch.raw_channel}>
                        <td className="py-1.5 pr-3 text-slate-100 font-semibold">{ch.raw_channel}</td>
                        <td className="py-1.5 pr-3 uppercase text-slate-400">{ch.type}</td>
                        <td className="py-1.5 pr-3">
                          {ch.label ? (
                            <span className="text-emerald-300">{ch.label}</span>
                          ) : (
                            <span className="text-slate-500">&lt;{ch.label_status}&gt;</span>
                          )}
                        </td>
                        <td className="py-1.5 pr-3 tabular-nums text-slate-300">
                          {ch.raw_value ?? 'ERR'}
                        </td>
                        <td className="py-1.5 pr-3 tabular-nums text-cyan-300 font-semibold">
                          {ch.normalized_value != null ? `${ch.normalized_value} ${ch.unit}` : 'N/A'}
                        </td>
                        <td className="py-1.5 pr-3 text-slate-400">
                          {[
                            ch.min != null ? `min:${ch.min}` : null,
                            ch.max != null ? `max:${ch.max}` : null,
                            ch.crit != null ? `crit:${ch.crit}` : null,
                          ]
                            .filter(Boolean)
                            .join(' ') || '—'}
                        </td>
                        <td className="py-1.5 text-slate-500 truncate max-w-xs" title={ch.source_path}>
                          {ch.source_path}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
};
