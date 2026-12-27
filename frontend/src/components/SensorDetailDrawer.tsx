import React, { useEffect, useState } from 'react';
import { ShieldAlert, Star, Terminal, X } from 'lucide-react';
import { DEMO_BASE, DEMO_MODE } from '../hooks/useTelemetry';
import { SensorDescriptor } from '../types';
import { formatLocalDateTime } from '../utils/format';
import {
  AvailabilityBadge,
  CollectionBadge,
  FreshnessBadge,
  KindBadge,
  SeverityBadge,
  ThresholdSourceBadge,
} from './Badges';
import { EChartBox } from './EChartBox';

interface SensorDetailDrawerProps {
  sensor: SensorDescriptor | null;
  isFavourite: boolean;
  onToggleFavourite: (id: string) => void;
  onClose: () => void;
}

export const SensorDetailDrawer: React.FC<SensorDetailDrawerProps> = ({
  sensor,
  isFavourite,
  onToggleFavourite,
  onClose,
}) => {
  const [rangeSec, setRangeSec] = useState(300);
  const [histPoints, setHistPoints] = useState<Array<{ ts: number; val: number }>>([]);
  const [resolution, setResolution] = useState('raw');

  useEffect(() => {
    if (!sensor) return;
    let cancelled = false;
    const load = async () => {
      try {
        if (DEMO_MODE) {
          const res = await fetch(DEMO_BASE + 'history.json');
          if (!res.ok || cancelled) return;
          const data = await res.json();
          setResolution(data.resolution || 'raw');
          const pts = data.series?.[sensor.metric_id] || data.series?.[sensor.sensor_id] || [];
          setHistPoints(pts.map((p: any) => ({ ts: p.ts, val: p.val })));
          return;
        }
        const res = await fetch(
          `/api/history/timeseries?metrics=${encodeURIComponent(sensor.sensor_id)}&range_sec=${rangeSec}`
        );
        if (!res.ok || cancelled) return;
        const data = await res.json();
        setResolution(data.resolution || 'raw');
        const pts = data.series?.[sensor.sensor_id] || [];
        setHistPoints(pts.map((p: any) => ({ ts: p.ts, val: p.val })));
      } catch {}
    };
    load();
    if (DEMO_MODE) return () => { cancelled = true; };
    const timer = window.setInterval(load, 3000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [sensor, rangeSec]);

  if (!sensor) return null;

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/60 backdrop-blur-xs">
      <div className="w-full max-w-2xl bg-[#0b111d] border-l border-slate-800 h-full overflow-y-auto p-5 flex flex-col gap-4 shadow-2xl">
        <div className="flex items-start justify-between gap-3 border-b border-slate-800 pb-3">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <span className="text-[11px] font-mono uppercase text-cyan-400">{sensor.category}</span>
              <KindBadge kind={sensor.measurement_kind} />
              <AvailabilityBadge status={sensor.availability_status} />
              <CollectionBadge status={sensor.collection_status} />
              <SeverityBadge severity={sensor.health_severity} />
              <FreshnessBadge freshness={sensor.freshness} />
            </div>
            <h2 className="text-lg font-semibold text-slate-100 mt-1">{sensor.display_label}</h2>
            <p className="text-xs font-mono text-slate-400 mt-0.5 break-all">{sensor.sensor_id}</p>
          </div>
          <div className="flex items-center gap-2">
            <button
              onClick={() => onToggleFavourite(sensor.metric_id)}
              className={`px-2.5 py-1.5 rounded border text-xs font-mono flex items-center gap-1.5 ${
                isFavourite
                  ? 'border-amber-500/40 bg-amber-500/15 text-amber-300'
                  : 'border-slate-700 bg-slate-800/60 text-slate-300 hover:bg-slate-800'
              }`}
            >
              <Star className="w-3.5 h-3.5" fill={isFavourite ? 'currentColor' : 'none'} />
              {isFavourite ? 'Pinned' : 'Pin'}
            </button>
            <button
              onClick={onClose}
              className="p-1.5 rounded bg-slate-800/70 hover:bg-slate-700 text-slate-300"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Live & Session Values */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
          <div className="bg-[#0e1522] border border-slate-800 rounded p-2.5">
            <div className="text-[10px] font-mono text-slate-500 uppercase">Current Reading</div>
            <div className="text-lg font-mono font-semibold text-slate-100 mt-0.5 tabular-nums">
              {sensor.value !== null && sensor.value !== undefined
                ? `${sensor.value} ${sensor.unit}`
                : 'N/A'}
            </div>
          </div>
          <div className="bg-[#0e1522] border border-slate-800 rounded p-2.5">
            <div className="text-[10px] font-mono text-slate-500 uppercase">Session Min</div>
            <div className="text-base font-mono text-slate-200 mt-0.5 tabular-nums">
              {sensor.session_min != null ? `${sensor.session_min.toFixed(2)} ${sensor.unit}` : '—'}
            </div>
          </div>
          <div className="bg-[#0e1522] border border-slate-800 rounded p-2.5">
            <div className="text-[10px] font-mono text-slate-500 uppercase">Session Avg</div>
            <div className="text-base font-mono text-slate-200 mt-0.5 tabular-nums">
              {sensor.session_avg != null ? `${sensor.session_avg.toFixed(2)} ${sensor.unit}` : '—'}
            </div>
          </div>
          <div className="bg-[#0e1522] border border-slate-800 rounded p-2.5">
            <div className="text-[10px] font-mono text-slate-500 uppercase">Session Max</div>
            <div className="text-base font-mono text-slate-200 mt-0.5 tabular-nums">
              {sensor.session_max != null ? `${sensor.session_max.toFixed(2)} ${sensor.unit}` : '—'}
            </div>
          </div>
        </div>

        {/* Permission / Error Diagnostic Box */}
        {(sensor.error_detail || sensor.permission_required || sensor.remediation_hint) && (
          <div className="bg-amber-950/25 border border-amber-500/35 rounded-lg p-3 text-xs space-y-1.5">
            <div className="flex items-center gap-1.5 font-semibold text-amber-300">
              <ShieldAlert className="w-4 h-4" />
              Diagnostic / Access Boundary Details
            </div>
            {sensor.error_detail && (
              <div className="font-mono text-amber-200/90 break-words">Reason: {sensor.error_detail}</div>
            )}
            {sensor.permission_required && (
              <div className="text-slate-300">Required Access: {sensor.permission_required}</div>
            )}
            {sensor.remediation_hint && (
              <div className="bg-slate-950/80 border border-slate-800 rounded p-2 font-mono text-[11px] text-cyan-300 flex items-start gap-2">
                <Terminal className="w-3.5 h-3.5 shrink-0 mt-0.5" />
                <span className="break-all">{sensor.remediation_hint}</span>
              </div>
            )}
          </div>
        )}

        {/* Historical Chart inside Drawer */}
        {sensor.availability_status === 'available' && typeof sensor.value === 'number' && (
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-mono uppercase text-slate-400">
                Stored SQLite Telemetry ({resolution})
              </span>
              <div className="flex gap-1">
                {[
                  { label: '1m', sec: 60 },
                  { label: '5m', sec: 300 },
                  { label: '15m', sec: 900 },
                  { label: '1h', sec: 3600 },
                  { label: '6h', sec: 21600 },
                  { label: '24h', sec: 86400 },
                ].map((r) => (
                  <button
                    key={r.sec}
                    onClick={() => setRangeSec(r.sec)}
                    className={`px-2 py-0.5 rounded text-[11px] font-mono ${
                      rangeSec === r.sec
                        ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/40'
                        : 'bg-slate-800/70 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {r.label}
                  </button>
                ))}
              </div>
            </div>
            <EChartBox
              unit={sensor.unit}
              height={210}
              showZoom
              warningLine={sensor.warning_threshold}
              criticalLine={sensor.critical_threshold}
              series={[{ name: sensor.display_label, data: histPoints, area: true }]}
            />
          </div>
        )}

        {/* Full Provenance Table */}
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg overflow-hidden">
          <div className="px-3 py-2 bg-slate-900/70 border-b border-slate-800 text-xs font-semibold uppercase tracking-wider text-slate-300">
            Sensor Provenance & Kernel Interface Metadata
          </div>
          <dl className="divide-y divide-slate-800/80 text-xs font-mono">
            {[
              ['Metric ID', sensor.metric_id],
              ['Stable Sensor ID', `${sensor.sensor_id}${sensor.is_provisional_id ? ' (Provisional)' : ' (Hardware-Anchored)'}`],
              ['Parent Component', sensor.component_id],
              ['Raw Hardware Label', sensor.raw_label],
              ['Raw Unscaled Reading', sensor.raw_value !== null && sensor.raw_value !== undefined ? String(sensor.raw_value) : 'None'],
              ['Collection Source', sensor.source],
              ['Chip / Device', sensor.chip_name || '—'],
              ['Bound Kernel Driver', sensor.driver || '—'],
              ['Collector Subsystem', `${sensor.collector_name} (${sensor.poll_interval_ms} ms)`],
              ['Resolved Sysfs / API Path', sensor.resolved_path],
              ['Quality Classification', sensor.quality],
              [
                'Hardware / Kernel Thresholds',
                sensor.warning_threshold != null || sensor.critical_threshold != null
                  ? `Warn: ${sensor.warning_threshold ?? '—'} ${sensor.unit} | Crit: ${sensor.critical_threshold ?? '—'} ${sensor.unit}`
                  : 'None exposed',
              ],
              [
                'Duplicate Correlation Group',
                sensor.duplicate_group_id
                  ? `${sensor.duplicate_group_id} (${sensor.is_primary_in_group ? 'Primary Logical Source' : 'Secondary Duplicate Exposure'})`
                  : 'Unique physical channel',
              ],
              ['Last Successful Sample', formatLocalDateTime(sensor.last_success_utc)],
              ['Session Sample Count', String(sensor.session_samples)],
            ].map(([k, v]) => (
              <div key={k} className="grid grid-cols-3 px-3 py-2 gap-2">
                <dt className="text-slate-500">{k}</dt>
                <dd className="col-span-2 text-slate-200 break-all">{v}</dd>
              </div>
            ))}
            {sensor.threshold_source && (
              <div className="grid grid-cols-3 px-3 py-2 gap-2 items-center">
                <dt className="text-slate-500">Threshold Provenance</dt>
                <dd className="col-span-2">
                  <ThresholdSourceBadge source={sensor.threshold_source} />
                </dd>
              </div>
            )}
            {sensor.notes && (
              <div className="grid grid-cols-3 px-3 py-2 gap-2">
                <dt className="text-slate-500">Engineering Notes</dt>
                <dd className="col-span-2 text-cyan-200/90 font-sans">{sensor.notes}</dd>
              </div>
            )}
          </dl>
        </div>
      </div>
    </div>
  );
};
