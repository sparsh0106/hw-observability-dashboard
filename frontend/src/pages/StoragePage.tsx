import React from 'react';
import { HardDrive, ShieldCheck } from 'lucide-react';
import { LiveSeriesPoint } from '../hooks/useTelemetry';
import { SensorDescriptor, UnitPreferences } from '../types';
import {
  convertTemp,
  formatBytes,
  formatNum,
  formatPct,
  formatTemp,
  formatThroughputBps,
} from '../utils/format';
import { EChartBox } from '../components/EChartBox';
import { MetricCard } from '../components/MetricCard';

interface StoragePageProps {
  storageData: Record<string, any>;
  sensorsByMetric: Record<string, SensorDescriptor>;
  units: UnitPreferences;
  onInspect: (id: string) => void;
  getSeries: (key: string) => LiveSeriesPoint[];
}

export const StoragePage: React.FC<StoragePageProps> = ({
  storageData,
  sensorsByMetric,
  units,
  onInspect,
  getSeries,
}) => {
  const nvmes: any[] = storageData?.nvme_devices || [];
  if (nvmes.length === 0) {
    return <div className="text-xs font-mono text-slate-400">Discovering NVMe controllers & SMART telemetry...</div>;
  }

  const dev = nvmes[0];
  const ctrl = dev.controller || {};
  const sm = dev.smart || {};
  const bcomp = dev.baseline_comparison || {};
  const endSep = bcomp.endurance_separation || {};
  const deltas = bcomp.deltas_since_historical_baseline || {};
  const io = dev.io_performance?.nvme0n1 || {};
  const temps: any[] = dev.temperatures || [];
  const partitions: any[] = dev.block_tree?.[0]?.children || [];
  const s = (m: string) => sensorsByMetric[m];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h1 className="text-base font-semibold text-slate-100 flex items-center gap-2">
            <HardDrive className="w-4 h-4 text-cyan-400" />
            {ctrl.model} ({ctrl.namespaces?.[0]?.dev_path || '/dev/nvme0n1'})
          </h1>
          <p className="text-xs font-mono text-slate-400">
            PCI {ctrl.pci_bdf} ({ctrl.pci_id}, Subsys {ctrl.subsystem_id}) · Firmware {ctrl.firmware} · Link{' '}
            {ctrl.pcie_link_speed} x{ctrl.pcie_link_width} · SMART Source: {sm.source || 'udisks2'}
          </p>
        </div>
        <span className="px-2.5 py-1 rounded bg-emerald-500/15 border border-emerald-500/30 text-xs font-mono text-emerald-300 flex items-center gap-1.5">
          <ShieldCheck className="w-3.5 h-3.5" /> Read-Only Diagnostics (SMART {sm.smart_passed ? 'PASSED' : 'CHECK'})
        </span>
      </div>

      {/* Live Thermal & I/O Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2.5">
        {temps.map((t) => {
          const slug = t.label.toLowerCase().replace(/\s+/g, '_');
          return (
            <MetricCard
              key={t.channel}
              label={`Temp: ${t.label}`}
              valueDisplay={formatTemp(t.temperature_c, units.temperature)}
              subtext={
                t.warning_threshold_c
                  ? `Warn ${t.warning_threshold_c}°C · Crit ${t.critical_threshold_c}°C`
                  : 'NVMe hwmon live'
              }
              sensor={s(`storage.nvme.temperature.${slug}`)}
              onInspect={onInspect}
            />
          );
        })}
        <MetricCard
          label="Read Throughput"
          valueDisplay={formatThroughputBps(io.read_bytes_per_sec)}
          subtext={`${formatNum(io.read_iops, 'IOPS', 1)}`}
          sensor={s('storage.nvme0n1.read_bps')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Write Throughput"
          valueDisplay={formatThroughputBps(io.write_bytes_per_sec)}
          subtext={`${formatNum(io.write_iops, 'IOPS', 1)}`}
          sensor={s('storage.nvme0n1.write_bps')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Disk Busy %"
          valueDisplay={formatPct(io.utilization_pct)}
          subtext={`In-Flight Queue: ${io.queue_in_flight ?? 0}`}
          sensor={s('storage.nvme0n1.utilization_pct')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Mean Read Wait"
          valueDisplay={formatNum(io.derived_avg_read_wait_ms, 'ms', 2)}
          subtext="Aggregate interval avg"
          sensor={s('storage.nvme0n1.avg_read_wait_ms')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Available Spare"
          valueDisplay={formatPct(sm.available_spare_pct, 0)}
          subtext={`Threshold ${sm.spare_thresh_pct ?? 10}%`}
          sensor={s('storage.nvme.smart.available_spare_pct')}
          onInspect={onInspect}
        />
      </div>

      {/* Live Charts: Separate Live Temperatures from Lifetime Thermal Counters! */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <EChartBox
          title="Live NVMe Die Temperatures (Composite vs Sensor 1 vs Controller Sensor 2)"
          subtitle="Hardware Warn 81.85°C · Crit 84.85°C (Sentinels 65261.85°C Filtered)"
          unit={units.temperature === 'K' ? 'K' : `°${units.temperature}`}
          warningLine={convertTemp(81.85, units.temperature)}
          criticalLine={convertTemp(84.85, units.temperature)}
          series={temps.map((t) => ({
            name: t.label,
            data: getSeries(`nvme.temp.${t.label}`).map((p) => ({
              ts: p.ts,
              val: convertTemp(p.val, units.temperature) ?? p.val,
            })),
          }))}
        />
        <EChartBox
          title="Block I/O Operations Per Second (Read / Write IOPS)"
          subtitle="/proc/diskstats 1s Counter Deltas"
          unit="IOPS"
          minY={0}
          series={[
            { name: 'Read IOPS', color: '#34d399', data: getSeries('nvme.r_iops') },
            { name: 'Write IOPS', color: '#f59e0b', data: getSeries('nvme.w_iops') },
          ]}
        />
      </div>

      {/* Endurance Separation & Lifetime Thermal Counters */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2 text-xs">
          <h2 className="font-semibold uppercase tracking-wider text-slate-200">
            Endurance Metrics Separation (NVMe Percentage Used vs Rated TBW)
          </h2>
          <p className="text-slate-400">{endSep.note}</p>
          <div className="grid grid-cols-2 gap-2.5 font-mono pt-1">
            <div className="bg-slate-900/70 border border-slate-800 rounded p-2.5">
              <div className="text-slate-500 text-[10px]">NVMe SMART Percentage Used</div>
              <div className="text-lg text-cyan-300 font-semibold">{sm.percentage_used ?? 'N/A'}%</div>
              <div className="text-[10px] text-slate-400">Controller wear indicator (Direct)</div>
            </div>
            <div className="bg-slate-900/70 border border-slate-800 rounded p-2.5">
              <div className="text-slate-500 text-[10px]">Samsung 1,200 TBW Warranty Ratio</div>
              <div className="text-lg text-violet-300 font-semibold">
                {endSep.derived_manufacturer_tbw_consumed_pct ?? 'N/A'}%
              </div>
              <div className="text-[10px] text-slate-400">
                {endSep.current_written_tb_decimal} TB / 1,200 TBW (Derived)
              </div>
            </div>
          </div>
        </div>

        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2 text-xs">
          <h2 className="font-semibold uppercase tracking-wider text-slate-200">
            Cumulative Lifetime Thermal Threshold Counters (Distinct from Live Temp)
          </h2>
          <div className="grid grid-cols-2 gap-2.5 font-mono pt-1">
            <div className="bg-slate-900/70 border border-slate-800 rounded p-2.5">
              <div className="text-slate-500 text-[10px]">Warning Temp Time (≥ 82°C)</div>
              <div className="text-lg text-amber-300 font-semibold">
                {sm.warning_temp_time_min ?? 'N/A'} min
              </div>
              <div className="text-[10px] text-slate-400">
                Baseline: 41 min (Δ {deltas.warning_temp_time_min_delta ?? 0} min)
              </div>
            </div>
            <div className="bg-slate-900/70 border border-slate-800 rounded p-2.5">
              <div className="text-slate-500 text-[10px]">Critical Temp Time (≥ 85°C)</div>
              <div className="text-lg text-rose-300 font-semibold">
                {sm.critical_temp_time_min ?? 'N/A'} min
              </div>
              <div className="text-[10px] text-slate-400">
                Baseline: 1 min (Δ {deltas.critical_temp_time_min_delta ?? 0} min)
              </div>
            </div>
          </div>
          <p className="text-[11px] text-slate-400">{dev.ebpf_latency_histogram?.note}</p>
        </div>
      </div>

      {/* SMART Lifetime Counters vs Historical Baseline Comparison Table */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Live NVMe SMART Lifetime Counters vs. Historical Reference Baseline
          </h2>
          <span className="text-[11px] font-mono text-slate-400">{bcomp.unsafe_shutdown_note}</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
              <tr>
                <th className="py-1.5 pr-3">SMART Attribute</th>
                <th className="py-1.5 pr-3">Historical Baseline</th>
                <th className="py-1.5 pr-3">Current Live Reading</th>
                <th className="py-1.5 pr-3">Increment Since Baseline</th>
                <th className="py-1.5">Session Increment</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              <tr>
                <td className="py-1.5 pr-3 text-slate-200">Total Data Read</td>
                <td className="py-1.5 pr-3 text-slate-400">~121.00 TB</td>
                <td className="py-1.5 pr-3 text-cyan-300 tabular-nums">
                  {formatBytes(sm.total_read_bytes, 'dual')}
                </td>
                <td className="py-1.5 pr-3 text-emerald-300 tabular-nums">
                  +{formatBytes(deltas.total_read_bytes_delta, 'decimal')}
                </td>
                <td className="py-1.5 text-slate-300 tabular-nums">
                  +{formatBytes(dev.session_increments?.session_read_bytes_increment, units.capacity)}
                </td>
              </tr>
              <tr>
                <td className="py-1.5 pr-3 text-slate-200">Total Data Written</td>
                <td className="py-1.5 pr-3 text-slate-400">~87.40 TB</td>
                <td className="py-1.5 pr-3 text-cyan-300 tabular-nums">
                  {formatBytes(sm.total_written_bytes, 'dual')}
                </td>
                <td className="py-1.5 pr-3 text-emerald-300 tabular-nums">
                  +{formatBytes(deltas.total_written_bytes_delta, 'decimal')}
                </td>
                <td className="py-1.5 text-slate-300 tabular-nums">
                  +{formatBytes(dev.session_increments?.session_written_bytes_increment, units.capacity)}
                </td>
              </tr>
              {[
                ['Power Cycles', '792', sm.power_cycles, deltas.power_cycles_delta],
                ['Power-On Hours', '11,516 h', `${sm.power_on_hours ?? 'N/A'} h`, deltas.power_on_hours_delta],
                ['Controller Busy Time', '—', `${sm.controller_busy_time_min ?? 'N/A'} min`, null],
                ['Unsafe Shutdowns (Informational)', '125', sm.unsafe_shutdowns, deltas.unsafe_shutdowns_delta],
                ['Percentage Used', '6%', `${sm.percentage_used ?? 'N/A'}%`, deltas.percentage_used_delta],
                ['Media / Data Integrity Errors', '0', sm.media_errors, deltas.media_errors_delta],
                ['Error Log Entries', '0', sm.num_err_log_entries, 0],
                ['Last Self-Test Status', 'aborted (2 short passed)', sm.last_selftest_status || '—', null],
              ].map(([lbl, base, cur, d]) => (
                <tr key={String(lbl)}>
                  <td className="py-1.5 pr-3 text-slate-200">{lbl}</td>
                  <td className="py-1.5 pr-3 text-slate-400">{base}</td>
                  <td className="py-1.5 pr-3 text-slate-100 tabular-nums">{String(cur ?? 'N/A')}</td>
                  <td className="py-1.5 pr-3 text-slate-300 tabular-nums">
                    {typeof d === 'number' ? (d >= 0 ? `+${d}` : String(d)) : '—'}
                  </td>
                  <td className="py-1.5 text-slate-500">—</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Discovered Partitions & Filesystems */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          Dynamically Discovered Partitions & Filesystems ({partitions.length})
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
              <tr>
                <th className="py-1.5 pr-3">Partition</th>
                <th className="py-1.5 pr-3">Exact Size</th>
                <th className="py-1.5 pr-3">Filesystem</th>
                <th className="py-1.5 pr-3">Label / PartLabel</th>
                <th className="py-1.5 pr-3">Mountpoint</th>
                <th className="py-1.5 pr-3">Used</th>
                <th className="py-1.5 pr-3">Available</th>
                <th className="py-1.5">Occupancy</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {partitions.map((p) => (
                <tr key={p.name}>
                  <td className="py-1.5 pr-3 text-cyan-300 font-semibold">{p.path}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{formatBytes(p.size, units.capacity)}</td>
                  <td className="py-1.5 pr-3 text-slate-300">{p.fstype || 'unformatted/raw'}</td>
                  <td className="py-1.5 pr-3 text-slate-400">{p.label || p.partlabel || '—'}</td>
                  <td className="py-1.5 pr-3 text-emerald-300">{p.mountpoint || 'Not mounted'}</td>
                  <td className="py-1.5 pr-3 tabular-nums">
                    {p.fsused != null ? formatBytes(p.fsused, units.capacity) : '—'}
                  </td>
                  <td className="py-1.5 pr-3 tabular-nums">
                    {p.fsavail != null ? formatBytes(p.fsavail, units.capacity) : '—'}
                  </td>
                  <td className="py-1.5 tabular-nums">{p['fsuse%'] || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
