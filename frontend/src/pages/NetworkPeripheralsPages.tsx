import React, { useState } from 'react';
import { Network, Usb, Wifi } from 'lucide-react';
import { LiveSeriesPoint } from '../hooks/useTelemetry';
import { UnitPreferences } from '../types';
import {
  formatBytes,
  formatNum,
  formatPct,
  formatTemp,
  formatThroughputBps,
} from '../utils/format';
import { EChartBox } from '../components/EChartBox';

interface NetworkPageProps {
  netData: Record<string, any>;
  units: UnitPreferences;
  onInspect: (id: string) => void;
  getSeries: (key: string) => LiveSeriesPoint[];
}

export const NetworkPage: React.FC<NetworkPageProps> = ({
  netData,
  units,
  onInspect,
  getSeries,
}) => {
  const ifaces: any[] = (netData?.interfaces || []).filter((i: any) => !i.is_loopback);
  const [selectedIface, setSelectedIface] = useState<string>('wlp0s20f3');

  const activeNic = ifaces.find((i) => i.interface === selectedIface) || ifaces[0];
  const wifiNic = ifaces.find((i) => i.kind === 'Wi-Fi');

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-base font-semibold text-slate-100 flex items-center gap-2">
            <Network className="w-4 h-4 text-cyan-400" />
            Physical & Virtual Network Telemetry ({ifaces.length} Interfaces)
          </h1>
          <p className="text-xs text-slate-400">
            Combined Physical RX: {formatThroughputBps(netData?.physical_rx_bytes_per_sec)} · TX:{' '}
            {formatThroughputBps(netData?.physical_tx_bytes_per_sec)}
          </p>
        </div>

        <div className="flex gap-1.5 flex-wrap">
          {ifaces.map((nic) => (
            <button
              key={nic.interface}
              onClick={() => setSelectedIface(nic.interface)}
              className={`px-2.5 py-1 rounded text-xs font-mono border ${
                activeNic?.interface === nic.interface
                  ? 'border-cyan-500/50 bg-cyan-500/15 text-cyan-300'
                  : 'border-slate-800 bg-[#0e1522] text-slate-400 hover:text-slate-200'
              }`}
            >
              {nic.interface} ({nic.operstate})
            </button>
          ))}
        </div>
      </div>

      {/* Wi-Fi 6 AX201 Dedicated RF Link Card */}
      {wifiNic && wifiNic.wifi && (
        <div className="bg-[#0e1522] border border-cyan-500/30 rounded-lg p-3.5 space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Wifi className="w-4 h-4 text-cyan-400" />
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-100">
                {wifiNic.friendly_name} — Live IEEE 802.11 RF Telemetry
              </span>
            </div>
            <span className="text-xs font-mono text-emerald-300">
              {wifiNic.wifi.connected ? `Connected: ${wifiNic.wifi.ssid}` : 'Disconnected'}
            </span>
          </div>
          {wifiNic.wifi.connected && (
            <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-2.5 text-xs font-mono pt-1">
              <div
                onClick={() => onInspect(`network.${wifiNic.interface}.wifi.rssi_dbm`)}
                className="bg-slate-900/70 border border-slate-800 rounded p-2 cursor-pointer"
              >
                <div className="text-[10px] text-slate-500">Signal RSSI</div>
                <div className="text-cyan-300 font-semibold">{wifiNic.wifi.rssi_dbm} dBm</div>
              </div>
              <div className="bg-slate-900/70 border border-slate-800 rounded p-2">
                <div className="text-[10px] text-slate-500">Derived Quality</div>
                <div className="text-emerald-300 font-semibold">
                  {formatPct(wifiNic.wifi.derived_signal_quality_pct, 0)}
                </div>
              </div>
              <div className="bg-slate-900/70 border border-slate-800 rounded p-2">
                <div className="text-[10px] text-slate-500">Band & Channel</div>
                <div className="text-slate-100 font-semibold">
                  {wifiNic.wifi.band} Ch {wifiNic.wifi.channel} ({wifiNic.wifi.frequency_mhz} MHz)
                </div>
              </div>
              <div className="bg-slate-900/70 border border-slate-800 rounded p-2 col-span-2">
                <div className="text-[10px] text-slate-500">PHY RX / TX Bitrate & MCS</div>
                <div className="text-slate-100 truncate" title={wifiNic.wifi.rx_rate_detail}>
                  RX {wifiNic.wifi.rx_bitrate_mbps} Mbps · TX {wifiNic.wifi.tx_bitrate_mbps} Mbps
                </div>
              </div>
              <div className="bg-slate-900/70 border border-slate-800 rounded p-2">
                <div className="text-[10px] text-slate-500">AX201 Die Temp</div>
                <div className="text-rose-300 font-semibold">
                  {formatTemp(wifiNic.wifi.chip_temperature_c, units.temperature)}
                </div>
              </div>
              <div className="bg-slate-900/70 border border-slate-800 rounded p-2">
                <div className="text-[10px] text-slate-500">Noise Floor</div>
                <div className="text-slate-400">
                  {wifiNic.wifi.noise_dbm != null ? `${wifiNic.wifi.noise_dbm} dBm` : 'Unexposed'}
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Independent Download & Upload Charts for Selected Interface */}
      {activeNic && (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
          <EChartBox
            title={`${activeNic.interface} — Download (RX) Throughput`}
            subtitle={activeNic.friendly_name}
            unit="KiB/s"
            minY={0}
            series={[
              {
                name: `${activeNic.interface} RX`,
                color: '#34d399',
                area: true,
                data: getSeries(`net.${activeNic.interface}.rx`).map((p) => ({
                  ts: p.ts,
                  val: Math.round((p.val / 1024) * 10) / 10,
                })),
              },
            ]}
          />
          <EChartBox
            title={`${activeNic.interface} — Upload (TX) Throughput`}
            subtitle={`Driver: ${activeNic.driver || 'virtual'}`}
            unit="KiB/s"
            minY={0}
            series={[
              {
                name: `${activeNic.interface} TX`,
                color: '#38bdf8',
                area: true,
                data: getSeries(`net.${activeNic.interface}.tx`).map((p) => ({
                  ts: p.ts,
                  val: Math.round((p.val / 1024) * 10) / 10,
                })),
              },
            ]}
          />
        </div>
      )}

      {/* All Interfaces Table */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          All Network Interfaces & Cumulative Counters
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
              <tr>
                <th className="py-1.5 pr-3">Interface</th>
                <th className="py-1.5 pr-3">Type / Driver</th>
                <th className="py-1.5 pr-3">State / Carrier</th>
                <th className="py-1.5 pr-3">MTU / Speed</th>
                <th className="py-1.5 pr-3">Live RX</th>
                <th className="py-1.5 pr-3">Live TX</th>
                <th className="py-1.5 pr-3">Total RX / TX</th>
                <th className="py-1.5">Errors / Drops</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {ifaces.map((nic) => (
                <tr
                  key={nic.interface}
                  onClick={() => setSelectedIface(nic.interface)}
                  className="cursor-pointer hover:bg-slate-800/40"
                >
                  <td className="py-1.5 pr-3 text-cyan-300 font-semibold">{nic.interface}</td>
                  <td className="py-1.5 pr-3 text-slate-300">
                    {nic.kind} ({nic.driver || '—'})
                  </td>
                  <td className="py-1.5 pr-3">
                    <span
                      className={
                        nic.carrier ? 'text-emerald-400' : 'text-slate-500'
                      }
                    >
                      {nic.operstate} / {nic.carrier ? 'carrier' : 'no-carrier'}
                    </span>
                  </td>
                  <td className="py-1.5 pr-3 text-slate-400">
                    {nic.mtu} / {nic.link_speed_mbps ? `${nic.link_speed_mbps} Mbps` : '—'}
                  </td>
                  <td className="py-1.5 pr-3 tabular-nums text-emerald-300">
                    {formatThroughputBps(nic.rx_bytes_per_sec)}
                  </td>
                  <td className="py-1.5 pr-3 tabular-nums text-cyan-300">
                    {formatThroughputBps(nic.tx_bytes_per_sec)}
                  </td>
                  <td className="py-1.5 pr-3 tabular-nums text-slate-300">
                    {formatBytes(nic.counters?.rx_bytes, units.capacity)} /{' '}
                    {formatBytes(nic.counters?.tx_bytes, units.capacity)}
                  </td>
                  <td className="py-1.5 tabular-nums text-slate-400">
                    {(nic.counters?.rx_errors || 0) + (nic.counters?.tx_errors || 0)} err /{' '}
                    {(nic.counters?.rx_dropped || 0) + (nic.counters?.tx_dropped || 0)} drop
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

interface PcieUsbPageProps {
  periphData: Record<string, any>;
}

export const PcieUsbPage: React.FC<PcieUsbPageProps> = ({ periphData }) => {
  const [search, setSearch] = useState('');
  const pci: any[] = periphData?.pci_devices || [];
  const usb: any[] = periphData?.usb_devices || [];
  const tb: any[] = periphData?.thunderbolt_devices || [];
  const hotplug: any[] = periphData?.hotplug_events || [];

  const q = search.toLowerCase();
  const filteredPci = pci.filter(
    (d) =>
      !q ||
      d.bdf.toLowerCase().includes(q) ||
      (d.description || '').toLowerCase().includes(q) ||
      (d.kernel_driver_in_use || '').toLowerCase().includes(q) ||
      (d.class_name || '').toLowerCase().includes(q)
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-base font-semibold text-slate-100 flex items-center gap-2">
            <Usb className="w-4 h-4 text-cyan-400" />
            PCIe Root Complex, USB Topology, Thunderbolt 4 & Hot-Plug Monitor
          </h1>
          <p className="text-xs text-slate-400">
            pyudev Netlink Hot-Plug Watcher:{' '}
            <span className="text-emerald-400 font-mono">
              {periphData?.udev_hotplug_monitoring_active ? 'ACTIVE' : 'POLLING'}
            </span>{' '}
            · Bound driver in use is distinguished from candidate kernel modules.
          </p>
        </div>
        <input
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filter PCI BDF, device, driver..."
          className="bg-slate-900 border border-slate-700 rounded px-3 py-1.5 text-xs font-mono text-slate-200 w-64"
        />
      </div>

      {/* USB & Thunderbolt Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-3">
        <div className="lg:col-span-2 bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Connected USB Buses & Peripherals ({usb.length})
          </h2>
          <div className="overflow-x-auto">
            <table className="w-full text-xs font-mono text-left">
              <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
                <tr>
                  <th className="py-1.5 pr-3">Port</th>
                  <th className="py-1.5 pr-3">VID:PID</th>
                  <th className="py-1.5 pr-3">Device Name</th>
                  <th className="py-1.5 pr-3">Driver</th>
                  <th className="py-1.5 pr-3">Speed</th>
                  <th className="py-1.5">Max Power</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {usb.map((u) => (
                  <tr key={u.usb_port}>
                    <td className="py-1.5 pr-3 text-cyan-300">{u.usb_port}</td>
                    <td className="py-1.5 pr-3 text-slate-400">{u.usb_id}</td>
                    <td className="py-1.5 pr-3 text-slate-100">{u.database_name || u.product}</td>
                    <td className="py-1.5 pr-3 text-emerald-300">{u.driver || '—'}</td>
                    <td className="py-1.5 pr-3 tabular-nums">
                      {u.speed_mbps ? `${formatNum(u.speed_mbps, 'Mbps', 0)}` : '—'}
                    </td>
                    <td className="py-1.5 text-slate-400">{u.max_power || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-3">
          <div>
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
              Thunderbolt 4 / USB4 Controller ({tb.length})
            </h2>
            <div className="space-y-1.5 mt-2 text-xs font-mono">
              {tb.map((t) => (
                <div key={t.id} className="bg-slate-900/70 border border-slate-800 rounded p-2">
                  <div className="text-cyan-300 font-semibold">
                    {t.id}: {t.vendor_name} {t.device_name}
                  </div>
                  <div className="text-slate-400 text-[11px]">
                    {t.generation || 'Domain'} · Security: {t.security_level || '—'}
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="border-t border-slate-800 pt-2.5">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Live udev Hot-Plug Events ({hotplug.length})
            </h3>
            {hotplug.length === 0 ? (
              <p className="text-[11px] font-mono text-slate-500 mt-1">
                Listening on netlink udev socket for USB/PCI/TB4/DRM hot-plug events...
              </p>
            ) : (
              <div className="max-h-36 overflow-y-auto space-y-1 mt-1.5 text-[11px] font-mono">
                {hotplug.map((ev, i) => (
                  <div key={i} className="bg-slate-900/80 border border-slate-800 rounded px-2 py-1">
                    <span className="text-amber-300 uppercase">{ev.action}</span> [{ev.subsystem}]{' '}
                    <span className="text-slate-200">{ev.model}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* PCIe Devices Table */}
      <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-2">
        <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-200">
          PCI / PCIe Functions, Live Negotiated Link Speeds & Bound Drivers ({filteredPci.length})
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-xs font-mono text-left">
            <thead className="text-[11px] text-slate-400 uppercase border-b border-slate-800">
              <tr>
                <th className="py-1.5 pr-3">BDF</th>
                <th className="py-1.5 pr-3">Class</th>
                <th className="py-1.5 pr-3">Device Description</th>
                <th className="py-1.5 pr-3">Bound Driver (Active)</th>
                <th className="py-1.5 pr-3">Candidate Modules</th>
                <th className="py-1.5 pr-3">Current PCIe Link</th>
                <th className="py-1.5">Max PCIe Capability</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60">
              {filteredPci.map((d) => (
                <tr key={d.bdf}>
                  <td className="py-1.5 pr-3 text-cyan-300">{d.bdf}</td>
                  <td className="py-1.5 pr-3 text-slate-400">{d.class_name}</td>
                  <td className="py-1.5 pr-3 text-slate-100 max-w-md truncate" title={d.description}>
                    {d.description}
                  </td>
                  <td className="py-1.5 pr-3 text-emerald-300 font-semibold">
                    {d.kernel_driver_in_use || '—'}
                  </td>
                  <td className="py-1.5 pr-3 text-slate-500">
                    {(d.available_kernel_modules || []).join(', ') || '—'}
                  </td>
                  <td className="py-1.5 pr-3 tabular-nums text-cyan-200">
                    {d.current_link_speed
                      ? `${d.current_link_speed}${d.current_link_width ? ` x${d.current_link_width}` : ''}`
                      : '—'}
                  </td>
                  <td className="py-1.5 tabular-nums text-slate-400">
                    {d.max_link_speed
                      ? `${d.max_link_speed}${d.max_link_width ? ` x${d.max_link_width}` : ''}`
                      : '—'}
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
