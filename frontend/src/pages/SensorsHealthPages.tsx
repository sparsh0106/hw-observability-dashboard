import React, { useMemo, useState } from 'react';
import { Database, Play, Radar, ShieldAlert } from 'lucide-react';
import {
  CollectorHealthStatus,
  CoverageSummary,
  SensorDescriptor,
  UnitPreferences,
} from '../types';
import { formatBytes, formatLocalTime } from '../utils/format';
import {
  AvailabilityBadge,
  CollectionBadge,
  FreshnessBadge,
  KindBadge,
  SeverityBadge,
} from '../components/Badges';

interface SensorDiscoveryPageProps {
  sensors: SensorDescriptor[];
  coverage: CoverageSummary;
  onInspect: (id: string) => void;
}

export const SensorDiscoveryPage: React.FC<SensorDiscoveryPageProps> = ({
  sensors,
  coverage,
  onInspect,
}) => {
  const [search, setSearch] = useState('');
  const [catFilter, setCatFilter] = useState('ALL');
  const [availFilter, setAvailFilter] = useState('ALL');
  const [collFilter, setCollFilter] = useState('ALL');
  const [sevFilter, setSevFilter] = useState('ALL');

  const categories = useMemo(
    () => Array.from(new Set(sensors.map((s) => s.category))).sort(),
    [sensors]
  );

  const filtered = useMemo(() => {
    const q = search.toLowerCase();
    return sensors.filter((s) => {
      if (catFilter !== 'ALL' && s.category !== catFilter) return false;
      if (availFilter !== 'ALL' && s.availability_status !== availFilter) return false;
      if (collFilter !== 'ALL' && s.collection_status !== collFilter) return false;
      if (sevFilter !== 'ALL' && s.health_severity !== sevFilter) return false;
      if (
        q &&
        !s.display_label.toLowerCase().includes(q) &&
        !s.raw_label.toLowerCase().includes(q) &&
        !s.sensor_id.toLowerCase().includes(q) &&
        !s.source.toLowerCase().includes(q) &&
        !(s.chip_name || '').toLowerCase().includes(q) &&
        !s.resolved_path.toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });
  }, [sensors, search, catFilter, availFilter, collFilter, sevFilter]);

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-base font-semibold text-slate-100 flex items-center gap-2">
          <Radar className="w-4 h-4 text-cyan-400" />
          Dynamic Sensor Discovery, Provenance Registry & Hardware Coverage Diagnostics
        </h1>
        <p className="text-xs text-slate-400">
          Complete inventory of every discovered hardware channel, unsupported NVML/RAPL domain, permission gate, and cross-interface duplicate group.
        </p>
      </div>

      {/* Section 25 Required Coverage Counts */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2">
        {[
          ['Total Discovered', coverage.total_discovered_sensors, 'text-slate-100'],
          ['Available', coverage.available_sensors, 'text-emerald-300'],
          ['Monitored OK', coverage.successfully_monitored_sensors, 'text-cyan-300'],
          ['Unsupported', coverage.unsupported_sensors, 'text-slate-400'],
          ['Not Exposed', coverage.unexposed_sensors, 'text-slate-400'],
          ['Permission Gated', coverage.permission_restricted_sensors, 'text-amber-300'],
          ['Currently Failing', coverage.failing_sensors, 'text-rose-300'],
          ['Stale / Dup Groups', `${coverage.stale_sensors} / ${coverage.duplicate_correlation_groups}`, 'text-violet-300'],
        ].map(([lbl, val, cls]) => (
          <div key={String(lbl)} className="bg-[#0e1522] border border-slate-800 rounded-lg p-2.5">
            <div className="text-[10px] font-mono uppercase text-slate-500">{lbl}</div>
            <div className={`text-lg font-mono font-bold tabular-nums mt-0.5 ${cls}`}>{val}</div>
          </div>
        ))}
      </div>

      {/* Multi-Facet Filters */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3 flex flex-wrap gap-2 text-xs font-mono">
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search sensor, raw name, chip, path..."
          className="bg-slate-900 border border-slate-700 rounded px-2.5 py-1 text-slate-200 flex-1 min-w-[220px]"
        />
        <select
          value={catFilter}
          onChange={(e) => setCatFilter(e.target.value)}
          className="bg-slate-900 border border-slate-700 rounded px-2 py-1 text-slate-200"
        >
          <option value="ALL">All Categories</option>
          {categories.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
        <select
          value={availFilter}
          onChange={(e) => setAvailFilter(e.target.value)}
          className="bg-slate-900 border border-slate-700 rounded px-2 py-1 text-slate-200"
        >
          <option value="ALL">All Availability</option>
          <option value="available">available</option>
          <option value="unsupported">unsupported</option>
          <option value="not_exposed">not_exposed</option>
          <option value="inaccessible">inaccessible</option>
        </select>
        <select
          value={collFilter}
          onChange={(e) => setCollFilter(e.target.value)}
          className="bg-slate-900 border border-slate-700 rounded px-2 py-1 text-slate-200"
        >
          <option value="ALL">All Collection Results</option>
          <option value="success">success</option>
          <option value="permission_denied">permission_denied</option>
          <option value="unsupported_operation">unsupported_operation</option>
          <option value="collection_error">collection_error</option>
        </select>
        <select
          value={sevFilter}
          onChange={(e) => setSevFilter(e.target.value)}
          className="bg-slate-900 border border-slate-700 rounded px-2 py-1 text-slate-200"
        >
          <option value="ALL">All Severities</option>
          <option value="normal">normal</option>
          <option value="warning">warning</option>
          <option value="critical">critical</option>
        </select>
      </div>

      {/* Comprehensive Sensor Registry Table */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg overflow-x-auto">
        <table className="w-full text-xs font-mono text-left">
          <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800 bg-slate-900/60">
            <tr>
              <th className="py-2 px-3">Category</th>
              <th className="py-2 pr-3">Interpreted Name</th>
              <th className="py-2 pr-3">Raw Label</th>
              <th className="py-2 pr-3">Value</th>
              <th className="py-2 pr-3">Kind</th>
              <th className="py-2 pr-3">Source / Path</th>
              <th className="py-2 pr-3">Availability</th>
              <th className="py-2 pr-3">Collection</th>
              <th className="py-2 pr-3">Freshness</th>
              <th className="py-2 pr-3">Severity</th>
              <th className="py-2 pr-3">Interval</th>
              <th className="py-2 pr-3">Last OK / Error</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/60">
            {filtered.map((s) => (
              <tr
                key={s.sensor_id}
                onClick={() => onInspect(s.sensor_id)}
                className="cursor-pointer hover:bg-slate-800/40"
              >
                <td className="py-1.5 px-3 uppercase text-cyan-400">{s.category}</td>
                <td className="py-1.5 pr-3 text-slate-100 font-semibold">
                  {!s.is_primary_in_group && (
                    <span className="text-[10px] text-violet-400 mr-1">[DUP]</span>
                  )}
                  {s.display_label}
                </td>
                <td className="py-1.5 pr-3 text-slate-400 max-w-[160px] truncate" title={s.raw_label}>
                  {s.raw_label}
                </td>
                <td className="py-1.5 pr-3 tabular-nums text-emerald-300 font-semibold">
                  {s.value !== null && s.value !== undefined ? `${s.value} ${s.unit}` : 'N/A'}
                </td>
                <td className="py-1.5 pr-3"><KindBadge kind={s.measurement_kind} /></td>
                <td className="py-1.5 pr-3 text-slate-400 max-w-[200px] truncate" title={s.resolved_path}>
                  {s.source} · {s.resolved_path}
                </td>
                <td className="py-1.5 pr-3"><AvailabilityBadge status={s.availability_status} /></td>
                <td className="py-1.5 pr-3"><CollectionBadge status={s.collection_status} /></td>
                <td className="py-1.5 pr-3"><FreshnessBadge freshness={s.freshness} /></td>
                <td className="py-1.5 pr-3"><SeverityBadge severity={s.health_severity} /></td>
                <td className="py-1.5 pr-3 tabular-nums text-slate-400">{s.poll_interval_ms}ms</td>
                <td className="py-1.5 pr-3 text-slate-400 max-w-[200px] truncate" title={s.error_detail || ''}>
                  {s.error_detail ? (
                    <span className="text-amber-300">{s.error_detail}</span>
                  ) : (
                    formatLocalTime(s.last_success_utc)
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
};

interface CollectorHealthPageProps {
  collectors: CollectorHealthStatus[];
  diagData: Record<string, any>;
  sensors: SensorDescriptor[];
  units: UnitPreferences;
  onRefresh: () => Promise<void>;
}

export const CollectorHealthPage: React.FC<CollectorHealthPageProps> = ({
  collectors,
  diagData,
  sensors,
  units,
  onRefresh,
}) => {
  const [intervalEdits, setIntervalEdits] = useState<Record<string, string>>({});
  const overhead = diagData?.self_overhead || {};
  const storage = overhead.storage || {};

  const restrictedSensors = sensors.filter(
    (s) => s.availability_status === 'inaccessible' || s.collection_status === 'permission_denied'
  );

  const applyInterval = async (cname: string, ms: number) => {
    await fetch(`/api/collectors/${encodeURIComponent(cname)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ poll_interval_ms: ms }),
    });
    await onRefresh();
  };

  const toggleCollector = async (cname: string, enabled: boolean) => {
    await fetch(`/api/collectors/${encodeURIComponent(cname)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ enabled }),
    });
    await onRefresh();
  };

  const triggerNow = async (cname: string) => {
    await fetch(`/api/collectors/${encodeURIComponent(cname)}/trigger`, { method: 'POST' });
    await onRefresh();
  };

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-base font-semibold text-slate-100 flex items-center gap-2">
          <Database className="w-4 h-4 text-cyan-400" />
          Collector Subsystem Health, Self-Overhead Telemetry, SQLite Retention & Permissions
        </h1>
        <p className="text-xs text-slate-400">
          Each hardware subsystem executes in an isolated non-overlapping async task with bounded timeouts and live configurable polling intervals.
        </p>
      </div>

      {/* Dashboard Self-Overhead & SQLite Storage Summary */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5 text-xs font-mono">
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3">
          <div className="text-[10px] text-slate-500 uppercase">Backend CPU Overhead</div>
          <div className="text-lg text-emerald-300 font-semibold mt-0.5">
            {overhead.cpu_system_pct ?? '0.0'}%
          </div>
          <div className="text-[10px] text-slate-500">PID {overhead.pid} (16-thread norm)</div>
        </div>
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3">
          <div className="text-[10px] text-slate-500 uppercase">Backend Resident RAM</div>
          <div className="text-lg text-cyan-300 font-semibold mt-0.5">
            {formatBytes(overhead.rss_bytes, units.capacity)}
          </div>
          <div className="text-[10px] text-slate-500">
            Threads: {overhead.threads} · FDs: {overhead.open_fds}
          </div>
        </div>
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3">
          <div className="text-[10px] text-slate-500 uppercase">SQLite WAL Size</div>
          <div className="text-lg text-slate-100 font-semibold mt-0.5">
            {formatBytes(storage.db_size_bytes, units.capacity)}
          </div>
          <div className="text-[10px] text-slate-500">
            Cap: {formatBytes(storage.max_db_size_bytes, units.capacity)}
          </div>
        </div>
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3">
          <div className="text-[10px] text-slate-500 uppercase">Raw Samples Stored</div>
          <div className="text-lg text-slate-100 font-semibold mt-0.5">
            {storage.row_counts?.telemetry_raw?.toLocaleString() ?? '0'}
          </div>
          <div className="text-[10px] text-slate-500">
            Retention: {storage.retention?.raw_hours ?? 2}h raw
          </div>
        </div>
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3">
          <div className="text-[10px] text-slate-500 uppercase">10s / 1m Rollups</div>
          <div className="text-lg text-slate-100 font-semibold mt-0.5">
            {storage.row_counts?.telemetry_agg_10s ?? 0} / {storage.row_counts?.telemetry_agg_1m ?? 0}
          </div>
          <div className="text-[10px] text-slate-500">24h (10s) · 30d (1m)</div>
        </div>
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3">
          <div className="text-[10px] text-slate-500 uppercase">Batch Flush Latency</div>
          <div className="text-lg text-emerald-300 font-semibold mt-0.5">
            {storage.last_flush_duration_ms ?? 0} ms
          </div>
          <div className="text-[10px] text-slate-500">
            WS Clients: {overhead.websocket_clients ?? 1}
          </div>
        </div>
      </div>

      {/* Independent Collectors Table with Live Interval Tuning */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          Independent Async Collectors & Live Polling Interval Configuration ({collectors.length})
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
              <tr>
                <th className="py-1.5 pr-3">Collector</th>
                <th className="py-1.5 pr-3">State</th>
                <th className="py-1.5 pr-3">Metrics</th>
                <th className="py-1.5 pr-3">Last / Avg / Max Latency</th>
                <th className="py-1.5 pr-3">Runs / Errors</th>
                <th className="py-1.5 pr-3">Last Success</th>
                <th className="py-1.5">Configure Interval (ms)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {collectors.map((c) => {
                const editVal = intervalEdits[c.collector_name] ?? String(c.poll_interval_ms);
                return (
                  <tr key={c.collector_name}>
                    <td className="py-1.5 pr-3 text-cyan-300 font-semibold">{c.collector_name}</td>
                    <td className="py-1.5 pr-3">
                      <button
                        onClick={() => toggleCollector(c.collector_name, !c.enabled)}
                        className={`px-2 py-0.5 rounded text-[10px] border ${
                          c.enabled
                            ? 'border-emerald-500/30 bg-emerald-500/15 text-emerald-300'
                            : 'border-slate-700 bg-slate-800 text-slate-400'
                        }`}
                      >
                        {c.enabled ? 'ENABLED' : 'PAUSED'}
                      </button>
                    </td>
                    <td className="py-1.5 pr-3 tabular-nums text-slate-200">{c.metrics_emitted}</td>
                    <td className="py-1.5 pr-3 tabular-nums text-slate-300">
                      {c.last_duration_ms} / {c.avg_duration_ms} / {c.max_duration_ms} ms
                    </td>
                    <td className="py-1.5 pr-3 tabular-nums">
                      <span className="text-slate-200">{c.total_runs}</span> /{' '}
                      <span className={c.total_errors > 0 ? 'text-rose-400' : 'text-slate-500'}>
                        {c.total_errors}
                      </span>
                    </td>
                    <td className="py-1.5 pr-3 text-slate-400">{formatLocalTime(c.last_success_utc)}</td>
                    <td className="py-1.5 flex items-center gap-1.5">
                      <input
                        type="number"
                        min={250}
                        step={250}
                        value={editVal}
                        onChange={(e) =>
                          setIntervalEdits((p) => ({ ...p, [c.collector_name]: e.target.value }))
                        }
                        className="w-20 bg-slate-900 border border-slate-700 rounded px-1.5 py-0.5 text-slate-200"
                      />
                      <button
                        onClick={() => applyInterval(c.collector_name, Number(editVal))}
                        className="px-2 py-0.5 rounded bg-cyan-600/25 border border-cyan-500/40 text-cyan-200 hover:bg-cyan-600/40"
                      >
                        Set
                      </button>
                      <button
                        title="Trigger immediate sample"
                        onClick={() => triggerNow(c.collector_name)}
                        className="p-1 rounded bg-slate-800 hover:bg-slate-700 text-slate-300"
                      >
                        <Play className="w-3 h-3" />
                      </button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      {/* Least-Privilege Permission Boundary Summary */}
      <div className="bg-[#0e1522] border border-amber-500/30 rounded-lg p-3.5 space-y-2.5 text-xs">
        <div className="flex items-center gap-2 font-semibold uppercase tracking-wider text-amber-300">
          <ShieldAlert className="w-4 h-4" />
          Least-Privilege Permission Boundaries Detected ({restrictedSensors.length} Restricted Sensors)
        </div>
        <p className="text-slate-300">
          The backend runs strictly unprivileged as an ordinary desktop user bound to <code>127.0.0.1:8000</code> and never requests unrestricted passwordless sudo. Below are the exact Linux kernel permission gates encountered and their narrowly scoped read-only remediations:
        </p>
        <div className="space-y-2 font-mono">
          {restrictedSensors.map((rs) => (
            <div key={rs.sensor_id} className="bg-slate-900/80 border border-slate-800 rounded p-2.5 space-y-1">
              <div className="flex items-center justify-between text-amber-200 font-semibold">
                <span>{rs.display_label} ({rs.collector_name})</span>
                <span className="text-[10px] text-slate-400">{rs.resolved_path}</span>
              </div>
              {rs.permission_required && (
                <div className="text-slate-300 text-[11px]">Why restricted: {rs.permission_required}</div>
              )}
              {rs.remediation_hint && (
                <div className="text-cyan-300 text-[11px] break-all">Remediation: {rs.remediation_hint}</div>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
