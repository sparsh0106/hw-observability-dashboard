import React, { useState } from 'react';
import { ArrowDown, ArrowUp, RotateCcw, SlidersHorizontal } from 'lucide-react';
import { LiveSeriesPoint } from '../hooks/useTelemetry';
import { NavPageId, SensorDescriptor, TelemetryFrame, UnitPreferences } from '../types';
import {
  convertTemp,
  formatBytes,
  formatNum,
  formatPct,
  formatTemp,
  formatThroughputBps,
  formatUptime,
} from '../utils/format';
import { EChartBox } from '../components/EChartBox';
import { MetricCard } from '../components/MetricCard';

interface OverviewPageProps {
  frame: TelemetryFrame;
  sensorsByMetric: Record<string, SensorDescriptor>;
  units: UnitPreferences;
  favourites: string[];
  onToggleFavourite: (id: string) => void;
  onInspect: (id: string) => void;
  onNavigate: (page: NavPageId) => void;
  getSeries: (key: string) => LiveSeriesPoint[];
}

const DEFAULT_SECTIONS = ['favourites', 'kpi_cards', 'charts_compute_thermal', 'charts_io_net'];

export const OverviewPage: React.FC<OverviewPageProps> = ({
  frame,
  sensorsByMetric,
  units,
  favourites,
  onToggleFavourite,
  onInspect,
  getSeries,
}) => {
  const [sectionOrder, setSectionOrder] = useState<string[]>(() => {
    try {
      const saved = localStorage.getItem('hwobs_overview_order');
      return saved ? JSON.parse(saved) : DEFAULT_SECTIONS;
    } catch {
      return DEFAULT_SECTIONS;
    }
  });
  const [customizeOpen, setCustomizeOpen] = useState(false);

  const moveSection = (idx: number, dir: -1 | 1) => {
    const next = [...sectionOrder];
    const swapIdx = idx + dir;
    if (swapIdx < 0 || swapIdx >= next.length) return;
    [next[idx], next[swapIdx]] = [next[swapIdx], next[idx]];
    setSectionOrder(next);
    try {
      localStorage.setItem('hwobs_overview_order', JSON.stringify(next));
    } catch {}
  };

  const resetOrder = () => {
    setSectionOrder(DEFAULT_SECTIONS);
    try {
      localStorage.removeItem('hwobs_overview_order');
    } catch {}
  };

  const ov = frame.overview || {};
  const s = (m: string) => sensorsByMetric[m];
  const isFav = (m: string) => favourites.includes(m);

  const tempSeries = (key: string) =>
    getSeries(key).map((p) => ({
      ts: p.ts,
      val: convertTemp(p.val, units.temperature) ?? p.val,
    }));

  const favSensors = favourites
    .map((fid) => sensorsByMetric[fid])
    .filter((x): x is SensorDescriptor => Boolean(x));

  const renderSection = (secId: string) => {
    if (secId === 'favourites') {
      if (favSensors.length === 0) return null;
      return (
        <section key="favourites" className="space-y-2">
          <div className="flex items-center justify-between">
            <h2 className="text-xs font-mono uppercase tracking-wider text-amber-300/90">
              ★ Pinned Sensor Favourites ({favSensors.length})
            </h2>
          </div>
          <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-6 gap-2.5">
            {favSensors.map((fs) => (
              <MetricCard
                key={fs.sensor_id}
                label={fs.display_label}
                valueDisplay={
                  fs.value === null || fs.value === undefined
                    ? 'N/A'
                    : fs.unit === 'C'
                    ? formatTemp(Number(fs.value), units.temperature)
                    : fs.unit === 'B'
                    ? formatBytes(Number(fs.value), units.capacity)
                    : fs.unit === 'B/s'
                    ? formatThroughputBps(Number(fs.value))
                    : `${fs.value} ${fs.unit}`
                }
                sensor={fs}
                metricId={fs.metric_id}
                isFavourite
                onToggleFavourite={onToggleFavourite}
                onInspect={onInspect}
              />
            ))}
          </div>
        </section>
      );
    }

    if (secId === 'kpi_cards') {
      return (
        <section key="kpi_cards" className="space-y-2">
          <h2 className="text-xs font-mono uppercase tracking-wider text-slate-400">
            Core Hardware Telemetry Snapshot (Dell G15 5520)
          </h2>
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
            <MetricCard
              label="CPU Utilization"
              valueDisplay={formatPct(ov.cpu_util_pct)}
              subtext={`Peak ${formatNum(ov.cpu_peak_freq_mhz, 'MHz', 0)} · Avg ${formatNum(ov.cpu_avg_freq_mhz, 'MHz', 0)}`}
              sensor={s('cpu.utilization.total')}
              metricId="cpu.utilization.total"
              isFavourite={isFav('cpu.utilization.total')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="CPU Package Temp"
              valueDisplay={formatTemp(ov.cpu_temp_c, units.temperature)}
              subtext="coretemp DTS (TjMax 100°C)"
              sensor={s('cpu.package.temperature')}
              metricId="cpu.package.temperature"
              isFavourite={isFav('cpu.package.temperature')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="CPU Package Power"
              valueDisplay={formatNum(ov.cpu_package_power_w, 'W', 2)}
              unavailableReason="RAPL energy_uj restricted (0400 root) — PL1 90W / PL2 115W readable"
              sensor={s('cpu.power.package_avg_w')}
              metricId="cpu.power.package_avg_w"
              isFavourite={isFav('cpu.power.package_avg_w')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="RTX 3060 Compute"
              valueDisplay={formatPct(ov.nvidia_util_pct, 0)}
              subtext={`Mem Bus ${formatPct(ov.nvidia_mem_bus_pct, 0)} · ${formatNum(ov.nvidia_power_w, 'W', 1)}`}
              sensor={s('nvidia.utilization.gpu')}
              metricId="nvidia.utilization.gpu"
              isFavourite={isFav('nvidia.utilization.gpu')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="RTX 3060 Die Temp"
              valueDisplay={formatTemp(ov.nvidia_temp_c, units.temperature)}
              subtext="Slowdown 102°C · Max 105°C"
              sensor={s('nvidia.temperature.gpu')}
              metricId="nvidia.temperature.gpu"
              isFavourite={isFav('nvidia.temperature.gpu')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="RTX 3060 VRAM"
              valueDisplay={formatBytes(ov.nvidia_vram_used_bytes, units.capacity)}
              subtext={`${formatPct(ov.nvidia_vram_used_pct)} of ${formatBytes(ov.nvidia_vram_total_bytes, units.capacity)}`}
              sensor={s('nvidia.memory.used_bytes')}
              metricId="nvidia.memory.used_bytes"
              isFavourite={isFav('nvidia.memory.used_bytes')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />

            <MetricCard
              label="Intel UHD iGPU"
              valueDisplay={formatPct(ov.intel_igpu_gt_active_pct)}
              subtext={`${formatNum(ov.intel_igpu_freq_mhz, 'MHz', 0)} · Render ${formatPct(ov.intel_igpu_render_pct)}`}
              sensor={s('intel_igpu.utilization.gt_active_derived_pct')}
              metricId="intel_igpu.utilization.gt_active_derived_pct"
              isFavourite={isFav('intel_igpu.utilization.gt_active_derived_pct')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="System RAM Used"
              valueDisplay={formatBytes(ov.ram_used_bytes, units.capacity)}
              subtext={`${formatPct(ov.ram_used_pct)} of ${formatBytes(ov.ram_total_bytes, units.capacity)}`}
              sensor={s('memory.used_bytes')}
              metricId="memory.used_bytes"
              isFavourite={isFav('memory.used_bytes')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="Swap Usage"
              valueDisplay={formatBytes(ov.swap_used_bytes, units.capacity)}
              subtext={`${formatPct(ov.swap_used_pct)} of ${formatBytes(ov.swap_total_bytes, units.capacity)}`}
              sensor={s('memory.swap.used_bytes')}
              metricId="memory.swap.used_bytes"
              isFavourite={isFav('memory.swap.used_bytes')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="990 PRO SSD Temp"
              valueDisplay={formatTemp(ov.ssd_composite_temp_c, units.temperature)}
              subtext={`Controller ASIC ${formatTemp(ov.ssd_sensor2_temp_c, units.temperature)}`}
              sensor={s('storage.nvme.temperature.composite')}
              metricId="storage.nvme.temperature.composite"
              isFavourite={isFav('storage.nvme.temperature.composite')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="990 PRO SMART"
              valueDisplay={
                ov.ssd_smart_passed === true
                  ? 'PASSED'
                  : ov.ssd_smart_passed === false
                  ? 'FAILED'
                  : 'N/A'
              }
              subtext={`NVMe Wear Used: ${formatPct(ov.ssd_percent_used, 0)}`}
              sensor={s('storage.nvme.smart.health_passed')}
              metricId="storage.nvme.smart.health_passed"
              isFavourite={isFav('storage.nvme.smart.health_passed')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="SSD I/O Activity"
              valueDisplay={formatPct(ov.ssd_util_pct)}
              subtext={`R ${formatThroughputBps(ov.ssd_read_bps)} · W ${formatThroughputBps(ov.ssd_write_bps)}`}
              sensor={s('storage.nvme0n1.utilization_pct')}
              metricId="storage.nvme0n1.utilization_pct"
              isFavourite={isFav('storage.nvme0n1.utilization_pct')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />

            <MetricCard
              label="CPU Fan (EC #1)"
              valueDisplay={formatNum(ov.cpu_fan_rpm, 'RPM', 0)}
              subtext="Dell EC Tachometer"
              sensor={s('fan.fan1.rpm')}
              metricId="fan.fan1.rpm"
              isFavourite={isFav('fan.fan1.rpm')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="GPU Fan (EC #2)"
              valueDisplay={formatNum(ov.gpu_fan_rpm, 'RPM', 0)}
              subtext="Dell EC Tachometer"
              sensor={s('fan.fan2.rpm')}
              metricId="fan.fan2.rpm"
              isFavourite={isFav('fan.fan2.rpm')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="Battery (BAT0)"
              valueDisplay={formatPct(ov.battery_pct, 0)}
              subtext={`${ov.battery_status || '—'} · AC ${ov.ac_online ? 'Online' : 'Offline'}`}
              sensor={s('battery.bat0.percentage')}
              metricId="battery.bat0.percentage"
              isFavourite={isFav('battery.bat0.percentage')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="Network Download"
              valueDisplay={formatThroughputBps(ov.net_rx_bps)}
              subtext="Physical NICs RX"
              sensor={s('network.physical.rx_bytes_per_sec')}
              metricId="network.physical.rx_bytes_per_sec"
              isFavourite={isFav('network.physical.rx_bytes_per_sec')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="Network Upload"
              valueDisplay={formatThroughputBps(ov.net_tx_bps)}
              subtext="Physical NICs TX"
              sensor={s('network.physical.tx_bytes_per_sec')}
              metricId="network.physical.tx_bytes_per_sec"
              isFavourite={isFav('network.physical.tx_bytes_per_sec')}
              onToggleFavourite={onToggleFavourite}
              onInspect={onInspect}
            />
            <MetricCard
              label="System Uptime"
              valueDisplay={formatUptime(ov.uptime_seconds)}
              subtext={`${frame.coverage.successfully_monitored_sensors}/${frame.coverage.total_discovered_sensors} sensors active`}
              sensor={s('system.uptime_seconds')}
              metricId="system.uptime_seconds"
              onInspect={onInspect}
            />
          </div>
        </section>
      );
    }

    if (secId === 'charts_compute_thermal') {
      return (
        <section key="charts_compute_thermal" className="grid grid-cols-1 lg:grid-cols-2 gap-3">
          <EChartBox
            title="Compute & Memory Utilization"
            subtitle="Live 1s Counter Deltas"
            unit="%"
            minY={0}
            maxY={100}
            series={[
              { name: 'CPU Total %', color: '#38bdf8', data: getSeries('ov.cpu_util_pct'), area: true },
              { name: 'RTX 3060 SM %', color: '#34d399', data: getSeries('ov.nvidia_util_pct') },
              { name: 'Intel iGPU GT %', color: '#a78bfa', data: getSeries('ov.intel_igpu_gt_active_pct') },
              { name: 'System RAM %', color: '#f59e0b', data: getSeries('ov.ram_used_pct') },
            ]}
          />
          <EChartBox
            title="Key Component Temperatures"
            subtitle={`Live Hardware Thermals (°${units.temperature})`}
            unit={units.temperature === 'K' ? 'K' : `°${units.temperature}`}
            series={[
              { name: 'CPU Package', color: '#fb7185', data: tempSeries('ov.cpu_temp_c') },
              { name: 'RTX 3060 Die', color: '#34d399', data: tempSeries('ov.nvidia_temp_c') },
              { name: '990 PRO Composite', color: '#38bdf8', data: tempSeries('ov.ssd_composite_temp_c') },
              { name: '990 PRO ASIC (S2)', color: '#f59e0b', data: tempSeries('ov.ssd_sensor2_temp_c') },
            ]}
          />
        </section>
      );
    }

    if (secId === 'charts_io_net') {
      return (
        <section key="charts_io_net" className="grid grid-cols-1 lg:grid-cols-2 gap-3">
          <EChartBox
            title="Dual EC Cooling Fan Tachometers"
            subtitle="Direct RPM Readings (Read-Only)"
            unit="RPM"
            minY={0}
            series={[
              { name: 'CPU Fan (fan1)', color: '#38bdf8', data: getSeries('ov.cpu_fan_rpm') },
              { name: 'GPU Fan (fan2)', color: '#a78bfa', data: getSeries('ov.gpu_fan_rpm') },
            ]}
          />
          <EChartBox
            title="Physical Network & NVMe Throughput"
            subtitle="KiB/s Interval Deltas"
            unit="KiB/s"
            minY={0}
            series={[
              {
                name: 'Net RX',
                color: '#34d399',
                data: getSeries('ov.net_rx_bps').map((p) => ({ ts: p.ts, val: Math.round(p.val / 1024) })),
              },
              {
                name: 'Net TX',
                color: '#38bdf8',
                data: getSeries('ov.net_tx_bps').map((p) => ({ ts: p.ts, val: Math.round(p.val / 1024) })),
              },
              {
                name: 'NVMe Read',
                color: '#f59e0b',
                data: getSeries('ov.ssd_read_bps').map((p) => ({ ts: p.ts, val: Math.round(p.val / 1024) })),
              },
              {
                name: 'NVMe Write',
                color: '#fb7185',
                data: getSeries('ov.ssd_write_bps').map((p) => ({ ts: p.ts, val: Math.round(p.val / 1024) })),
              },
            ]}
          />
        </section>
      );
    }
    return null;
  };

  const sectionLabels: Record<string, string> = {
    favourites: 'Pinned Sensor Favourites',
    kpi_cards: 'Core Hardware Telemetry Cards',
    charts_compute_thermal: 'Compute & Thermal Live Charts',
    charts_io_net: 'Fan RPM & I/O Throughput Charts',
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-base font-semibold text-slate-100">
            Unified Hardware Observability Overview
          </h1>
          <p className="text-xs text-slate-400">
            Click any metric card to inspect its stable sensor ID, sysfs/API path, raw reading, thresholds, and SQLite history.
          </p>
        </div>
        <button
          onClick={() => setCustomizeOpen((v) => !v)}
          className="px-2.5 py-1.5 rounded border border-slate-700 bg-slate-800/70 hover:bg-slate-800 text-xs font-mono text-slate-300 flex items-center gap-1.5"
        >
          <SlidersHorizontal className="w-3.5 h-3.5" /> Layout
        </button>
      </div>

      {customizeOpen && (
        <div className="bg-[#0e1522] border border-slate-700 rounded-lg p-3 space-y-2 text-xs">
          <div className="flex items-center justify-between">
            <span className="font-mono uppercase text-slate-300">Customize Overview Widget Order</span>
            <button
              onClick={resetOrder}
              className="text-cyan-400 hover:underline font-mono flex items-center gap-1"
            >
              <RotateCcw className="w-3 h-3" /> Reset Default
            </button>
          </div>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5">
            {sectionOrder.map((sid, idx) => (
              <div
                key={sid}
                className="flex items-center justify-between bg-slate-900/80 border border-slate-800 rounded px-2.5 py-1.5 font-mono"
              >
                <span>
                  {idx + 1}. {sectionLabels[sid] || sid}
                </span>
                <div className="flex gap-1">
                  <button
                    disabled={idx === 0}
                    onClick={() => moveSection(idx, -1)}
                    className="p-1 rounded bg-slate-800 disabled:opacity-30"
                  >
                    <ArrowUp className="w-3 h-3" />
                  </button>
                  <button
                    disabled={idx === sectionOrder.length - 1}
                    onClick={() => moveSection(idx, 1)}
                    className="p-1 rounded bg-slate-800 disabled:opacity-30"
                  >
                    <ArrowDown className="w-3 h-3" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {sectionOrder.map((secId) => renderSection(secId))}
    </div>
  );
};
