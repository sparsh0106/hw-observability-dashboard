import React from 'react';
import { ShieldAlert } from 'lucide-react';
import { LiveSeriesPoint } from '../hooks/useTelemetry';
import { SensorDescriptor, UnitPreferences } from '../types';
import { convertTemp, formatNum, formatPct, formatTemp } from '../utils/format';
import { KindBadge } from '../components/Badges';
import { EChartBox } from '../components/EChartBox';
import { MetricCard } from '../components/MetricCard';

interface CpuPageProps {
  cpuData: Record<string, any>;
  sensorsByMetric: Record<string, SensorDescriptor>;
  units: UnitPreferences;
  onInspect: (id: string) => void;
  getSeries: (key: string) => LiveSeriesPoint[];
}

export const CpuPage: React.FC<CpuPageProps> = ({
  cpuData,
  sensorsByMetric,
  units,
  onInspect,
  getSeries,
}) => {
  if (!cpuData || !cpuData.static) {
    return <div className="text-xs font-mono text-slate-400">Loading CPU topology & telemetry...</div>;
  }

  const st = cpuData.static;
  const util = cpuData.utilization || {};
  const physCores: any[] = cpuData.physical_cores || [];
  const logCpus: any[] = cpuData.logical_cpus || [];
  const rapl: any[] = cpuData.rapl_domains || [];
  const throt = cpuData.throttling || {};
  const s = (m: string) => sensorsByMetric[m];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h1 className="text-base font-semibold text-slate-100">{st.model_name}</h1>
          <p className="text-xs font-mono text-slate-400">
            {st.microarchitecture} · {st.p_cores_count} P-Cores + {st.e_cores_count} E-Cores ({st.physical_cores_count}{' '}
            Physical / {st.logical_cpus_count} Logical) · Microcode {st.microcode || 'N/A'}
          </p>
        </div>
      </div>

      {/* Top KPI Row */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2.5">
        <MetricCard
          label="Total Busy"
          valueDisplay={formatPct(util.total)}
          subtext={`Idle ${formatPct(util.idle)}`}
          sensor={s('cpu.utilization.total')}
          onInspect={onInspect}
        />
        <MetricCard
          label="User / System"
          valueDisplay={`${formatPct(util.user)} / ${formatPct(util.system)}`}
          subtext={`IOWait ${formatPct(util.iowait)}`}
          sensor={s('cpu.utilization.user')}
          onInspect={onInspect}
        />
        <MetricCard
          label="IRQ / SoftIRQ"
          valueDisplay={`${formatPct(util.irq, 2)} / ${formatPct(util.softirq, 2)}`}
          subtext={`Steal ${formatPct(util.steal, 2)}`}
          sensor={s('cpu.utilization.softirq')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Package Temp"
          valueDisplay={formatTemp(cpuData.package_temperature_c, units.temperature)}
          subtext="coretemp DTS (Crit 100°C)"
          sensor={s('cpu.package.temperature')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Peak Core Clock"
          valueDisplay={formatNum(cpuData.peak_freq_mhz, 'MHz', 0)}
          subtext={`Avg ${formatNum(cpuData.avg_freq_mhz, 'MHz', 0)}`}
          sensor={s('cpu.frequency.peak_mhz')}
          onInspect={onInspect}
        />
        <MetricCard
          label="P / E Avg Clock"
          valueDisplay={`${formatNum(cpuData.avg_p_core_freq_mhz, '', 0)} / ${formatNum(cpuData.avg_e_core_freq_mhz, 'MHz', 0)}`}
          subtext={`Turbo ${cpuData.pstate?.turbo_enabled ? 'Enabled' : 'Disabled'}`}
          kind="derived"
        />
        <MetricCard
          label="Context Switches"
          valueDisplay={formatNum(s('cpu.context_switches.per_sec')?.value as number, '/s', 0)}
          subtext={`IRQs ${formatNum(s('cpu.interrupts.per_sec')?.value as number, '/s', 0)}`}
          sensor={s('cpu.context_switches.per_sec')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Thermal Throttles"
          valueDisplay={
            throt.package_throttle_count != null ? String(throt.package_throttle_count) : 'N/A'
          }
          subtext={`Boot Time: ${formatNum(throt.package_throttle_total_time_ms, 'ms', 0)}`}
          sensor={s('cpu.thermal_throttle.package_count')}
          onInspect={onInspect}
        />
      </div>

      {/* Live CPU Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <EChartBox
          title="CPU Utilization & Frequency"
          subtitle="Live 1s Sampling"
          unit="%"
          minY={0}
          maxY={100}
          series={[{ name: 'Total Utilization %', color: '#38bdf8', data: getSeries('ov.cpu_util_pct'), area: true }]}
        />
        <EChartBox
          title="Per-Core DTS Temperatures (P-Cores vs E-Cores)"
          subtitle={`Hardware TjMax = 100°C`}
          unit={units.temperature === 'K' ? 'K' : `°${units.temperature}`}
          criticalLine={convertTemp(100, units.temperature)}
          series={[
            {
              name: 'Package 0',
              color: '#fb7185',
              data: getSeries('ov.cpu_temp_c').map((p) => ({
                ts: p.ts,
                val: convertTemp(p.val, units.temperature) ?? p.val,
              })),
            },
            ...physCores.slice(0, 4).map((pc) => ({
              name: `Core ${pc.physical_core_id} (${pc.core_type[0]})`,
              data: getSeries(`cpu.core.${pc.physical_core_id}.temp`).map((p) => ({
                ts: p.ts,
                val: convertTemp(p.val, units.temperature) ?? p.val,
              })),
            })),
          ]}
        />
      </div>

      {/* Hybrid Physical Core & SMT Thread Topology Grid */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              Verified Alder Lake Hybrid Core Topology (6 Golden Cove P-Cores + 4 Gracemont E-Cores)
            </h2>
            <p className="text-[11px] text-slate-400">
              Classified dynamically from <code className="text-cyan-300">/sys/devices/cpu_core/cpus</code> (0–11) &{' '}
              <code className="text-cyan-300">/sys/devices/cpu_atom/cpus</code> (12–15). Physical-core utilization is{' '}
              <KindBadge kind="derived" /> from verified SMT thread siblings.
            </p>
          </div>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-2.5">
          {physCores.map((pc) => {
            const isP = pc.core_type === 'P-core';
            const threads = logCpus.filter((l) => pc.logical_cpus.includes(l.logical_id));
            return (
              <div
                key={pc.physical_core_id}
                onClick={() => onInspect(`cpu.core.${pc.physical_core_id}.temperature`)}
                className={`rounded-lg border p-2.5 cursor-pointer transition-colors ${
                  isP
                    ? 'border-cyan-500/30 bg-cyan-950/10 hover:border-cyan-500/60'
                    : 'border-violet-500/30 bg-violet-950/10 hover:border-violet-500/60'
                }`}
              >
                <div className="flex items-center justify-between text-xs font-mono">
                  <span className={isP ? 'text-cyan-300 font-semibold' : 'text-violet-300 font-semibold'}>
                    Core {pc.physical_core_id} ({pc.core_type})
                  </span>
                  <span className="text-rose-300 font-semibold tabular-nums">
                    {formatTemp(pc.temperature_c, units.temperature)}
                  </span>
                </div>
                <div className="mt-1.5 flex items-baseline justify-between text-[11px] font-mono">
                  <span className="text-slate-400">Derived Core Load:</span>
                  <span className="text-slate-100 font-semibold tabular-nums">
                    {formatPct(pc.derived_utilization_pct)}
                  </span>
                </div>
                <div className="w-full h-1.5 bg-slate-800 rounded overflow-hidden mt-1">
                  <div
                    className={isP ? 'h-full bg-cyan-400' : 'h-full bg-violet-400'}
                    style={{ width: `${Math.min(100, pc.derived_utilization_pct || 0)}%` }}
                  />
                </div>
                <div className="mt-2 space-y-1 border-t border-slate-800/80 pt-1.5">
                  {threads.map((th) => (
                    <div
                      key={th.logical_id}
                      onClick={(e) => {
                        e.stopPropagation();
                        onInspect(`cpu.logical.${th.logical_id}.frequency_mhz`);
                      }}
                      className="flex items-center justify-between text-[10px] font-mono text-slate-300 hover:text-cyan-300"
                    >
                      <span>cpu{th.logical_id}</span>
                      <span className="tabular-nums">{formatPct(th.utilization_pct)}</span>
                      <span className="tabular-nums text-slate-400">
                        {formatNum(th.scaling_cur_mhz, 'MHz', 0)}
                      </span>
                    </div>
                  ))}
                  <div className="text-[10px] font-mono text-slate-500 flex justify-between">
                    <span>Max Turbo: {formatNum(pc.max_turbo_mhz, 'MHz', 0)}</span>
                    <span>{threads[0]?.epp || ''}</span>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Intel RAPL Powercap Domains */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2.5">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          Intel RAPL Powercap Domains (/sys/class/powercap)
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
              <tr>
                <th className="py-1.5 pr-3">Domain</th>
                <th className="py-1.5 pr-3">Name</th>
                <th className="py-1.5 pr-3">Interface</th>
                <th className="py-1.5 pr-3">Power Limits (World-Readable)</th>
                <th className="py-1.5 pr-3">Cumulative Energy</th>
                <th className="py-1.5 pr-3">Derived Avg Power</th>
                <th className="py-1.5">Access Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {rapl.map((d) => (
                <tr key={d.domain_key}>
                  <td className="py-1.5 pr-3 text-cyan-300">{d.domain_key}</td>
                  <td className="py-1.5 pr-3 text-slate-200">{d.name}</td>
                  <td className="py-1.5 pr-3 text-slate-400">{d.interface}</td>
                  <td className="py-1.5 pr-3 text-slate-300">
                    {Object.entries(d.power_limits_w || {})
                      .map(([k, v]) => `${k}: ${v}W`)
                      .join(' · ') || '—'}
                  </td>
                  <td className="py-1.5 pr-3 tabular-nums">
                    {d.energy_j != null ? `${d.energy_j} J` : 'N/A'}
                  </td>
                  <td className="py-1.5 pr-3 tabular-nums">
                    {d.derived_power_w != null ? `${d.derived_power_w} W` : 'N/A'}
                  </td>
                  <td className="py-1.5">
                    {d.accessible ? (
                      <span className="text-emerald-400">Readable</span>
                    ) : (
                      <span className="text-amber-300 flex items-center gap-1">
                        <ShieldAlert className="w-3.5 h-3.5" /> {d.error} (PLATYPUS mitigation)
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Static CPU Specifications, Cache Hierarchy & ISA */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2 text-xs">
          <h3 className="font-semibold uppercase tracking-wider text-slate-300">
            Cache Hierarchy & Instruction Set Capabilities ({st.all_flags_count} CPUID Flags)
          </h3>
          <div className="grid grid-cols-2 gap-2 font-mono text-[11px]">
            {Object.entries(st.cache_summary || {}).map(([k, v]: [string, any]) => (
              <div key={k} className="bg-slate-900/70 border border-slate-800 rounded p-2">
                <div className="text-slate-400">{k.replace('_', ' ')}</div>
                <div className="text-slate-100 font-semibold">
                  {v.instances}× ({(v.sizes || []).join(' / ')})
                </div>
              </div>
            ))}
          </div>
          <div className="pt-1">
            <div className="text-[11px] text-slate-400 mb-1">Verified Notable Instruction Sets:</div>
            <div className="flex flex-wrap gap-1.5">
              {(st.notable_instruction_sets || []).map((isa: string) => (
                <span
                  key={isa}
                  className="px-2 py-0.5 rounded bg-cyan-500/10 border border-cyan-500/30 text-[11px] font-mono text-cyan-300 uppercase"
                >
                  {isa}
                </span>
              ))}
            </div>
          </div>
        </div>

        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2 text-xs">
          <h3 className="font-semibold uppercase tracking-wider text-slate-300">
            Hardware Security & Microarchitectural Mitigations
          </h3>
          <div className="max-h-48 overflow-y-auto divide-y divide-slate-800/70 font-mono text-[11px]">
            {Object.entries(st.vulnerabilities || {}).map(([k, v]) => (
              <div key={k} className="py-1 flex justify-between gap-3">
                <span className="text-slate-400 shrink-0">{k}</span>
                <span className="text-slate-200 text-right truncate" title={String(v)}>
                  {String(v)}
                </span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};
