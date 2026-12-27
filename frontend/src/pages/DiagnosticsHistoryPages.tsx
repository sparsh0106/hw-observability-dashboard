import React, { useEffect, useState } from 'react';
import { Check, Download, History, Terminal, X } from 'lucide-react';
import { DEMO_BASE, DEMO_MODE } from '../hooks/useTelemetry';
import { SensorDescriptor } from '../types';
import { formatUptime } from '../utils/format';
import { SeverityBadge } from '../components/Badges';
import { EChartBox } from '../components/EChartBox';

interface DiagnosticsPageProps {
  diagData: Record<string, any>;
}

const BoolCell: React.FC<{ ok: boolean }> = ({ ok }) =>
  ok ? (
    <span className="inline-flex items-center gap-1 text-emerald-400">
      <Check className="w-3.5 h-3.5" /> Yes
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 text-slate-500">
      <X className="w-3.5 h-3.5" /> No
    </span>
  );

export const DiagnosticsPage: React.FC<DiagnosticsPageProps> = ({ diagData }) => {
  const os = diagData?.os || {};
  const dmi = os.dmi || {};
  const mods: any[] = diagData?.module_matrix || [];
  const events: any[] = diagData?.kernel_hardware_events || [];
  const psi: Record<string, string> = diagData?.psi_pressure || {};

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-base font-semibold text-slate-100 flex items-center gap-2">
          <Terminal className="w-4 h-4 text-cyan-400" />
          System Diagnostics, BIOS/EC Firmware, 5-State Driver Matrix & Kernel Hardware Logs
        </h1>
        <p className="text-xs font-mono text-slate-400">
          {os.distro_pretty} · Kernel {os.kernel_release} ({os.architecture}) · Host {os.hostname} · Uptime{' '}
          {formatUptime(diagData?.uptime_seconds)}
        </p>
      </div>

      {/* Host, BIOS, EC & PSI Cards */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2 text-xs font-mono">
          <h2 className="font-sans font-semibold uppercase tracking-wider text-slate-200">
            DMI SMBIOS Platform & Firmware Identity (/sys/class/dmi/id)
          </h2>
          <div className="grid grid-cols-2 gap-y-1.5 text-slate-300">
            <div><span className="text-slate-500">System:</span> {dmi.sys_vendor} {dmi.product_name}</div>
            <div><span className="text-slate-500">SKU / Family:</span> {dmi.product_sku} ({dmi.product_family})</div>
            <div><span className="text-slate-500">Mainboard:</span> {dmi.board_name} (Rev {dmi.board_version})</div>
            <div><span className="text-slate-500">BIOS Version:</span> {dmi.bios_version} ({dmi.bios_date})</div>
            <div><span className="text-slate-500">EC Firmware:</span> {dmi.ec_firmware_release || '—'}</div>
            <div><span className="text-slate-500">CPU Microcode:</span> {diagData?.cpu_microcode || '—'}</div>
            <div className="col-span-2">
              <span className="text-slate-500">Total Loaded Kernel Modules:</span>{' '}
              <span className="text-cyan-300 font-semibold">{diagData?.total_loaded_kernel_modules ?? '—'}</span>
            </div>
          </div>
        </div>

        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2 text-xs font-mono">
          <h2 className="font-sans font-semibold uppercase tracking-wider text-slate-200">
            Linux Pressure Stall Information (PSI — CPU / Memory / IO)
          </h2>
          {Object.entries(psi).map(([res, txt]) => (
            <div key={res} className="bg-slate-900/70 border border-slate-800 rounded p-2">
              <div className="text-[10px] uppercase text-cyan-400">{res} pressure</div>
              <pre className="text-[11px] text-slate-300 whitespace-pre-wrap mt-0.5">{txt}</pre>
            </div>
          ))}
        </div>
      </div>

      {/* 5-State Kernel Module Matrix (Section 18!) */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          5-State Kernel Module & Driver Binding Verification Matrix
        </h2>
        <p className="text-[11px] text-slate-400">
          Distinguishes module availability on disk, loaded state in <code>/proc/modules</code>, actual sysfs device binding (e.g. <code>xe</code> is loaded in memory yet unbound!), and verified driver telemetry functioning.
        </p>
        <div className="overflow-x-auto">
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
              <tr>
                <th className="py-1.5 pr-3">Kernel Module</th>
                <th className="py-1.5 pr-3">Subsystem</th>
                <th className="py-1.5 pr-3">1. HW Detected</th>
                <th className="py-1.5 pr-3">2. Available</th>
                <th className="py-1.5 pr-3">3. Loaded</th>
                <th className="py-1.5 pr-3">4. Device Bound</th>
                <th className="py-1.5 pr-3">5. Functioning</th>
                <th className="py-1.5">Bound Device Nodes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {mods.map((m) => (
                <tr key={m.module}>
                  <td className="py-1.5 pr-3 text-cyan-300 font-semibold">{m.module}</td>
                  <td className="py-1.5 pr-3 text-slate-300">{m.group}</td>
                  <td className="py-1.5 pr-3"><BoolCell ok={m.hardware_detected} /></td>
                  <td className="py-1.5 pr-3"><BoolCell ok={m.module_available} /></td>
                  <td className="py-1.5 pr-3"><BoolCell ok={m.module_loaded} /></td>
                  <td className="py-1.5 pr-3"><BoolCell ok={m.device_bound} /></td>
                  <td className="py-1.5 pr-3"><BoolCell ok={m.driver_functioning} /></td>
                  <td className="py-1.5 text-slate-400 truncate max-w-xs">
                    {(m.bound_devices || []).join(', ') || (m.module_loaded && !m.device_bound ? 'Loaded but unbound' : '—')}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Kernel Hardware & Thermal Events (journalctl -k via adm group) */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          Kernel Hardware, Thermal, ACPI, PCIe & Driver Events (journalctl -k)
        </h2>
        <div className="max-h-80 overflow-y-auto divide-y divide-slate-800/60 text-xs font-mono">
          {events.map((ev, idx) => (
            <div key={idx} className="py-1.5 flex items-start gap-2.5">
              <SeverityBadge severity={ev.severity} />
              <span className="text-slate-500 shrink-0">{ev.timestamp}</span>
              <span className="text-slate-200 break-words">{ev.message}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};

interface HistoryPageProps {
  sensors: SensorDescriptor[];
}

const TIME_RANGES = [
  { label: '1m', sec: 60 },
  { label: '5m', sec: 300 },
  { label: '15m', sec: 900 },
  { label: '30m', sec: 1800 },
  { label: '1h', sec: 3600 },
  { label: '6h', sec: 21600 },
  { label: '12h', sec: 43200 },
  { label: '24h', sec: 86400 },
  { label: '7d', sec: 86400 * 7 },
];

export const HistoryPage: React.FC<HistoryPageProps> = ({ sensors }) => {
  const [selectedMetrics, setSelectedMetrics] = useState<string[]>([
    'cpu.utilization.total',
    'cpu.package.temperature',
    'nvidia.temperature.gpu',
  ]);
  const [rangeSec, setRangeSec] = useState<number>(300);
  const [customMinutes, setCustomMinutes] = useState<string>('');
  const [seriesMap, setSeriesMap] = useState<Record<string, Array<{ ts: number; val: number }>>>({});
  const [resolution, setResolution] = useState<string>('raw');
  const [storedSpanSec, setStoredSpanSec] = useState<number>(300);

  const numericSensors = sensors.filter(
    (s) => s.availability_status === 'available' && typeof s.value === 'number' && s.is_primary_in_group
  );

  useEffect(() => {
    if (selectedMetrics.length === 0) return;
    let cancelled = false;
    const load = async () => {
      try {
        if (DEMO_MODE) {
          const res = await fetch(DEMO_BASE + 'history.json');
          if (!res.ok || cancelled) return;
          const data = await res.json();
          setResolution(data.resolution || 'raw');
          setStoredSpanSec(data.stored_span_seconds || 300);
          setSeriesMap(data.series || {});
          return;
        }
        const q = selectedMetrics.map(encodeURIComponent).join(',');
        const res = await fetch(`/api/history/timeseries?metrics=${q}&range_sec=${rangeSec}&max_points=1200`);
        if (!res.ok || cancelled) return;
        const data = await res.json();
        setResolution(data.resolution || 'raw');
        setStoredSpanSec(data.stored_span_seconds || 0);
        setSeriesMap(data.series || {});
      } catch {}
    };
    load();
    if (DEMO_MODE) return () => { cancelled = true; };
    const timer = window.setInterval(load, 4000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [selectedMetrics, rangeSec]);

  const toggleMetric = (m: string) => {
    setSelectedMetrics((prev) =>
      prev.includes(m) ? prev.filter((x) => x !== m) : [...prev.slice(-5), m]
    );
  };

  const applyCustomRange = (e: React.FormEvent) => {
    e.preventDefault();
    const mins = Number(customMinutes);
    if (mins > 0) setRangeSec(Math.round(mins * 60));
  };

  const exportUrl = (fmt: 'csv' | 'json') =>
    `/api/export/${fmt}?metrics=${encodeURIComponent(selectedMetrics.join(','))}&range_sec=${rangeSec}`;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-base font-semibold text-slate-100 flex items-center gap-2">
            <History className="w-4 h-4 text-cyan-400" />
            Historical SQLite Telemetry Analytics, Multi-Series Comparison & Data Export
          </h1>
          <p className="text-xs font-mono text-slate-400">
            Active SQLite Span Stored: {formatUptime(storedSpanSec)} · Query Tier: {resolution}
          </p>
        </div>

        <div className="flex flex-wrap gap-2 text-xs font-mono">
          <a
            href={exportUrl('csv')}
            download="telemetry_export.csv"
            className="px-2.5 py-1.5 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 flex items-center gap-1.5"
          >
            <Download className="w-3.5 h-3.5" /> CSV Export
          </a>
          <a
            href={exportUrl('json')}
            target="_blank"
            rel="noreferrer"
            className="px-2.5 py-1.5 rounded bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 flex items-center gap-1.5"
          >
            <Download className="w-3.5 h-3.5" /> JSON Series
          </a>
          <a
            href="/api/export/snapshot?mask_serials=true"
            download="hardware_snapshot_masked.json"
            className="px-2.5 py-1.5 rounded bg-cyan-600/20 hover:bg-cyan-600/30 border border-cyan-500/40 text-cyan-300 flex items-center gap-1.5"
          >
            <Download className="w-3.5 h-3.5" /> Masked Full Snapshot
          </a>
        </div>
      </div>

      {/* Time Range Bar — Only enables ranges covered by stored data (+ immediate next window) */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3 flex flex-wrap items-center justify-between gap-2 text-xs font-mono">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-slate-400 mr-1">Time Window:</span>
          {TIME_RANGES.map((tr) => {
            // Enable 1m & 5m always, and enable longer ranges once stored data reaches at least 25% of previous tier
            const supported = tr.sec <= 300 || storedSpanSec >= tr.sec * 0.2;
            return (
              <button
                key={tr.label}
                disabled={!supported}
                title={
                  supported
                    ? `Query last ${tr.label}`
                    : `Requires longer stored session history (currently ${formatUptime(storedSpanSec)} recorded)`
                }
                onClick={() => setRangeSec(tr.sec)}
                className={`px-2.5 py-1 rounded border ${
                  rangeSec === tr.sec
                    ? 'border-cyan-500/60 bg-cyan-500/20 text-cyan-300'
                    : supported
                    ? 'border-slate-700 bg-slate-900 text-slate-300 hover:bg-slate-800'
                    : 'border-slate-800/60 bg-slate-950/40 text-slate-600 cursor-not-allowed'
                }`}
              >
                {tr.label}
              </button>
            );
          })}
        </div>

        <form onSubmit={applyCustomRange} className="flex items-center gap-1.5">
          <input
            type="number"
            min={1}
            placeholder="Custom min"
            value={customMinutes}
            onChange={(e) => setCustomMinutes(e.target.value)}
            className="w-28 bg-slate-900 border border-slate-700 rounded px-2 py-1 text-slate-200"
          />
          <button
            type="submit"
            className="px-2.5 py-1 rounded bg-slate-800 border border-slate-700 hover:bg-slate-700 text-slate-200"
          >
            Apply
          </button>
        </form>
      </div>

      {/* Interactive Zoomable Multi-Series EChart */}
      <EChartBox
        title="Multi-Sensor Historical Comparison (Scroll or Drag Slider to Zoom & Pan)"
        subtitle={`${selectedMetrics.length} series selected · Tier: ${resolution}`}
        height={340}
        showZoom
        series={selectedMetrics.map((m) => {
          const desc = sensors.find((s) => s.metric_id === m || s.sensor_id === m);
          return {
            name: desc ? `${desc.display_label} (${desc.unit})` : m,
            data: (seriesMap[m] || []).map((p: any) => ({ ts: p.ts, val: p.val })),
          };
        })}
      />

      {/* Multi-Sensor Comparison Picker */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
        <div className="flex items-center justify-between">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Select Sensors to Compare (Up to 6 Simultaneous Series)
          </h2>
          <span className="text-[11px] font-mono text-slate-400">
            Selected: {selectedMetrics.join(', ')}
          </span>
        </div>
        <div className="max-h-64 overflow-y-auto grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-1.5 text-xs font-mono">
          {numericSensors.map((s) => {
            const active = selectedMetrics.includes(s.metric_id);
            return (
              <button
                key={s.sensor_id}
                type="button"
                onClick={() => toggleMetric(s.metric_id)}
                className={`text-left px-2.5 py-1.5 rounded border truncate flex items-center justify-between gap-2 ${
                  active
                    ? 'border-cyan-500/50 bg-cyan-500/15 text-cyan-200'
                    : 'border-slate-800 bg-slate-900/60 text-slate-400 hover:text-slate-200'
                }`}
              >
                <span className="truncate">{s.display_label}</span>
                <span className="shrink-0 tabular-nums text-slate-300">
                  {s.value} {s.unit}
                </span>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
};
