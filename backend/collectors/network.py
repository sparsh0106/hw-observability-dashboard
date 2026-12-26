"""Physical & Virtual Network Telemetry Collector (Wi-Fi 6 RF, GbE, Virtual NICs — Section 14)."""
from __future__ import annotations

import glob
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

from ..identity import build_stable_sensor_id, utc_now_iso
from ..models import (
    ComponentCategory,
    ComponentDescriptor,
    MeasurementKind,
    MetricReading,
    QualityStatus,
)
from ..registry import SensorRegistry
from .base import BaseCollector, read_sysfs_int, read_sysfs_str, run_readonly_command


def _freq_mhz_to_wifi_band_and_channel(freq_mhz: Optional[float]) -> Tuple[Optional[str], Optional[int]]:
    if freq_mhz is None:
        return None, None
    f = int(round(freq_mhz))
    if f == 2484:
        return "2.4 GHz", 14
    if 2412 <= f <= 2472:
        return "2.4 GHz", (f - 2407) // 5
    if 5170 <= f <= 5895:
        return "5 GHz", (f - 5000) // 5
    if 5955 <= f <= 7115:
        return "6 GHz", (f - 5950) // 5
    return None, None


class NetworkCollector(BaseCollector):
    name = "network"
    default_timeout_sec = 5.0

    def __init__(self, registry: SensorRegistry, poll_interval_ms: int = 1000) -> None:
        super().__init__(poll_interval_ms=poll_interval_ms)
        self._registry = registry
        self._prev_counters: Dict[str, Tuple[Dict[str, int], float]] = {}
        self._last_ethtool_mono = 0.0
        self._ethtool_cache: Dict[str, Dict[str, Any]] = {}

    async def _poll_wifi_link(self, iface: str) -> Dict[str, Any]:
        """Collect Wi-Fi link & RF telemetry via 'iw dev <iface> link' (no secrets ever accessed)."""
        rc, out, _, _ = await run_readonly_command(["iw", "dev", iface, "link"], timeout_sec=2.0)
        if rc != 0 or not out.strip():
            return {"connected": False}
        txt = out.strip()
        if "Not connected" in txt:
            return {"connected": False}

        info: Dict[str, Any] = {"connected": True}
        first = txt.splitlines()[0]
        m_bssid = re.search(r"Connected to ([0-9a-fA-F:]{17})", first)
        if m_bssid:
            info["bssid"] = m_bssid.group(1)

        for line in txt.splitlines()[1:]:
            s = line.strip()
            if s.startswith("SSID:"):
                info["ssid"] = s.split("SSID:", 1)[1].strip()
            elif s.startswith("freq:"):
                try:
                    freq = float(s.split("freq:", 1)[1].strip().split()[0])
                    info["frequency_mhz"] = freq
                    band, chan = _freq_mhz_to_wifi_band_and_channel(freq)
                    info["band"] = band
                    info["channel"] = chan
                except ValueError:
                    pass
            elif s.startswith("signal:"):
                m_sig = re.search(r"(-?\d+)\s*dBm", s)
                if m_sig:
                    rssi = int(m_sig.group(1))
                    info["rssi_dbm"] = rssi
                    # Standard IEEE 802.11 linear dBm -> quality % mapping (-100 dBm = 0%, -50 dBm = 100%)
                    info["derived_signal_quality_pct"] = max(0, min(100, 2 * (rssi + 100)))
            elif s.startswith("rx bitrate:"):
                raw_br = s.split("rx bitrate:", 1)[1].strip()
                info["rx_rate_detail"] = raw_br
                m_r = re.match(r"([0-9.]+)\s*MBit/s", raw_br)
                if m_r:
                    info["rx_bitrate_mbps"] = float(m_r.group(1))
            elif s.startswith("tx bitrate:"):
                raw_br = s.split("tx bitrate:", 1)[1].strip()
                info["tx_rate_detail"] = raw_br
                m_t = re.match(r"([0-9.]+)\s*MBit/s", raw_br)
                if m_t:
                    info["tx_bitrate_mbps"] = float(m_t.group(1))

        # Check /proc/net/wireless for noise floor if driver exposes it
        w_txt, _ = read_sysfs_str("/proc/net/wireless")
        if w_txt:
            for ln in w_txt.splitlines():
                if ln.strip().startswith(f"{iface}:"):
                    parts = ln.split()
                    if len(parts) >= 5:
                        try:
                            noise_v = int(float(parts[4].rstrip(".")))
                            # iwlwifi reports -256 when noise floor measurement is unsupported/idle
                            info["noise_dbm"] = noise_v if noise_v > -200 else None
                        except ValueError:
                            pass
        return info

    async def _poll_ethernet_details(self, iface: str) -> Dict[str, Any]:
        rc, out, _, _ = await run_readonly_command(["ethtool", iface], timeout_sec=2.0)
        if rc != 0 or not out:
            return {}
        res: Dict[str, Any] = {}
        for line in out.splitlines():
            s = line.strip()
            if s.startswith("Speed:"):
                v = s.split("Speed:", 1)[1].strip()
                res["negotiated_speed"] = None if "Unknown" in v else v
            elif s.startswith("Duplex:"):
                v = s.split("Duplex:", 1)[1].strip()
                res["duplex"] = None if "Unknown" in v else v
            elif s.startswith("Auto-negotiation:"):
                res["autoneg"] = s.split(":", 1)[1].strip()
            elif s.startswith("Link detected:"):
                res["link_detected"] = s.split(":", 1)[1].strip().lower() == "yes"
        return res

    async def collect(self) -> Tuple[List[ComponentDescriptor], List[MetricReading]]:
        now_iso = utc_now_iso()
        now_mono = time.monotonic()
        comps: List[ComponentDescriptor] = []
        readings: List[MetricReading] = []
        interfaces_payload: List[Dict[str, Any]] = []

        refresh_eth = (now_mono - self._last_ethtool_mono) >= 10.0
        if refresh_eth:
            self._last_ethtool_mono = now_mono

        total_rx_bps = 0.0
        total_tx_bps = 0.0
        has_phys_rate = False

        for net_dir in sorted(glob.glob("/sys/class/net/*")):
            iface = os.path.basename(net_dir)
            operstate, _ = read_sysfs_str(f"{net_dir}/operstate")
            carrier_v, _ = read_sysfs_int(f"{net_dir}/carrier")
            mtu_v, _ = read_sysfs_int(f"{net_dir}/mtu")
            speed_v, _ = read_sysfs_int(f"{net_dir}/speed")
            duplex_s, _ = read_sysfs_str(f"{net_dir}/duplex")
            mac_s, _ = read_sysfs_str(f"{net_dir}/address")

            has_dev = os.path.exists(f"{net_dir}/device")
            is_wifi = os.path.exists(f"{net_dir}/wireless") or os.path.exists(f"{net_dir}/phy80211")
            is_loopback = iface == "lo"
            is_virtual = (not has_dev) and (not is_loopback)

            driver: Optional[str] = None
            pci_bdf: Optional[str] = None
            pci_id: Optional[str] = None
            if has_dev:
                dev_real = os.path.realpath(f"{net_dir}/device")
                pci_bdf = os.path.basename(dev_real)
                drv_link = f"{net_dir}/device/driver"
                if os.path.exists(drv_link):
                    driver = os.path.basename(os.path.realpath(drv_link))
                ven, _ = read_sysfs_str(f"{net_dir}/device/vendor")
                did, _ = read_sysfs_str(f"{net_dir}/device/device")
                if ven and did:
                    pci_id = f"{ven[2:]}:{did[2:]}"
            elif iface.startswith("docker"):
                driver = "bridge (Docker)"
            elif iface.startswith("tailscale"):
                driver = "tun (Tailscale)"
            elif iface.startswith("veth"):
                driver = "veth"

            if is_wifi:
                kind_label = "Wi-Fi"
                friendly_name = (
                    f"Intel Wi-Fi 6 AX201 ({iface})" if pci_id == "8086:51f0" else f"Wi-Fi ({iface})"
                )
            elif has_dev:
                kind_label = "Ethernet"
                friendly_name = (
                    f"Realtek Killer E2600 Gigabit Ethernet ({iface})"
                    if pci_id == "10ec:2600"
                    else f"Ethernet ({iface})"
                )
            elif is_loopback:
                kind_label = "Loopback"
                friendly_name = "Loopback (lo)"
            else:
                kind_label = "Virtual"
                friendly_name = f"Virtual Interface ({iface})"

            # Read sysfs statistics counters
            stats_dir = f"{net_dir}/statistics"
            counters: Dict[str, int] = {}
            for cname in (
                "rx_bytes",
                "tx_bytes",
                "rx_packets",
                "tx_packets",
                "rx_errors",
                "tx_errors",
                "rx_dropped",
                "tx_dropped",
            ):
                cv, _ = read_sysfs_int(f"{stats_dir}/{cname}")
                counters[cname] = cv if cv is not None else 0

            rx_bps: Optional[float] = None
            tx_bps: Optional[float] = None
            rx_pps: Optional[float] = None
            tx_pps: Optional[float] = None

            prev = self._prev_counters.get(iface)
            self._prev_counters[iface] = (counters, now_mono)
            if prev is not None:
                pc, pt = prev
                dt = now_mono - pt
                if dt > 0.05:
                    # Handle interface reset cleanly (never emit negative throughput)
                    if counters["rx_bytes"] >= pc["rx_bytes"]:
                        rx_bps = round((counters["rx_bytes"] - pc["rx_bytes"]) / dt, 1)
                    if counters["tx_bytes"] >= pc["tx_bytes"]:
                        tx_bps = round((counters["tx_bytes"] - pc["tx_bytes"]) / dt, 1)
                    if counters["rx_packets"] >= pc["rx_packets"]:
                        rx_pps = round((counters["rx_packets"] - pc["rx_packets"]) / dt, 1)
                    if counters["tx_packets"] >= pc["tx_packets"]:
                        tx_pps = round((counters["tx_packets"] - pc["tx_packets"]) / dt, 1)

            if not is_loopback and not is_virtual:
                if rx_bps is not None:
                    total_rx_bps += rx_bps
                    has_phys_rate = True
                if tx_bps is not None:
                    total_tx_bps += tx_bps
                    has_phys_rate = True

            wifi_info: Optional[Dict[str, Any]] = None
            eth_info: Optional[Dict[str, Any]] = None
            if is_wifi:
                wifi_info = await self._poll_wifi_link(iface)
                # Cross-link iwlwifi_1 chip thermal reading if available
                wifi_temp_m = self._registry.get_metric("thermal.iwlwifi_1.temp1")
                if wifi_temp_m and wifi_temp_m.value is not None:
                    wifi_info["chip_temperature_c"] = wifi_temp_m.value
            elif has_dev:
                if refresh_eth or iface not in self._ethtool_cache:
                    self._ethtool_cache[iface] = await self._poll_ethernet_details(iface)
                eth_info = self._ethtool_cache.get(iface, {})

            valid_link_speed_mbps = speed_v if (speed_v is not None and speed_v > 0) else None

            comp_id = f"net-{iface}"
            comps.append(
                ComponentDescriptor(
                    component_id=comp_id,
                    category=ComponentCategory.NETWORK,
                    name=friendly_name,
                    driver=driver,
                    bus_address=pci_bdf,
                    device_path=os.path.realpath(net_dir),
                    hardware_ids={"pci_id": pci_id or "", "mac_address": mac_s or ""},
                    discovered_at_utc=now_iso,
                    updated_at_utc=now_iso,
                    metadata={
                        "interface": iface,
                        "kind": kind_label,
                        "is_virtual": is_virtual,
                        "mtu": mtu_v,
                    },
                )
            )

            if not is_loopback:
                anchor_hw = f"pci:{pci_bdf}:{iface}" if pci_bdf else f"net:{iface}"
                for m_suf, r_lbl, d_lbl, val, unit, mkind in (
                    ("rx_bytes_per_sec", "rx_bytes_delta/dt", f"{iface} Download Throughput", rx_bps, "B/s", MeasurementKind.DERIVED),
                    ("tx_bytes_per_sec", "tx_bytes_delta/dt", f"{iface} Upload Throughput", tx_bps, "B/s", MeasurementKind.DERIVED),
                    ("rx_bytes_total", "rx_bytes", f"{iface} Total Received Bytes", counters["rx_bytes"], "B", MeasurementKind.CUMULATIVE),
                    ("tx_bytes_total", "tx_bytes", f"{iface} Total Transmitted Bytes", counters["tx_bytes"], "B", MeasurementKind.CUMULATIVE),
                    ("rx_errors_total", "rx_errors", f"{iface} RX Errors", counters["rx_errors"], "errors", MeasurementKind.CUMULATIVE),
                    ("tx_errors_total", "tx_errors", f"{iface} TX Errors", counters["tx_errors"], "errors", MeasurementKind.CUMULATIVE),
                    ("rx_dropped_total", "rx_dropped", f"{iface} RX Dropped Packets", counters["rx_dropped"], "packets", MeasurementKind.CUMULATIVE),
                    ("tx_dropped_total", "tx_dropped", f"{iface} TX Dropped Packets", counters["tx_dropped"], "packets", MeasurementKind.CUMULATIVE),
                ):
                    sid, _ = build_stable_sensor_id("net", net_dir, driver or kind_label, m_suf, explicit_hw_id=anchor_hw)
                    readings.append(
                        MetricReading(
                            metric_id=f"network.{iface}.{m_suf}",
                            sensor_id=sid,
                            component_id=comp_id,
                            category=ComponentCategory.NETWORK,
                            raw_label=r_lbl,
                            display_label=d_lbl,
                            hardware_id=pci_bdf or iface,
                            raw_value=val,
                            value=val,
                            unit=unit,
                            measurement_kind=mkind,
                            quality=QualityStatus.DERIVED if mkind == MeasurementKind.DERIVED else QualityStatus.VALIDATED,
                            timestamp_utc=now_iso,
                            source="sysfs_net",
                            source_path=f"{stats_dir}",
                            driver=driver,
                            collector_name=self.name,
                            poll_interval_ms=self.poll_interval_ms,
                        )
                    )

                if wifi_info and wifi_info.get("connected"):
                    for wm_suf, w_key, w_lbl, w_unit, w_kind in (
                        ("rssi_dbm", "rssi_dbm", f"{iface} Wi-Fi Signal RSSI", "dBm", MeasurementKind.DIRECT),
                        ("signal_quality_pct", "derived_signal_quality_pct", f"{iface} Wi-Fi Derived Signal Quality", "%", MeasurementKind.DERIVED),
                        ("rx_bitrate_mbps", "rx_bitrate_mbps", f"{iface} Wi-Fi PHY RX Bitrate", "Mbps", MeasurementKind.DIRECT),
                        ("tx_bitrate_mbps", "tx_bitrate_mbps", f"{iface} Wi-Fi PHY TX Bitrate", "Mbps", MeasurementKind.DIRECT),
                        ("frequency_mhz", "frequency_mhz", f"{iface} Wi-Fi Carrier Frequency", "MHz", MeasurementKind.DIRECT),
                    ):
                        wv = wifi_info.get(w_key)
                        if wv is not None:
                            sid, _ = build_stable_sensor_id("iw", net_dir, driver or "iwlwifi", wm_suf, explicit_hw_id=anchor_hw)
                            readings.append(
                                MetricReading(
                                    metric_id=f"network.{iface}.wifi.{wm_suf}",
                                    sensor_id=sid,
                                    component_id=comp_id,
                                    category=ComponentCategory.NETWORK,
                                    raw_label=f"iw:{w_key}",
                                    display_label=w_lbl,
                                    hardware_id=pci_bdf or iface,
                                    raw_value=wv,
                                    value=wv,
                                    unit=w_unit,
                                    measurement_kind=w_kind,
                                    quality=QualityStatus.DERIVED if w_kind == MeasurementKind.DERIVED else QualityStatus.VALIDATED,
                                    timestamp_utc=now_iso,
                                    source="iw",
                                    source_path=f"iw dev {iface} link",
                                    driver=driver,
                                    collector_name=self.name,
                                    poll_interval_ms=self.poll_interval_ms,
                                )
                            )

            interfaces_payload.append(
                {
                    "interface": iface,
                    "friendly_name": friendly_name,
                    "kind": kind_label,
                    "is_virtual": is_virtual,
                    "is_loopback": is_loopback,
                    "driver": driver,
                    "pci_bdf": pci_bdf,
                    "pci_id": pci_id,
                    "mac_address": mac_s,
                    "operstate": operstate,
                    "carrier": carrier_v == 1 if carrier_v is not None else None,
                    "mtu": mtu_v,
                    "link_speed_mbps": valid_link_speed_mbps,
                    "duplex": duplex_s if (duplex_s and "unknown" not in duplex_s.lower()) else None,
                    "rx_bytes_per_sec": rx_bps,
                    "tx_bytes_per_sec": tx_bps,
                    "rx_packets_per_sec": rx_pps,
                    "tx_packets_per_sec": tx_pps,
                    "counters": counters,
                    "wifi": wifi_info,
                    "ethernet": eth_info,
                }
            )

        # Combined physical throughput metric for Overview
        readings.append(
            MetricReading(
                metric_id="network.physical.rx_bytes_per_sec",
                sensor_id="derived::network::physical_total_rx_bps",
                component_id="net-wlp0s20f3",
                category=ComponentCategory.NETWORK,
                raw_label="sum(physical_rx_bps)",
                display_label="Physical Network Total Download Throughput",
                raw_value=round(total_rx_bps, 1) if has_phys_rate else None,
                value=round(total_rx_bps, 1) if has_phys_rate else None,
                unit="B/s",
                measurement_kind=MeasurementKind.DERIVED,
                quality=QualityStatus.DERIVED,
                timestamp_utc=now_iso,
                source="sysfs_net",
                source_path="/sys/class/net",
                collector_name=self.name,
                poll_interval_ms=self.poll_interval_ms,
            )
        )
        readings.append(
            MetricReading(
                metric_id="network.physical.tx_bytes_per_sec",
                sensor_id="derived::network::physical_total_tx_bps",
                component_id="net-wlp0s20f3",
                category=ComponentCategory.NETWORK,
                raw_label="sum(physical_tx_bps)",
                display_label="Physical Network Total Upload Throughput",
                raw_value=round(total_tx_bps, 1) if has_phys_rate else None,
                value=round(total_tx_bps, 1) if has_phys_rate else None,
                unit="B/s",
                measurement_kind=MeasurementKind.DERIVED,
                quality=QualityStatus.DERIVED,
                timestamp_utc=now_iso,
                source="sysfs_net",
                source_path="/sys/class/net",
                collector_name=self.name,
                poll_interval_ms=self.poll_interval_ms,
            )
        )

        self._registry.set_subsystem_payload(
            "network",
            {
                "timestamp_utc": now_iso,
                "physical_rx_bytes_per_sec": round(total_rx_bps, 1) if has_phys_rate else None,
                "physical_tx_bytes_per_sec": round(total_tx_bps, 1) if has_phys_rate else None,
                "interfaces": interfaces_payload,
            },
        )

        return comps, readings
