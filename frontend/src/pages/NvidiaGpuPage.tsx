import React from 'react';
import { CheckCircle2, XCircle } from 'lucide-react';
import { LiveSeriesPoint } from '../hooks/useTelemetry';
import { SensorDescriptor, UnitPreferences } from '../types';
import {
  convertTemp,
  formatBytes,
  formatNum,
  formatPct,
  formatTemp,
} from '../utils/format';
import { EChartBox } from '../components/EChartBox';
import { MetricCard } from '../components/MetricCard';

interface NvidiaGpuPageProps {
  nvData: Record<string, any>;
  sensorsByMetric: Record<string, SensorDescriptor>;
  units: UnitPreferences;
  onInspect: (id: string) => void;
  getSeries: (key: string) => LiveSeriesPoint[];
}

export const NvidiaGpuPage: React.FC<NvidiaGpuPageProps> = ({
  nvData,
  sensorsByMetric,
  units,
  onInspect,
  getSeries,
}) => {
  if (!nvData || !nvData.static) {
    return <div className="text-xs font-mono text-slate-400">Loading persistent NVML telemetry...</div>;
  }

  const st = nvData.static;
  const lv = nvData.live || {};
  const procs: any[] = nvData.processes || [];
  const caps: Record<string, any> = nvData.capabilities || {};
  const s = (m: string) => sensorsByMetric[m];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div>
          <h1 className="text-base font-semibold text-slate-100">
            {st.name} — {st.architecture}
          </h1>
          <p className="text-xs font-mono text-slate-400">
            PCI {st.pci_bus_id} ({st.pci_device_id}) · Driver {st.driver_version} · CUDA {st.cuda_version} · VBIOS{' '}
            {st.vbios_version} · Collector: {nvData.collector_mode}
          </p>
        </div>
        <span className="px-2.5 py-1 rounded bg-emerald-500/15 border border-emerald-500/30 text-xs font-mono text-emerald-300">
          State {lv.pstate || '—'} · Throttle: {(lv.throttle_reasons_active || []).join(', ')}
        </span>
      </div>

      {/* Strictly Separated GPU Measurement Cards (Section 7!) */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
        <MetricCard
          label="1. Compute SM Util"
          valueDisplay={formatPct(lv.gpu_util_pct, 0)}
          subtext="Kernel SM execution %"
          sensor={s('nvidia.utilization.gpu')}
          onInspect={onInspect}
        />
        <MetricCard
          label="2. Mem-Bus Interface"
          valueDisplay={formatPct(lv.mem_bus_util_pct, 0)}
          subtext="GDDR6 bus controller (NOT VRAM)"
          sensor={s('nvidia.utilization.memory_interface')}
          onInspect={onInspect}
        />
        <MetricCard
          label="3 & 4. Dedicated VRAM"
          valueDisplay={formatBytes(lv.vram_used_bytes, units.capacity)}
          subtext={`${formatPct(lv.vram_used_pct)} of ${formatBytes(lv.vram_total_bytes, units.capacity)}`}
          sensor={s('nvidia.memory.used_bytes')}
          onInspect={onInspect}
        />
        <MetricCard
          label="5 & 6. NVENC / NVDEC"
          valueDisplay={`${formatPct(lv.encoder_util_pct, 0)} / ${formatPct(lv.decoder_util_pct, 0)}`}
          subtext={`Video Clk ${formatNum(lv.clock_video_mhz, 'MHz', 0)}`}
          sensor={s('nvidia.utilization.encoder')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Core Die Temp"
          valueDisplay={formatTemp(lv.temperature_gpu_c, units.temperature)}
          subtext={`Slowdown ${st.temp_slowdown_c}°C · Max ${st.temp_shutdown_c}°C`}
          sensor={s('nvidia.temperature.gpu')}
          onInspect={onInspect}
        />
        <MetricCard
          label="Board Power Draw"
          valueDisplay={formatNum(lv.power_draw_w, 'W', 2)}
          subtext={`Limit ${formatNum(lv.power_limit_w, 'W', 0)} (Max ${st.power_max_limit_w}W)`}
          sensor={s('nvidia.power.draw_w')}
          onInspect={onInspect}
        />

        <MetricCard
          label="Graphics / SM Clock"
          valueDisplay={formatNum(lv.clock_graphics_mhz, 'MHz', 0)}
          subtext={`Max Boost ${st.max_clock_graphics_mhz} MHz`}
          sensor={s('nvidia.clock.graphics_mhz')}
          onInspect={onInspect}
        />
        <MetricCard
          label="GDDR6 Mem Clock"
          valueDisplay={formatNum(lv.clock_memory_mhz, 'MHz', 0)}
          subtext={`Max ${st.max_clock_mem_mhz} MHz`}
          sensor={s('nvidia.clock.memory_mhz')}
          onInspect={onInspect}
        />
        <MetricCard
          label="PCIe Link State"
          valueDisplay={
            lv.pcie_gen_current != null ? `Gen ${lv.pcie_gen_current} x${lv.pcie_width_current}` : 'N/A'
          }
          subtext={`Host Root Port Max: Gen ${st.gpu_max_pcie_gen} x${st.host_root_port_max_pcie_width ?? st.gpu_max_pcie_width}`}
          sensor={s('nvidia.pcie.current_gen')}
          onInspect={onInspect}
        />
        <MetricCard
          label="PCIe Bus TX / RX"
          valueDisplay={`${formatNum(lv.pcie_tx_kbps, '', 0)} / ${formatNum(lv.pcie_rx_kbps, 'KB/s', 0)}`}
          subtext="Live 20ms NVML sample"
          sensor={s('nvidia.pcie.tx_kbps')}
          onInspect={onInspect}
        />
        <MetricCard
          label="BAR1 Aperture"
          valueDisplay={formatBytes(lv.bar1_used_bytes, units.capacity)}
          subtext={`of ${formatBytes(lv.bar1_total_bytes, units.capacity)}`}
          sensor={s('nvidia.bar1.used_bytes')}
          onInspect={onInspect}
        />
        <MetricCard
          label="NVML GPU Fan"
          valueDisplay="N/A"
          unavailableReason="Unsupported via NVML — controlled by Dell EC (see GPU Fan / fan2)"
          sensor={s('nvidia.fan.speed_pct')}
          onInspect={onInspect}
        />
      </div>

      {/* Live Charts */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <EChartBox
          title="Compute SM vs Memory-Interface vs Codec Activity"
          subtitle="Distinct NVML Utilization Engines"
          unit="%"
          minY={0}
          maxY={100}
          series={[
            { name: 'Compute SM %', color: '#34d399', data: getSeries('ov.nvidia_util_pct'), area: true },
            { name: 'GDDR6 Bus %', color: '#38bdf8', data: getSeries('ov.nvidia_mem_bus_pct') },
            { name: 'NVENC %', color: '#f59e0b', data: getSeries('nv.enc') },
            { name: 'NVDEC %', color: '#a78bfa', data: getSeries('nv.dec') },
          ]}
        />
        <EChartBox
          title="GPU Die Temperature & Power Draw"
          subtitle={`Hardware Slowdown = ${st.temp_slowdown_c}°C`}
          warningLine={convertTemp(st.temp_slowdown_c, units.temperature)}
          criticalLine={convertTemp(st.temp_shutdown_c, units.temperature)}
          series={[
            {
              name: `GPU Temp (°${units.temperature})`,
              color: '#fb7185',
              data: getSeries('ov.nvidia_temp_c').map((p) => ({
                ts: p.ts,
                val: convertTemp(p.val, units.temperature) ?? p.val,
              })),
            },
            { name: 'Power Draw (W)', color: '#f59e0b', data: getSeries('ov.nvidia_power_w') },
          ]}
        />
        <EChartBox
          title="Graphics & Memory Clocks"
          subtitle="Dynamic P-State Frequency Scaling"
          unit="MHz"
          minY={0}
          series={[
            { name: 'Graphics Clock', color: '#38bdf8', data: getSeries('nv.clk_gfx') },
            { name: 'Memory Clock', color: '#a78bfa', data: getSeries('nv.clk_mem') },
          ]}
        />
        <EChartBox
          title="PCIe Bus Throughput (TX / RX)"
          subtitle="KB/s"
          unit="KB/s"
          minY={0}
          series={[
            { name: 'PCIe TX', color: '#34d399', data: getSeries('nv.pcie_tx') },
            { name: 'PCIe RX', color: '#38bdf8', data: getSeries('nv.pcie_rx') },
          ]}
        />
      </div>

      {/* Active GPU Processes Table */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Active GPU Compute & Graphics Processes ({procs.length})
          </h2>
          <span className="text-[11px] font-mono text-slate-400">{nvData.process_utilization_note}</span>
        </div>
        {procs.length === 0 ? (
          <div className="text-xs font-mono text-slate-500 py-2">No active NVML contexts detected.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs font-mono text-left">
              <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
                <tr>
                  <th className="py-1.5 pr-3">PID</th>
                  <th className="py-1.5 pr-3">Process</th>
                  <th className="py-1.5 pr-3">Workload Classification</th>
                  <th className="py-1.5 pr-3">Context</th>
                  <th className="py-1.5 pr-3">Allocated VRAM</th>
                  <th className="py-1.5 pr-3">SM Sample %</th>
                  <th className="py-1.5">Command Line</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {procs.map((p) => (
                  <tr key={p.pid}>
                    <td className="py-1.5 pr-3 text-cyan-300">{p.pid}</td>
                    <td className="py-1.5 pr-3 text-slate-100 font-semibold">{p.name}</td>
                    <td className="py-1.5 pr-3">
                      <span className="px-1.5 py-0.5 rounded bg-indigo-500/15 border border-indigo-500/30 text-indigo-300 text-[10px]">
                        {p.workload_type}
                      </span>
                    </td>
                    <td className="py-1.5 pr-3 text-slate-300">{(p.contexts || []).join(' + ')}</td>
                    <td className="py-1.5 pr-3 tabular-nums text-emerald-300">
                      {formatBytes(p.used_vram_bytes, units.capacity)}
                    </td>
                    <td className="py-1.5 pr-3 tabular-nums text-slate-400">
                      {p.sm_util_pct != null ? `${p.sm_util_pct}%` : '— (Idle)'}
                    </td>
                    <td className="py-1.5 text-slate-500 truncate max-w-xs" title={p.cmdline}>
                      {p.cmdline || '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* NVML Capability Probe Matrix */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          Verified NVML Hardware Capability Matrix (GA106M Laptop GPU)
        </h2>
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2 text-[11px] font-mono">
          {Object.entries(caps).map(([k, v]: [string, any]) => (
            <div
              key={k}
              className={`rounded border p-2 flex items-start gap-1.5 ${
                v.supported
                  ? 'border-emerald-500/25 bg-emerald-950/10 text-emerald-300'
                  : 'border-slate-800 bg-slate-900/60 text-slate-400'
              }`}
              title={v.error || 'Supported & verified'}
            >
              {v.supported ? (
                <CheckCircle2 className="w-3.5 h-3.5 shrink-0 mt-0.5 text-emerald-400" />
              ) : (
                <XCircle className="w-3.5 h-3.5 shrink-0 mt-0.5 text-slate-500" />
              )}
              <div className="truncate">
                <div className="truncate">{k}</div>
                {!v.supported && <div className="text-[9px] text-slate-500 truncate">NotSupported</div>}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
