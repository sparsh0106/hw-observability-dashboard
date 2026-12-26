import React from 'react';
import { AlertTriangle, CheckCircle2 } from 'lucide-react';
import { LiveSeriesPoint } from '../hooks/useTelemetry';
import { SensorDescriptor, UnitPreferences } from '../types';
import { formatBytes, formatNum, formatPct } from '../utils/format';
import { EChartBox } from '../components/EChartBox';
import { MetricCard } from '../components/MetricCard';

interface RamPageProps {
  memData: Record<string, any>;
  sensorsByMetric: Record<string, SensorDescriptor>;
  units: UnitPreferences;
  onInspect: (id: string) => void;
  getSeries: (key: string) => LiveSeriesPoint[];
}

export const RamPage: React.FC<RamPageProps> = ({
  memData,
  sensorsByMetric,
  units,
  onInspect,
  getSeries,
}) => {
  if (!memData || !memData.live_bytes) {
    return <div className="text-xs font-mono text-slate-400">Loading RAM & SMBIOS reconciliation...</div>;
  }

  const lb = memData.live_bytes;
  const pct = memData.percentages || {};
  const rec = memData.reconciliation || {};
  const act = memData.activity || {};
  const psi = memData.psi || {};
  const dimms: any[] = memData.dimms || [];
  const s = (m: string) => sensorsByMetric[m];

  const fmtGiB = (b?: number | null) => (typeof b === 'number' ? `${(b / 1024 ** 3).toFixed(3)} GiB` : 'N/A');
  const fmtGB = (b?: number | null) => (typeof b === 'number' ? `${(b / 1e9).toFixed(3)} GB` : 'N/A');

  const compositionSegments = [
    { label: 'Anonymous Process', bytes: lb.anon_pages, color: 'bg-cyan-400' },
    { label: 'Page Cache', bytes: lb.cached, color: 'bg-emerald-400' },
    { label: 'Kernel Slab', bytes: lb.slab_total, color: 'bg-violet-400' },
    { label: 'Buffers & PageTables', bytes: (lb.buffers || 0) + (lb.page_tables || 0), color: 'bg-amber-400' },
    { label: 'Free Unallocated', bytes: lb.free, color: 'bg-slate-700' },
  ];

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-base font-semibold text-slate-100">
          System Memory (40 GiB DDR5-4800) & Byte-Exact Reporting Reconciliation
        </h1>
        <p className="text-xs text-slate-400">
          All memory values stored internally in exact bytes; binary GiB (2³⁰) and decimal GB (10⁹) displayed distinctly.
        </p>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2.5">
        <MetricCard
          label="Installed Physical"
          valueDisplay={formatBytes(rec.installed_physical_modules_bytes, units.capacity)}
          subtext="8 GiB + 32 GiB SODIMMs"
          sensor={s('memory.physical_installed_bytes')}
          onInspect={onInspect}
        />
        <MetricCard
          label="OS-Visible Total"
          valueDisplay={formatBytes(lb.total, units.capacity)}
          subtext="/proc/meminfo MemTotal"
          sensor={s('memory.os_total_bytes')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Working-Set Used"
          valueDisplay={formatBytes(lb.used, units.capacity)}
          subtext={formatPct(pct.ram_used_pct)}
          sensor={s('memory.used_bytes')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Available RAM"
          valueDisplay={formatBytes(lb.available, units.capacity)}
          subtext={`Free ${formatBytes(lb.free, units.capacity)}`}
          sensor={s('memory.available_bytes')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Page Cache + Slab"
          valueDisplay={formatBytes((lb.cached || 0) + (lb.slab_total || 0), units.capacity)}
          subtext={`Shared ${formatBytes(lb.shared, units.capacity)}`}
          sensor={s('memory.cached_bytes')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Anon THP"
          valueDisplay={formatBytes(lb.thp_anon, units.capacity)}
          subtext={`PageTables ${formatBytes(lb.page_tables, units.capacity)}`}
          sensor={s('memory.thp_anon_bytes')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Swap Occupancy"
          valueDisplay={formatBytes(lb.swap_used, units.capacity)}
          subtext={`${formatPct(pct.swap_used_pct)} of ${formatBytes(lb.swap_total, units.capacity)}`}
          sensor={s('memory.swap.used_bytes')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Page Faults"
          valueDisplay={formatNum(act.pgfault_per_sec, '/s', 0)}
          subtext={`Major: ${formatNum(act.pgmajfault_per_sec, '/s', 1)} · OOM: ${act.oom_kill_cumulative ?? 0}`}
          sensor={s('memory.vmstat.pgfault_per_sec')}
          onInspect={onInspect}
        />
      </div>

      {/* Memory Composition Bar & Live Chart */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-3 flex flex-col justify-between">
          <div>
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              Live Linux Memory Composition (/proc/meminfo)
            </h2>
            <div className="w-full h-4 bg-slate-900 rounded overflow-hidden flex mt-2.5 border border-slate-800">
              {compositionSegments.map((seg) => {
                const w = lb.total > 0 ? Math.max(0.5, ((seg.bytes || 0) / lb.total) * 100) : 0;
                return (
                  <div
                    key={seg.label}
                    className={seg.color}
                    style={{ width: `${w}%` }}
                    title={`${seg.label}: ${formatBytes(seg.bytes, 'dual')}`}
                  />
                );
              })}
            </div>
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 mt-3 text-[11px] font-mono">
              {compositionSegments.map((seg) => (
                <div key={seg.label} className="flex items-center gap-1.5">
                  <span className={`w-2.5 h-2.5 rounded-xs shrink-0 ${seg.color}`} />
                  <div className="truncate">
                    <div className="text-slate-400 truncate">{seg.label}</div>
                    <div className="text-slate-100 font-semibold tabular-nums">
                      {formatBytes(seg.bytes, units.capacity)}
                    </div>
                  </div>
                </div>
              ))}
              <div>
                <div className="text-slate-400">Active / Inactive</div>
                <div className="text-slate-200 tabular-nums">
                  {formatBytes(lb.active, 'binary', 1)} / {formatBytes(lb.inactive, 'binary', 1)}
                </div>
              </div>
            </div>
          </div>

          {/* PSI Pressure */}
          <div className="border-t border-slate-800 pt-2.5 text-xs font-mono flex flex-wrap justify-between gap-2">
            <span className="text-slate-400">PSI Memory Pressure (/proc/pressure/memory):</span>
            <span className="text-emerald-300">
              some avg10={psi.some?.avg10?.toFixed(2) ?? '0.00'}% · full avg10={psi.full?.avg10?.toFixed(2) ?? '0.00'}%
            </span>
          </div>
        </div>

        <EChartBox
          title="System RAM Occupancy (%)"
          subtitle="Live 1s Working-Set History"
          unit="%"
          minY={0}
          maxY={100}
          warningLine={85}
          criticalLine={95}
          series={[{ name: 'RAM Used %', color: '#f59e0b', data: getSeries('ov.ram_used_pct'), area: true }]}
        />
      </div>

      {/* Byte-Exact Memory Reporting Reconciliation Table (Section 2 & 9!) */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-3">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          Byte-Exact Memory Reporting Reconciliation Matrix
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
              <tr>
                <th className="py-1.5 pr-3">Measurement Layer</th>
                <th className="py-1.5 pr-3">Authoritative Source</th>
                <th className="py-1.5 pr-3">Exact Bytes</th>
                <th className="py-1.5 pr-3">Binary (GiB)</th>
                <th className="py-1.5 pr-3">Decimal (GB)</th>
                <th className="py-1.5">Reconciliation Semantics</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              <tr>
                <td className="py-1.5 pr-3 text-cyan-300 font-semibold">1. Physical Installed Modules</td>
                <td className="py-1.5 pr-3 text-slate-300">SMBIOS Type 17 (DIMM A + B)</td>
                <td className="py-1.5 pr-3 tabular-nums">{rec.installed_physical_modules_bytes?.toLocaleString()} B</td>
                <td className="py-1.5 pr-3 tabular-nums text-emerald-300">{fmtGiB(rec.installed_physical_modules_bytes)}</td>
                <td className="py-1.5 pr-3 tabular-nums">{fmtGB(rec.installed_physical_modules_bytes)}</td>
                <td className="py-1.5 text-slate-400 font-sans">8 GiB + 32 GiB JEDEC binary modules (labeled &quot;8 GB + 32 GB&quot; in SMBIOS)</td>
              </tr>
              <tr>
                <td className="py-1.5 pr-3 text-slate-200">2. Sysfs Physical Memory Blocks</td>
                <td className="py-1.5 pr-3 text-slate-300">/sys/devices/system/memory</td>
                <td className="py-1.5 pr-3 tabular-nums">{rec.sysfs_online_blocks_bytes?.toLocaleString()} B</td>
                <td className="py-1.5 pr-3 tabular-nums">{fmtGiB(rec.sysfs_online_blocks_bytes)}</td>
                <td className="py-1.5 pr-3 tabular-nums">{fmtGB(rec.sysfs_online_blocks_bytes)}</td>
                <td className="py-1.5 text-slate-400 font-sans">{rec.sysfs_block_count} online blocks × 128 MiB</td>
              </tr>
              <tr>
                <td className="py-1.5 pr-3 text-slate-200">3. BIOS-e820 Usable System RAM</td>
                <td className="py-1.5 pr-3 text-slate-300">Kernel e820 Boot Map</td>
                <td className="py-1.5 pr-3 tabular-nums">{rec.bios_e820_usable_ram_bytes?.toLocaleString() ?? 'N/A'} B</td>
                <td className="py-1.5 pr-3 tabular-nums">{fmtGiB(rec.bios_e820_usable_ram_bytes)}</td>
                <td className="py-1.5 pr-3 tabular-nums">{fmtGB(rec.bios_e820_usable_ram_bytes)}</td>
                <td className="py-1.5 text-slate-400 font-sans">Excludes ~315 MiB UEFI / ACPI NVS / iGPU stolen pre-boot regions</td>
              </tr>
              <tr>
                <td className="py-1.5 pr-3 text-emerald-300 font-semibold">4. Linux OS-Visible MemTotal</td>
                <td className="py-1.5 pr-3 text-slate-300">/proc/meminfo & free -b</td>
                <td className="py-1.5 pr-3 tabular-nums">{lb.total?.toLocaleString()} B</td>
                <td className="py-1.5 pr-3 tabular-nums text-emerald-300">{fmtGiB(lb.total)}</td>
                <td className="py-1.5 pr-3 tabular-nums">{fmtGB(lb.total)}</td>
                <td className="py-1.5 text-slate-400 font-sans">Shown as &quot;37Gi&quot; in free -h after kernel mem_map/reserved exclusions</td>
              </tr>
              <tr>
                <td className="py-1.5 pr-3 text-slate-400">5. Earlier hwinfo Snapshot</td>
                <td className="py-1.5 pr-3 text-slate-400">explain.txt (hwinfo --all)</td>
                <td className="py-1.5 pr-3 text-slate-500">Heuristic (~36 GiB)</td>
                <td className="py-1.5 pr-3 text-slate-400">~36 GiB</td>
                <td className="py-1.5 pr-3 text-slate-400">—</td>
                <td className="py-1.5 text-slate-400 font-sans">{rec.earlier_hwinfo_reported_label}</td>
              </tr>
              <tr>
                <td className="py-1.5 pr-3 text-amber-300 font-semibold">6. SMBIOS Array Max Capacity</td>
                <td className="py-1.5 pr-3 text-slate-300">SMBIOS Type 16 Header</td>
                <td className="py-1.5 pr-3 tabular-nums">{rec.smbios_array_max_capacity_bytes?.toLocaleString()} B</td>
                <td className="py-1.5 pr-3 tabular-nums text-amber-300">{fmtGiB(rec.smbios_array_max_capacity_bytes)}</td>
                <td className="py-1.5 pr-3 tabular-nums">{fmtGB(rec.smbios_array_max_capacity_bytes)}</td>
                <td className="py-1.5 text-amber-300 font-sans">Genuine Dell BIOS SMBIOS table inaccuracy (32 GiB max &lt; 40 GiB installed)</td>
              </tr>
            </tbody>
          </table>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 pt-1">
          {(rec.discrepancies || []).map((d: any) => (
            <div
              key={d.id}
              className={`rounded border p-2.5 text-xs space-y-1 ${
                d.genuine_firmware_bug
                  ? 'border-amber-500/40 bg-amber-950/15'
                  : 'border-emerald-500/30 bg-emerald-950/10'
              }`}
            >
              <div className="flex items-center gap-1.5 font-semibold">
                {d.genuine_firmware_bug ? (
                  <AlertTriangle className="w-3.5 h-3.5 text-amber-400" />
                ) : (
                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
                )}
                <span className={d.genuine_firmware_bug ? 'text-amber-200' : 'text-emerald-200'}>
                  {d.title}
                </span>
              </div>
              <p className="text-slate-300 leading-relaxed">{d.explanation}</p>
            </div>
          ))}
        </div>
        <p className="text-[11px] font-mono text-slate-400">{rec.channel_mode_note}</p>
      </div>

      {/* Individual DIMM SMBIOS Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {dimms.map((d) => (
          <div key={d.locator} className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-semibold text-cyan-300 font-mono">
                {d.locator} — {d.capacity_gib} GiB ({d.capacity_gb_decimal} GB) {d.type} {d.form_factor}
              </h3>
              <span className="px-2 py-0.5 rounded bg-slate-800 border border-slate-700 text-[10px] font-mono text-slate-300">
                {d.provenance === 'live_dmidecode' ? 'Live SMBIOS' : 'SMBIOS Reference (Static)'}
              </span>
            </div>
            <div className="grid grid-cols-2 gap-y-1.5 text-xs font-mono text-slate-300">
              <div><span className="text-slate-500">Part Number:</span> {d.part_number}</div>
              <div><span className="text-slate-500">Manufacturer:</span> {d.manufacturer}</div>
              <div><span className="text-slate-500">Rated Speed:</span> {d.rated_speed_mts} MT/s</div>
              <div><span className="text-slate-500">Configured Speed:</span> {d.configured_speed_mts} MT/s</div>
              <div><span className="text-slate-500">Rank:</span> {d.rank}</div>
              <div><span className="text-slate-500">Voltage:</span> {d.configured_voltage_v} V</div>
              <div className="col-span-2"><span className="text-slate-500">Temp Sensor:</span> Not exposed on SMBus</div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
