import React, { useMemo, useState } from 'react';
import { Activity, Layers, Lock, Speaker } from 'lucide-react';
import { ComponentDescriptor, UnitPreferences } from '../types';
import { formatBytes, formatPct, formatThroughputBps, formatUptime } from '../utils/format';

interface ProcessesPageProps {
  procData: Record<string, any>;
  units: UnitPreferences;
}

type SortField = 'cpu_system_pct' | 'rss_bytes' | 'io_read_bps' | 'nvidia_vram_bytes' | 'threads';
type PresetFilter = 'all' | 'cpu' | 'mem' | 'gpu' | 'disk';

export const ProcessesPage: React.FC<ProcessesPageProps> = ({ procData, units }) => {
  const [search, setSearch] = useState('');
  const [grouped, setGrouped] = useState(false);
  const [preset, setPreset] = useState<PresetFilter>('all');
  const [sortBy, setSortBy] = useState<SortField>('cpu_system_pct');

  const rawProcs: any[] = procData?.processes || [];
  const rawGroups: any[] = procData?.application_groups || [];

  const rows = useMemo(() => {
    const q = search.toLowerCase();
    if (grouped) {
      return [...rawGroups]
        .filter((g) => !q || g.app_name.toLowerCase().includes(q))
        .sort((a, b) => (b[sortBy === 'threads' ? 'total_threads' : sortBy] || 0) - (a[sortBy === 'threads' ? 'total_threads' : sortBy] || 0));
    }
    return [...rawProcs]
      .filter((p) => {
        if (
          q &&
          !p.name.toLowerCase().includes(q) &&
          !String(p.pid).includes(q) &&
          !(p.exe || '').toLowerCase().includes(q)
        ) {
          return false;
        }
        if (preset === 'cpu') return (p.cpu_system_pct || 0) >= 0.2;
        if (preset === 'mem') return (p.memory_pct || 0) >= 0.5;
        if (preset === 'gpu') return (p.gpus || []).length > 0;
        if (preset === 'disk') return (p.io_read_bps || 0) > 0 || (p.io_write_bps || 0) > 0;
        return true;
      })
      .sort((a, b) => (b[sortBy] || 0) - (a[sortBy] || 0));
  }, [grouped, rawGroups, rawProcs, search, preset, sortBy]);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-base font-semibold text-slate-100 flex items-center gap-2">
            <Activity className="w-4 h-4 text-cyan-400" />
            Interactive Process & GPU Workload Monitor ({procData?.total_process_count ?? 0} Total OS Processes)
          </h1>
          <p className="text-xs text-slate-400 flex items-center gap-1.5">
            <Lock className="w-3 h-3 text-emerald-400" /> {procData?.read_only_notice}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs font-mono">
          <input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search PID, name, executable..."
            className="bg-slate-900 border border-slate-700 rounded px-2.5 py-1 text-slate-200 w-56"
          />
          <button
            onClick={() => setGrouped((g) => !g)}
            className={`px-2.5 py-1 rounded border ${
              grouped
                ? 'border-cyan-500/50 bg-cyan-500/15 text-cyan-300'
                : 'border-slate-700 bg-slate-800 text-slate-300'
            }`}
          >
            {grouped ? 'Grouped by App' : 'Individual PIDs'}
          </button>
        </div>
      </div>

      {/* Quick Filter & Sort Pills */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-mono">
        {!grouped && (
          <div className="flex gap-1.5 flex-wrap">
            {(
              [
                ['all', 'All Sampled'],
                ['cpu', 'CPU-Active'],
                ['mem', 'Memory-Heavy'],
                ['gpu', 'GPU Clients (RTX / i915)'],
                ['disk', 'Disk I/O Active'],
              ] as Array<[PresetFilter, string]>
            ).map(([k, lbl]) => (
              <button
                key={k}
                onClick={() => setPreset(k)}
                className={`px-2.5 py-1 rounded border ${
                  preset === k
                    ? 'border-cyan-500/50 bg-cyan-500/15 text-cyan-300'
                    : 'border-slate-800 bg-[#0e1522] text-slate-400'
                }`}
              >
                {lbl}
              </button>
            ))}
          </div>
        )}
        <div className="flex items-center gap-1.5">
          <span className="text-slate-500">Sort:</span>
          {(
            [
              ['cpu_system_pct', 'CPU %'],
              ['rss_bytes', 'RAM RSS'],
              ['nvidia_vram_bytes', 'NVIDIA VRAM'],
              ['io_read_bps', 'Disk I/O'],
              ['threads', 'Threads'],
            ] as Array<[SortField, string]>
          ).map(([f, lbl]) => (
            <button
              key={f}
              onClick={() => setSortBy(f)}
              className={`px-2 py-0.5 rounded ${
                sortBy === f ? 'bg-slate-700 text-white' : 'bg-slate-900 text-slate-400'
              }`}
            >
              {lbl}
            </button>
          ))}
        </div>
      </div>

      <div className="bg-[#0e1522] border border-slate-800 rounded-lg overflow-x-auto">
        {grouped ? (
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800 bg-slate-900/60">
              <tr>
                <th className="py-2 px-3">Application</th>
                <th className="py-2 pr-3">Processes</th>
                <th className="py-2 pr-3">Threads</th>
                <th className="py-2 pr-3">System CPU %</th>
                <th className="py-2 pr-3">Total RSS</th>
                <th className="py-2 pr-3">RAM %</th>
                <th className="py-2 pr-3">NVIDIA VRAM</th>
                <th className="py-2 pr-3">iGPU Shared RAM</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {rows.map((g: any) => (
                <tr key={g.app_name} className="hover:bg-slate-800/30">
                  <td className="py-1.5 px-3 text-slate-100 font-semibold">{g.app_name}</td>
                  <td className="py-1.5 pr-3 text-cyan-300">{g.process_count}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{g.total_threads}</td>
                  <td className="py-1.5 pr-3 tabular-nums text-emerald-300">{formatPct(g.cpu_system_pct, 2)}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{formatBytes(g.rss_bytes, units.capacity)}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{formatPct(g.memory_pct, 2)}</td>
                  <td className="py-1.5 pr-3 tabular-nums text-violet-300">
                    {g.nvidia_vram_bytes > 0 ? formatBytes(g.nvidia_vram_bytes, units.capacity) : '—'}
                  </td>
                  <td className="py-1.5 pr-3 tabular-nums text-cyan-200">
                    {g.intel_igpu_shared_bytes > 0
                      ? formatBytes(g.intel_igpu_shared_bytes, units.capacity)
                      : '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800 bg-slate-900/60">
              <tr>
                <th className="py-2 px-3">PID</th>
                <th className="py-2 pr-3">Name</th>
                <th className="py-2 pr-3">CPU (Sys / Thread)</th>
                <th className="py-2 pr-3">RSS Memory</th>
                <th className="py-2 pr-3">Mem %</th>
                <th className="py-2 pr-3">Threads</th>
                <th className="py-2 pr-3">Disk R / W</th>
                <th className="py-2 pr-3">GPU Association & Memory</th>
                <th className="py-2 pr-3">Status / Uptime</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {rows.slice(0, 150).map((p: any) => (
                <tr key={p.pid} className="hover:bg-slate-800/30">
                  <td className="py-1.5 px-3 text-cyan-300">{p.pid}</td>
                  <td className="py-1.5 pr-3 text-slate-100 font-semibold" title={p.exe || p.name}>
                    {p.name}
                  </td>
                  <td className="py-1.5 pr-3 tabular-nums">
                    <span className="text-emerald-300">{formatPct(p.cpu_system_pct, 2)}</span>{' '}
                    <span className="text-slate-500">({formatPct(p.cpu_thread_pct, 1)})</span>
                  </td>
                  <td className="py-1.5 pr-3 tabular-nums">{formatBytes(p.rss_bytes, units.capacity)}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{formatPct(p.memory_pct, 2)}</td>
                  <td className="py-1.5 pr-3 tabular-nums text-slate-400">{p.threads}</td>
                  <td className="py-1.5 pr-3 tabular-nums text-slate-300">
                    {p.io_read_bps != null
                      ? `${formatThroughputBps(p.io_read_bps)} / ${formatThroughputBps(p.io_write_bps)}`
                      : 'Restricted'}
                  </td>
                  <td className="py-1.5 pr-3">
                    {p.nvidia_vram_bytes ? (
                      <span className="text-emerald-300">
                        RTX: {formatBytes(p.nvidia_vram_bytes, units.capacity)}
                      </span>
                    ) : null}
                    {p.nvidia_vram_bytes && p.intel_igpu_shared_bytes ? ' · ' : null}
                    {p.intel_igpu_shared_bytes ? (
                      <span className="text-cyan-300">
                        i915: {formatBytes(p.intel_igpu_shared_bytes, units.capacity)}
                      </span>
                    ) : null}
                    {!p.nvidia_vram_bytes && !p.intel_igpu_shared_bytes && (
                      <span className="text-slate-600">—</span>
                    )}
                  </td>
                  <td className="py-1.5 pr-3 text-slate-400">
                    {p.status} · {formatUptime(p.uptime_sec)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
};

interface InventoryPageProps {
  components: ComponentDescriptor[];
  periphData: Record<string, any>;
}

export const InventoryPage: React.FC<InventoryPageProps> = ({ components, periphData }) => {
  const [search, setSearch] = useState('');
  const q = search.toLowerCase();

  const filteredComps = components.filter(
    (c) =>
      !q ||
      c.name.toLowerCase().includes(q) ||
      c.category.toLowerCase().includes(q) ||
      (c.driver || '').toLowerCase().includes(q) ||
      (c.model || '').toLowerCase().includes(q) ||
      (c.bus_address || '').toLowerCase().includes(q)
  );

  const audio = periphData?.audio || {};
  const cameras: any[] = periphData?.cameras || [];
  const bt: any[] = periphData?.bluetooth || [];
  const inputs: any[] = periphData?.input_devices || [];
  const displays: any[] = periphData?.displays || [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-base font-semibold text-slate-100 flex items-center gap-2">
            <Layers className="w-4 h-4 text-cyan-400" />
            Unified Hardware Inventory, Audio Codecs, Cameras, Bluetooth & Displays
          </h1>
          <p className="text-xs text-slate-400">
            Dynamically discovered hardware components ({components.length} logical subsystems + multimedia & input nodes).
          </p>
        </div>
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search inventory..."
          className="bg-slate-900 border border-slate-700 rounded px-3 py-1.5 text-xs font-mono text-slate-200 w-64"
        />
      </div>

      {/* Multimedia, Audio Codecs, Webcam, Bluetooth & Displays */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2.5 text-xs">
          <h2 className="font-semibold uppercase tracking-wider text-slate-200 flex items-center gap-1.5">
            <Speaker className="w-4 h-4 text-cyan-400" />
            ALSA Sound Controllers, Hardware HDA Codecs & PipeWire Endpoints
          </h2>
          <div className="space-y-2 font-mono">
            {(audio.alsa_cards || []).map((c: any) => (
              <div key={c.card_index} className="bg-slate-900/70 border border-slate-800 rounded p-2.5">
                <div className="text-cyan-300 font-semibold">
                  Card {c.card_index} [{c.id}]: {c.name} ({c.driver})
                </div>
                <div className="text-slate-400 text-[11px]">{c.detail}</div>
                {(c.codecs || []).map((cd: any, idx: number) => (
                  <div key={idx} className="text-emerald-300 text-[11px] mt-1">
                    ↳ Hardware Codec: {cd.codec_name} (Vendor {cd.vendor_id}, Subsys {cd.subsystem_id})
                  </div>
                ))}
              </div>
            ))}
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-1 font-mono text-[11px]">
            <div>
              <div className="text-slate-400 uppercase mb-1">PipeWire Sinks (Outputs)</div>
              {(audio.pipewire_sinks || []).map((sk: any) => (
                <div key={sk.node_id} className="text-slate-200 truncate" title={sk.name}>
                  {sk.is_default ? '★ ' : '• '}
                  {sk.name} {sk.volume_info ? `[${sk.volume_info}]` : ''}
                </div>
              ))}
            </div>
            <div>
              <div className="text-slate-400 uppercase mb-1">PipeWire Sources (Microphones)</div>
              {(audio.pipewire_sources || []).map((sr: any) => (
                <div key={sr.node_id} className="text-slate-200 truncate" title={sr.name}>
                  {sr.is_default ? '★ ' : '• '}
                  {sr.name} {sr.volume_info ? `[${sr.volume_info}]` : ''}
                </div>
              ))}
            </div>
          </div>
        </div>

        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-3 text-xs font-mono">
          <div>
            <h2 className="font-sans font-semibold uppercase tracking-wider text-slate-200 mb-1.5">
              Cameras (V4L2), Bluetooth HCI & DRM Display Connectors
            </h2>
            <div className="space-y-1">
              {cameras.map((cam) => (
                <div key={cam.device} className="text-slate-200">
                  <span className="text-cyan-300">[Camera]</span> {cam.device} — {cam.name}
                </div>
              ))}
              {bt.map((b) => (
                <div key={b.adapter} className="text-slate-200">
                  <span className="text-indigo-300">[Bluetooth]</span> {b.adapter} (driver: {b.driver})
                </div>
              ))}
              {displays
                .filter((d) => d.status === 'connected')
                .map((d) => (
                  <div key={d.connector} className="text-emerald-300">
                    [Display Connected] {d.connector} — Mode {d.preferred_mode || 'active'} ({d.modes_count} modes)
                  </div>
                ))}
            </div>
          </div>

          <div className="border-t border-slate-800 pt-2">
            <div className="font-sans font-semibold uppercase tracking-wider text-slate-300 mb-1">
              Enumerated Input Devices ({inputs.length})
            </div>
            <div className="max-h-36 overflow-y-auto space-y-0.5 text-[11px] text-slate-300">
              {inputs.map((inp, i) => (
                <div key={i} className="truncate" title={inp.phys}>
                  • {inp.name} <span className="text-slate-500">({inp.handlers})</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Component Registry Table */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          Registered Logical & Physical Components ({filteredComps.length})
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
              <tr>
                <th className="py-1.5 pr-3">Component ID</th>
                <th className="py-1.5 pr-3">Category</th>
                <th className="py-1.5 pr-3">Name</th>
                <th className="py-1.5 pr-3">Driver</th>
                <th className="py-1.5 pr-3">Bus / Address</th>
                <th className="py-1.5">Device Path</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {filteredComps.map((c) => (
                <tr key={c.component_id}>
                  <td className="py-1.5 pr-3 text-cyan-300">{c.component_id}</td>
                  <td className="py-1.5 pr-3 uppercase text-slate-400">{c.category}</td>
                  <td className="py-1.5 pr-3 text-slate-100 font-semibold">{c.name}</td>
                  <td className="py-1.5 pr-3 text-emerald-300">{c.driver || '—'}</td>
                  <td className="py-1.5 pr-3 text-slate-300">{c.bus_address || '—'}</td>
                  <td className="py-1.5 text-slate-500 truncate max-w-xs" title={c.device_path || ''}>
                    {c.device_path || '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
