import React from 'react';
import { Info } from 'lucide-react';
import { LiveSeriesPoint } from '../hooks/useTelemetry';
import { SensorDescriptor, UnitPreferences } from '../types';
import { formatBytes, formatNum, formatPct } from '../utils/format';
import { EChartBox } from '../components/EChartBox';
import { MetricCard } from '../components/MetricCard';

interface IntelIgpuPageProps {
  igpuData: Record<string, any>;
  sensorsByMetric: Record<string, SensorDescriptor>;
  units: UnitPreferences;
  onInspect: (id: string) => void;
  getSeries: (key: string) => LiveSeriesPoint[];
}

export const IntelIgpuPage: React.FC<IntelIgpuPageProps> = ({
  igpuData,
  sensorsByMetric,
  units,
  onInspect,
  getSeries,
}) => {
  if (!igpuData || !igpuData.static) {
    return <div className="text-xs font-mono text-slate-400">Loading Intel UHD iGPU telemetry...</div>;
  }

  const st = igpuData.static;
  const freq = igpuData.frequencies_mhz || {};
  const act = igpuData.activity || {};
  const eng = act.engines_user_fdinfo_pct || {};
  const mem = igpuData.shared_memory || {};
  const throt = igpuData.throttling || {};
  const clients: any[] = igpuData.clients || [];
  const s = (m: string) => sensorsByMetric[m];

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-base font-semibold text-slate-100">{st.model_name}</h1>
        <p className="text-xs font-mono text-slate-400">
          PCI {st.pci_bdf} ({st.pci_id}) · DRM {st.card_name} · Active Bound Driver:{' '}
          <span className="text-cyan-300 font-semibold">{st.bound_driver}</span>
        </p>
      </div>

      {/* Driver Binding Verification Notice (i915 bound vs xe loaded-unbound!) */}
      <div className="bg-cyan-950/20 border border-cyan-500/35 rounded-lg p-3 text-xs flex items-start gap-2.5">
        <Info className="w-4 h-4 text-cyan-400 shrink-0 mt-0.5" />
        <div className="space-y-1">
          <div className="font-semibold text-cyan-200">
            Dynamic Driver Binding Verification: <code className="font-mono">{st.bound_driver}</code> Controls Device
          </div>
          <p className="text-slate-300">{st.driver_binding_note}</p>
        </div>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-2.5">
        <MetricCard
          label="Actual GT Clock"
          valueDisplay={formatNum(freq.actual, 'MHz', 0)}
          subtext={`Range ${freq.min}–${freq.max} MHz`}
          sensor={s('intel_igpu.frequency.actual_mhz')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Requested Clock"
          valueDisplay={formatNum(freq.requested, 'MHz', 0)}
          subtext={`P-Unit ${formatNum(freq.punit_requested, 'MHz', 0)}`}
          sensor={s('intel_igpu.frequency.requested_mhz')}
          onInspect={onInspect}
        />
        <MetricCard
          label="GT Hardware Active"
          valueDisplay={formatPct(act.gt_active_derived_pct)}
          subtext={`RC6 Idle ${formatPct(act.rc6_residency_pct)}`}
          sensor={s('intel_igpu.utilization.gt_active_derived_pct')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Render/3D (rcs0)"
          valueDisplay={formatPct(eng.render)}
          subtext="User DRM fdinfo delta"
          sensor={s('intel_igpu.engine.render.busy_pct')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Blitter (bcs0)"
          valueDisplay={formatPct(eng.copy)}
          subtext="Copy engine fdinfo"
          sensor={s('intel_igpu.engine.copy.busy_pct')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Video HEVC (vcs0)"
          valueDisplay={formatPct(eng.video)}
          subtext="Codec engine fdinfo"
          sensor={s('intel_igpu.engine.video.busy_pct')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Video Enh (vecs0)"
          valueDisplay={formatPct(eng.video_enhance)}
          subtext="SFC enhance fdinfo"
          sensor={s('intel_igpu.engine.video_enhance.busy_pct')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Shared RAM Resident"
          valueDisplay={formatBytes(mem.shared_resident_bytes, units.capacity)}
          subtext={`Allocated BOs: ${formatBytes(mem.shared_allocated_bytes, units.capacity)}`}
          sensor={s('intel_igpu.memory.shared_resident_bytes')}
          onInspect={onInspect}
        />
      </div>

      {/* Live Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <EChartBox
          title="Intel GT Frequency Scaling"
          subtitle={`RPn ${freq.rpn} MHz · RP1 ${freq.rp1} MHz · RP0 ${freq.rp0} MHz`}
          unit="MHz"
          minY={0}
          maxY={1500}
          series={[{ name: 'Actual GT MHz', color: '#38bdf8', data: getSeries('igpu.freq_act'), area: true }]}
        />
        <EChartBox
          title="RC6 Power-Gate Residency & Engine Activity"
          subtitle="Sysfs RC6 + User DRM fdinfo"
          unit="%"
          minY={0}
          maxY={100}
          series={[
            { name: 'RC6 Idle %', color: '#34d399', data: getSeries('igpu.rc6') },
            { name: 'Render (rcs0) %', color: '#a78bfa', data: getSeries('igpu.render') },
            { name: 'Video (vcs0) %', color: '#f59e0b', data: getSeries('igpu.video') },
          ]}
        />
      </div>

      {/* Shared Memory Semantics & Throttle Reasons */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2 text-xs">
          <h2 className="font-semibold uppercase tracking-wider text-slate-200">
            Shared System Memory Semantics (Non-VRAM Architecture)
          </h2>
          <p className="text-slate-400">{mem.semantics_note}</p>
          <div className="grid grid-cols-2 gap-2 font-mono pt-1">
            <div className="bg-slate-900/70 border border-slate-800 rounded p-2">
              <div className="text-slate-500 text-[10px]">Resident Shared System DDR5</div>
              <div className="text-slate-100 font-semibold">
                {formatBytes(mem.shared_resident_bytes, units.capacity)}
              </div>
            </div>
            <div className="bg-slate-900/70 border border-slate-800 rounded p-2">
              <div className="text-slate-500 text-[10px]">Total Allocated GEM Buffers</div>
              <div className="text-slate-100 font-semibold">
                {formatBytes(mem.shared_allocated_bytes, units.capacity)}
              </div>
            </div>
            <div className="bg-slate-900/70 border border-slate-800 rounded p-2">
              <div className="text-slate-500 text-[10px]">Stolen Memory Resident (Clients)</div>
              <div className="text-slate-100 font-semibold">
                {formatBytes(mem.stolen_resident_bytes, units.capacity)}
              </div>
            </div>
            <div className="bg-slate-900/70 border border-slate-800 rounded p-2">
              <div className="text-slate-500 text-[10px]">Accessible DRM Clients</div>
              <div className="text-slate-100 font-semibold">
                {mem.accessible_drm_clients_count} clients ({mem.inaccessible_other_user_pids} root PIDs skipped)
              </div>
            </div>
          </div>
        </div>

        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2 text-xs">
          <h2 className="font-semibold uppercase tracking-wider text-slate-200">
            GT0 Hardware Throttle Reason Registers
          </h2>
          <div className="grid grid-cols-3 gap-2 font-mono text-[11px]">
            {Object.entries(throt.flags || {}).map(([k, v]) => (
              <div
                key={k}
                className={`rounded border px-2.5 py-1.5 flex items-center justify-between ${
                  v === 1
                    ? 'border-amber-500/50 bg-amber-950/20 text-amber-300'
                    : 'border-slate-800 bg-slate-900/60 text-slate-400'
                }`}
              >
                <span>{k}</span>
                <span className="font-semibold">{String(v)}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* DRM Client Processes */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          Accessible Intel i915 DRM Client Processes ({clients.length})
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
              <tr>
                <th className="py-1.5 pr-3">PID</th>
                <th className="py-1.5 pr-3">Process</th>
                <th className="py-1.5 pr-3">DRM Client IDs</th>
                <th className="py-1.5 pr-3">Resident Shared RAM</th>
                <th className="py-1.5 pr-3">Total GEM Buffer RAM</th>
                <th className="py-1.5">Render Cumulative (ms)</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {clients.map((c) => (
                <tr key={c.pid}>
                  <td className="py-1.5 pr-3 text-cyan-300">{c.pid}</td>
                  <td className="py-1.5 pr-3 text-slate-100">{c.name}</td>
                  <td className="py-1.5 pr-3 text-slate-400">{(c.client_ids || []).join(', ')}</td>
                  <td className="py-1.5 pr-3 tabular-nums text-emerald-300">
                    {formatBytes(c.shared_system_resident_bytes, units.capacity)}
                  </td>
                  <td className="py-1.5 pr-3 tabular-nums text-slate-300">
                    {formatBytes(c.shared_system_total_bytes, units.capacity)}
                  </td>
                  <td className="py-1.5 tabular-nums text-slate-400">
                    {((c.engine_ns?.render || 0) / 1e6).toFixed(2)} ms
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
