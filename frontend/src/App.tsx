import React, { useMemo, useState } from 'react';
import {
  Activity,
  BatteryCharging,
  Bell,
  Cpu,
  Database,
  Download,
  Fan,
  Gauge,
  HardDrive,
  History,
  Layers,
  MemoryStick,
  Monitor,
  Network,
  Pause,
  Play,
  Radar,
  Search,
  Server,
  Terminal,
  Thermometer,
  Usb,
} from 'lucide-react';
import { AlertsDrawer } from './components/AlertsDrawer';
import { SensorDetailDrawer } from './components/SensorDetailDrawer';
import { DEMO_MODE, useTelemetry } from './hooks/useTelemetry';
import { BatteryPage, MotherboardPage } from './pages/BatteryMotherboardPages';
import { CpuPage } from './pages/CpuPage';
import { DiagnosticsPage, HistoryPage } from './pages/DiagnosticsHistoryPages';
import { IntelIgpuPage } from './pages/IntelIgpuPage';
import { NetworkPage, PcieUsbPage } from './pages/NetworkPeripheralsPages';
import { NvidiaGpuPage } from './pages/NvidiaGpuPage';
import { OverviewPage } from './pages/OverviewPage';
import { InventoryPage, ProcessesPage } from './pages/ProcessesInventoryPages';
import { RamPage } from './pages/RamPage';
import { CollectorHealthPage, SensorDiscoveryPage } from './pages/SensorsHealthPages';
import { StoragePage } from './pages/StoragePage';
import { FansPage, ThermalPage } from './pages/ThermalFansPages';
import { CapacityUnitMode, NavPageId, SensorDescriptor, TempUnitMode, UnitPreferences } from './types';
import { formatLocalTime } from './utils/format';

interface NavItem {
  id: NavPageId;
  num: number;
  label: string;
  icon: React.FC<{ className?: string }>;
  group: string;
}

const NAV_ITEMS: NavItem[] = [
  { id: 'overview', num: 1, label: 'Overview', icon: Gauge, group: 'Core Telemetry' },
  { id: 'cpu', num: 2, label: 'CPU (i7-12650H)', icon: Cpu, group: 'Core Telemetry' },
  { id: 'nvidia_gpu', num: 3, label: 'NVIDIA RTX 3060', icon: Monitor, group: 'Core Telemetry' },
  { id: 'intel_igpu', num: 4, label: 'Intel UHD iGPU', icon: Monitor, group: 'Core Telemetry' },
  { id: 'ram', num: 5, label: 'RAM (40 GiB DDR5)', icon: MemoryStick, group: 'Core Telemetry' },
  { id: 'storage', num: 6, label: 'Storage (990 PRO)', icon: HardDrive, group: 'Core Telemetry' },

  { id: 'thermal', num: 7, label: 'Thermal Monitoring', icon: Thermometer, group: 'Cooling & Power' },
  { id: 'fans', num: 8, label: 'Fans & Cooling', icon: Fan, group: 'Cooling & Power' },
  { id: 'battery', num: 9, label: 'Battery & Power', icon: BatteryCharging, group: 'Cooling & Power' },
  { id: 'motherboard', num: 10, label: 'Motherboard Sensors', icon: Server, group: 'Cooling & Power' },

  { id: 'network', num: 11, label: 'Network', icon: Network, group: 'Buses & Workloads' },
  { id: 'pcie_usb', num: 12, label: 'PCIe & USB Devices', icon: Usb, group: 'Buses & Workloads' },
  { id: 'processes', num: 13, label: 'Processes', icon: Activity, group: 'Buses & Workloads' },
  { id: 'inventory', num: 14, label: 'Hardware Inventory', icon: Layers, group: 'Buses & Workloads' },

  { id: 'diagnostics', num: 15, label: 'System Diagnostics', icon: Terminal, group: 'Observability' },
  { id: 'history', num: 16, label: 'Historical Analytics', icon: History, group: 'Observability' },
  { id: 'sensors', num: 17, label: 'Sensor Discovery', icon: Radar, group: 'Observability' },
  { id: 'health', num: 18, label: 'Collector & App Health', icon: Database, group: 'Observability' },
];

export const App: React.FC = () => {
  const {
    frame,
    wsStatus,
    paused,
    setPaused,
    sensors,
    components,
    allAlerts,
    alertRules,
    refreshRegistryAndAlerts,
    favourites,
    toggleFavourite,
    getSeries,
  } = useTelemetry();

  const [activePage, setActivePage] = useState<NavPageId>('overview');
  const [units, setUnits] = useState<UnitPreferences>({ capacity: 'binary', temperature: 'C' });
  const [inspectedId, setInspectedId] = useState<string | null>(null);
  const [alertsOpen, setAlertsOpen] = useState(false);
  const [quickSearch, setQuickSearch] = useState('');

  const sensorsByMetric = useMemo(() => {
    const map: Record<string, SensorDescriptor> = {};
    for (const s of sensors) {
      map[s.sensor_id] = s;
      if (s.is_primary_in_group || !map[s.metric_id]) {
        map[s.metric_id] = s;
      }
    }
    return map;
  }, [sensors]);

  const inspectedSensor = inspectedId ? sensorsByMetric[inspectedId] || null : null;

  const quickResults = useMemo(() => {
    const q = quickSearch.trim().toLowerCase();
    if (!q) return [];
    return sensors
      .filter(
        (s) =>
          s.display_label.toLowerCase().includes(q) ||
          s.raw_label.toLowerCase().includes(q) ||
          s.metric_id.toLowerCase().includes(q) ||
          s.source.toLowerCase().includes(q)
      )
      .slice(0, 10);
  }, [quickSearch, sensors]);

  const activeAlertsCount = frame?.active_alerts?.length || allAlerts.filter((a) => a.active).length;

  const groups = ['Core Telemetry', 'Cooling & Power', 'Buses & Workloads', 'Observability'];

  return (
    <div className="min-h-screen flex flex-col lg:flex-row bg-[#080c14] text-slate-100">
      {/* Left Engineering Navigation Sidebar (All 18 Pages) */}
      <aside className="w-full lg:w-60 shrink-0 bg-[#0b101b] border-b lg:border-b-0 lg:border-r border-slate-800/90 flex flex-col">
        <div className="p-3.5 border-b border-slate-800/90">
          <div className="flex items-center justify-between">
            <span className="text-xs font-mono font-bold tracking-wider uppercase text-cyan-400">
              DELL G15 5520
            </span>
            <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-400">
              READ-ONLY
            </span>
          </div>
          <div className="text-xs font-semibold text-slate-200 mt-0.5">
            Hardware Observability
          </div>
          <div className="text-[10px] font-mono text-slate-500 mt-0.5">
            127.0.0.1:8000 · Local Only
          </div>
        </div>

        <nav className="flex-1 overflow-y-auto p-2 space-y-3">
          {groups.map((grp) => (
            <div key={grp}>
              <div className="px-2 mb-1 text-[10px] font-mono uppercase tracking-wider text-slate-500">
                {grp}
              </div>
              <div className="space-y-0.5">
                {NAV_ITEMS.filter((n) => n.group === grp).map((item) => {
                  const Icon = item.icon;
                  const active = activePage === item.id;
                  return (
                    <button
                      key={item.id}
                      onClick={() => setActivePage(item.id)}
                      className={`w-full flex items-center justify-between px-2.5 py-1.5 rounded text-xs transition-colors ${
                        active
                          ? 'bg-cyan-500/15 text-cyan-300 border border-cyan-500/35 font-medium'
                          : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/50 border border-transparent'
                      }`}
                    >
                      <span className="flex items-center gap-2 truncate">
                        <Icon className="w-3.5 h-3.5 shrink-0" />
                        <span className="truncate">{item.label}</span>
                      </span>
                      <span className="text-[10px] font-mono text-slate-600">{item.num}</span>
                    </button>
                  );
                })}
              </div>
            </div>
          ))}
        </nav>

        {frame?.coverage && (
          <div className="p-3 border-t border-slate-800/90 text-[11px] font-mono text-slate-400 space-y-1">
            <div className="flex justify-between">
              <span>Monitored OK:</span>
              <span className="text-emerald-400 font-semibold">
                {frame.coverage.successfully_monitored_sensors}
              </span>
            </div>
            <div className="flex justify-between">
              <span>Unsupported/Gated:</span>
              <span className="text-amber-300">
                {frame.coverage.unsupported_sensors +
                  frame.coverage.unexposed_sensors +
                  frame.coverage.permission_restricted_sensors}
              </span>
            </div>
          </div>
        )}
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col min-w-0">
        {DEMO_MODE && (
          <div className="bg-amber-500/15 border-b border-amber-500/40 text-amber-200 text-xs font-mono px-4 py-1.5">
            STATIC DEMO — a sanitized one-time snapshot from a Dell G15 5520. Not live. Clone the repo and run ./start.sh for real local telemetry.
          </div>
        )}
        {/* Top Telemetry Bar */}
        <header className="sticky top-0 z-30 bg-[#0b101b]/95 backdrop-blur border-b border-slate-800/90 px-4 py-2.5 flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex items-center gap-2.5 flex-wrap">
            <span
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded text-[11px] font-mono border ${
                wsStatus === 'connected'
                  ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-300'
                  : wsStatus === 'connecting'
                  ? 'border-amber-500/35 bg-amber-500/10 text-amber-300'
                  : 'border-rose-500/40 bg-rose-500/15 text-rose-300'
              }`}
            >
              <span
                className={`w-2 h-2 rounded-full ${
                  wsStatus === 'connected' && !paused
                    ? 'bg-emerald-400 animate-pulse'
                    : 'bg-amber-400'
                }`}
              />
              {DEMO_MODE ? 'DEMO SNAPSHOT' : paused ? 'PAUSED' : wsStatus.toUpperCase()}
              {frame?.timestamp_utc ? ` · ${formatLocalTime(frame.timestamp_utc)}` : ''}
            </span>

            <button
              onClick={() => setPaused((p) => !p)}
              className="px-2 py-1 rounded border border-slate-700 bg-slate-800/70 hover:bg-slate-800 text-xs font-mono text-slate-300 flex items-center gap-1"
            >
              {paused ? <Play className="w-3 h-3" /> : <Pause className="w-3 h-3" />}
              {paused ? 'Resume' : 'Freeze'}
            </button>

            {/* Quick Sensor Jump Search */}
            <div className="relative">
              <div className="flex items-center bg-slate-900 border border-slate-700 rounded px-2 py-1 text-xs font-mono">
                <Search className="w-3.5 h-3.5 text-slate-500 mr-1.5" />
                <input
                  value={quickSearch}
                  onChange={(e) => setQuickSearch(e.target.value)}
                  placeholder="Quick inspect sensor..."
                  className="bg-transparent focus:outline-none text-slate-200 w-44 sm:w-56"
                />
              </div>
              {quickResults.length > 0 && (
                <div className="absolute left-0 mt-1 w-80 bg-[#0e1522] border border-slate-700 rounded-lg shadow-2xl z-50 divide-y divide-slate-800 text-xs font-mono">
                  {quickResults.map((qr) => (
                    <button
                      key={qr.sensor_id}
                      onClick={() => {
                        setInspectedId(qr.sensor_id);
                        setQuickSearch('');
                      }}
                      className="w-full text-left px-3 py-2 hover:bg-slate-800 flex items-center justify-between gap-2"
                    >
                      <span className="truncate text-slate-200">{qr.display_label}</span>
                      <span className="text-cyan-300 shrink-0">
                        {qr.value != null ? `${qr.value} ${qr.unit}` : 'N/A'}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>

          {/* Right Controls: Unit Converters, Alerts, Masked Snapshot */}
          <div className="flex items-center gap-2 flex-wrap text-xs font-mono">
            <select
              aria-label="Capacity Unit Mode"
              value={units.capacity}
              onChange={(e) =>
                setUnits((u) => ({ ...u, capacity: e.target.value as CapacityUnitMode }))
              }
              className="bg-slate-900 border border-slate-700 rounded px-2 py-1 text-slate-200"
            >
              <option value="binary">GiB / MiB (2¹⁰)</option>
              <option value="decimal">GB / MB (10³)</option>
              <option value="dual">Dual GiB + GB</option>
            </select>

            <select
              aria-label="Temperature Unit Mode"
              value={units.temperature}
              onChange={(e) =>
                setUnits((u) => ({ ...u, temperature: e.target.value as TempUnitMode }))
              }
              className="bg-slate-900 border border-slate-700 rounded px-2 py-1 text-slate-200"
            >
              <option value="C">°C (Celsius)</option>
              <option value="F">°F (Fahrenheit)</option>
              <option value="K">K (Kelvin)</option>
            </select>

            <button
              onClick={() => setAlertsOpen(true)}
              className={`px-2.5 py-1 rounded border flex items-center gap-1.5 ${
                activeAlertsCount > 0
                  ? 'border-amber-500/60 bg-amber-500/20 text-amber-200'
                  : 'border-slate-700 bg-slate-800/70 text-slate-300 hover:bg-slate-800'
              }`}
            >
              <Bell className="w-3.5 h-3.5" />
              Alerts ({activeAlertsCount})
            </button>

            <a
              href="/api/export/snapshot?mask_serials=true"
              download="dell_g15_snapshot_masked.json"
              title="Export hardware & telemetry snapshot (serials masked)"
              className="px-2.5 py-1 rounded border border-slate-700 bg-slate-800/70 hover:bg-slate-800 text-slate-300 flex items-center gap-1"
            >
              <Download className="w-3.5 h-3.5" /> Snapshot
            </a>
          </div>
        </header>

        {/* Page Body */}
        <main className="flex-1 p-4 overflow-x-hidden">
          {!frame ? (
            <div className="h-64 flex items-center justify-center text-sm font-mono text-slate-400">
              Initializing hardware discovery & live WebSocket telemetry stream...
            </div>
          ) : (
            <>
              {activePage === 'overview' && (
                <OverviewPage
                  frame={frame}
                  sensorsByMetric={sensorsByMetric}
                  units={units}
                  favourites={favourites}
                  onToggleFavourite={toggleFavourite}
                  onInspect={setInspectedId}
                  onNavigate={setActivePage}
                  getSeries={getSeries}
                />
              )}
              {activePage === 'cpu' && (
                <CpuPage
                  cpuData={frame.subsystems?.cpu}
                  sensorsByMetric={sensorsByMetric}
                  units={units}
                  onInspect={setInspectedId}
                  getSeries={getSeries}
                />
              )}
              {activePage === 'nvidia_gpu' && (
                <NvidiaGpuPage
                  nvData={frame.subsystems?.nvidia_gpu}
                  sensorsByMetric={sensorsByMetric}
                  units={units}
                  onInspect={setInspectedId}
                  getSeries={getSeries}
                />
              )}
              {activePage === 'intel_igpu' && (
                <IntelIgpuPage
                  igpuData={frame.subsystems?.intel_igpu}
                  sensorsByMetric={sensorsByMetric}
                  units={units}
                  onInspect={setInspectedId}
                  getSeries={getSeries}
                />
              )}
              {activePage === 'ram' && (
                <RamPage
                  memData={frame.subsystems?.memory}
                  sensorsByMetric={sensorsByMetric}
                  units={units}
                  onInspect={setInspectedId}
                  getSeries={getSeries}
                />
              )}
              {activePage === 'storage' && (
                <StoragePage
                  storageData={frame.subsystems?.storage}
                  sensorsByMetric={sensorsByMetric}
                  units={units}
                  onInspect={setInspectedId}
                  getSeries={getSeries}
                />
              )}
              {activePage === 'thermal' && (
                <ThermalPage
                  tfData={frame.subsystems?.thermal_fans}
                  allSensors={sensors}
                  units={units}
                  onInspect={setInspectedId}
                  getSeries={getSeries}
                />
              )}
              {activePage === 'fans' && (
                <FansPage
                  tfData={frame.subsystems?.thermal_fans}
                  onInspect={setInspectedId}
                  getSeries={getSeries}
                />
              )}
              {activePage === 'battery' && (
                <BatteryPage
                  batData={frame.subsystems?.battery_power}
                  sensorsByMetric={sensorsByMetric}
                  units={units}
                  onInspect={setInspectedId}
                />
              )}
              {activePage === 'motherboard' && (
                <MotherboardPage mbData={frame.subsystems?.motherboard} />
              )}
              {activePage === 'network' && (
                <NetworkPage
                  netData={frame.subsystems?.network}
                  units={units}
                  onInspect={setInspectedId}
                  getSeries={getSeries}
                />
              )}
              {activePage === 'pcie_usb' && (
                <PcieUsbPage periphData={frame.subsystems?.peripherals} />
              )}
              {activePage === 'processes' && (
                <ProcessesPage procData={frame.subsystems?.processes} units={units} />
              )}
              {activePage === 'inventory' && (
                <InventoryPage
                  components={components}
                  periphData={frame.subsystems?.peripherals}
                />
              )}
              {activePage === 'diagnostics' && (
                <DiagnosticsPage diagData={frame.subsystems?.diagnostics} />
              )}
              {activePage === 'history' && <HistoryPage sensors={sensors} />}
              {activePage === 'sensors' && (
                <SensorDiscoveryPage
                  sensors={sensors}
                  coverage={frame.coverage}
                  onInspect={setInspectedId}
                />
              )}
              {activePage === 'health' && (
                <CollectorHealthPage
                  collectors={frame.collectors}
                  diagData={frame.subsystems?.diagnostics}
                  sensors={sensors}
                  units={units}
                  onRefresh={refreshRegistryAndAlerts}
                />
              )}
            </>
          )}
        </main>
      </div>

      {/* Universal Sensor Provenance & Historical Chart Drawer */}
      <SensorDetailDrawer
        sensor={inspectedSensor}
        isFavourite={inspectedSensor ? favourites.includes(inspectedSensor.metric_id) : false}
        onToggleFavourite={toggleFavourite}
        onClose={() => setInspectedId(null)}
      />

      {/* Alert Engine & Custom Threshold Rules Drawer */}
      <AlertsDrawer
        open={alertsOpen}
        alerts={allAlerts}
        rules={alertRules}
        sensors={sensors}
        onRefresh={refreshRegistryAndAlerts}
        onClose={() => setAlertsOpen(false)}
      />
    </div>
  );
};
