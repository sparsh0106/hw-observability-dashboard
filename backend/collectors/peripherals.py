"""PCIe, USB, Thunderbolt 4, Audio Codecs/PipeWire, Camera, Bluetooth, Input & Hot-Plug Collector (Sections 15 & 16)."""
from __future__ import annotations

import glob
import os
import re
import threading
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Tuple

from ..identity import utc_now_iso
from ..models import (
    ComponentCategory,
    ComponentDescriptor,
    MeasurementKind,
    MetricReading,
    QualityStatus,
)
from ..registry import SensorRegistry
from .base import BaseCollector, read_sysfs_int, read_sysfs_str, run_readonly_command

try:
    import pyudev  # type: ignore

    HAS_PYUDEV = True
except ImportError:
    pyudev = None  # type: ignore
    HAS_PYUDEV = False


class PeripheralsCollector(BaseCollector):
    name = "peripherals"
    default_timeout_sec = 8.0

    def __init__(self, registry: SensorRegistry, poll_interval_ms: int = 30000) -> None:
        super().__init__(poll_interval_ms=poll_interval_ms)
        self._registry = registry
        self._hotplug_events: Deque[Dict[str, Any]] = deque(maxlen=100)
        self._udev_observer: Any = None
        self._hotplug_dirty = False

    async def initialize(self) -> None:
        if HAS_PYUDEV:
            try:
                ctx = pyudev.Context()
                mon = pyudev.Monitor.from_netlink(ctx)
                for sub in ("usb", "pci", "thunderbolt", "block", "net", "drm", "sound", "video4linux", "bluetooth"):
                    try:
                        mon.filter_by(subsystem=sub)
                    except Exception:
                        pass

                def _on_udev_event(device: Any) -> None:
                    action = getattr(device, "action", None)
                    if action not in ("add", "remove", "bind", "unbind", "change"):
                        return
                    # Ignore noisy power_supply udev change ticks
                    if device.subsystem == "power_supply":
                        return
                    self._hotplug_events.appendleft(
                        {
                            "timestamp_utc": utc_now_iso(),
                            "action": action,
                            "subsystem": device.subsystem,
                            "sys_name": device.sys_name,
                            "device_path": device.device_path,
                            "driver": device.driver,
                            "model": device.properties.get("ID_MODEL_FROM_DATABASE")
                            or device.properties.get("ID_MODEL")
                            or device.sys_name,
                            "vendor": device.properties.get("ID_VENDOR_FROM_DATABASE")
                            or device.properties.get("ID_VENDOR"),
                        }
                    )
                    self._hotplug_dirty = True

                self._udev_observer = pyudev.MonitorObserver(
                    mon, callback=_on_udev_event, name="hwobs-udev-monitor"
                )
                self._udev_observer.daemon = True
                self._udev_observer.start()
            except Exception:
                self._udev_observer = None

    async def shutdown(self) -> None:
        if self._udev_observer is not None:
            try:
                self._udev_observer.stop()
            except Exception:
                pass
            self._udev_observer = None

    async def _collect_pci_devices(self) -> List[Dict[str, Any]]:
        """Combine lspci -vmm -nnk descriptions with live sysfs link speed/width & bound driver."""
        lspci_map: Dict[str, Dict[str, Any]] = {}
        rc, out, _, _ = await run_readonly_command(["lspci", "-D", "-nnk"], timeout_sec=3.0)
        if rc == 0 and out:
            cur_bdf: Optional[str] = None
            for line in out.splitlines():
                if not line.startswith("\t") and " " in line:
                    bdf = line.split(" ", 1)[0].strip()
                    rest = line.split(" ", 1)[1].strip()
                    # e.g. VGA compatible controller [0300]: Intel Corporation ... [8086:46a3] (rev 0c)
                    m_cls = re.match(r"^([^\[]+)\[([0-9a-fA-F]{4})\]:\s*(.+)$", rest)
                    cls_name = m_cls.group(1).strip() if m_cls else "PCI Device"
                    cls_id = m_cls.group(2) if m_cls else ""
                    desc = m_cls.group(3).strip() if m_cls else rest
                    m_ids = re.findall(r"\[([0-9a-fA-F]{4}:[0-9a-fA-F]{4})\]", desc)
                    pci_id = m_ids[-1].lower() if m_ids else ""
                    cur_bdf = bdf.lower()
                    lspci_map[cur_bdf] = {
                        "bdf": cur_bdf,
                        "class_name": cls_name,
                        "class_id": cls_id,
                        "description": desc,
                        "pci_id": pci_id,
                        "subsystem": None,
                        "kernel_driver_in_use": None,
                        "available_kernel_modules": [],
                    }
                elif cur_bdf and line.startswith("\t"):
                    s = line.strip()
                    if s.startswith("Subsystem:"):
                        lspci_map[cur_bdf]["subsystem"] = s.split("Subsystem:", 1)[1].strip()
                    elif s.startswith("Kernel driver in use:"):
                        lspci_map[cur_bdf]["kernel_driver_in_use"] = s.split(":", 1)[1].strip()
                    elif s.startswith("Kernel modules:"):
                        mods = [m.strip() for m in s.split(":", 1)[1].split(",") if m.strip()]
                        lspci_map[cur_bdf]["available_kernel_modules"] = mods

        pci_list: List[Dict[str, Any]] = []
        for pdir in sorted(glob.glob("/sys/bus/pci/devices/*")):
            bdf = os.path.basename(pdir).lower()
            meta = lspci_map.get(bdf, {"bdf": bdf})
            ven, _ = read_sysfs_str(f"{pdir}/vendor")
            did, _ = read_sysfs_str(f"{pdir}/device")
            drv_link = f"{pdir}/driver"
            sysfs_driver = (
                os.path.basename(os.path.realpath(drv_link))
                if os.path.exists(drv_link)
                else None
            )
            cur_spd, _ = read_sysfs_str(f"{pdir}/current_link_speed")
            max_spd, _ = read_sysfs_str(f"{pdir}/max_link_speed")
            cur_wid, _ = read_sysfs_str(f"{pdir}/current_link_width")
            max_wid, _ = read_sysfs_str(f"{pdir}/max_link_width")
            pwr_st, _ = read_sysfs_str(f"{pdir}/power/runtime_status")
            irq_v, _ = read_sysfs_int(f"{pdir}/irq")

            pci_list.append(
                {
                    "bdf": bdf,
                    "class_name": meta.get("class_name", "PCI Device"),
                    "description": meta.get("description", bdf),
                    "vendor_id": ven[2:] if ven else None,
                    "device_id": did[2:] if did else None,
                    "pci_id": meta.get("pci_id") or (f"{ven[2:]}:{did[2:]}" if ven and did else None),
                    "subsystem": meta.get("subsystem"),
                    "kernel_driver_in_use": sysfs_driver or meta.get("kernel_driver_in_use"),
                    "available_kernel_modules": meta.get("available_kernel_modules", []),
                    "current_link_speed": None if (not cur_spd or "Unknown" in cur_spd) else cur_spd,
                    "max_link_speed": None if (not max_spd or "Unknown" in max_spd) else max_spd,
                    "current_link_width": int(cur_wid) if (cur_wid and cur_wid.isdigit() and int(cur_wid) > 0) else None,
                    "max_link_width": int(max_wid) if (max_wid and max_wid.isdigit() and int(max_wid) > 0) else None,
                    "runtime_power_state": pwr_st,
                    "irq": irq_v,
                }
            )
        return pci_list

    async def _collect_usb_devices(self) -> List[Dict[str, Any]]:
        lsusb_names: Dict[str, str] = {}
        rc, out, _, _ = await run_readonly_command(["lsusb"], timeout_sec=2.5)
        if rc == 0 and out:
            for ln in out.splitlines():
                # Bus 003 Device 002: ID 04d9:a09f Holtek Semiconductor...
                m = re.match(r"Bus\s+(\d+)\s+Device\s+(\d+):\s+ID\s+([0-9a-fA-F:]{9})\s*(.*)", ln)
                if m:
                    key = f"{int(m.group(1))}:{int(m.group(2))}"
                    lsusb_names[key] = m.group(4).strip()

        usb_list: List[Dict[str, Any]] = []
        for udir in sorted(glob.glob("/sys/bus/usb/devices/*")):
            uname = os.path.basename(udir)
            if ":" in uname:
                # Skip interface sub-nodes (e.g. 3-1:1.0), keep physical USB devices & root hubs
                continue
            vid, _ = read_sysfs_str(f"{udir}/idVendor")
            pid, _ = read_sysfs_str(f"{udir}/idProduct")
            if not vid or not pid:
                continue
            busnum, _ = read_sysfs_int(f"{udir}/busnum")
            devnum, _ = read_sysfs_int(f"{udir}/devnum")
            mfg, _ = read_sysfs_str(f"{udir}/manufacturer")
            prod, _ = read_sysfs_str(f"{udir}/product")
            spd, _ = read_sysfs_str(f"{udir}/speed")
            ver, _ = read_sysfs_str(f"{udir}/version")
            maxpwr, _ = read_sysfs_str(f"{udir}/bMaxPower")
            drv_link = f"{udir}/driver"
            drv = os.path.basename(os.path.realpath(drv_link)) if os.path.exists(drv_link) else None

            db_desc = lsusb_names.get(f"{busnum}:{devnum}")
            usb_list.append(
                {
                    "usb_port": uname,
                    "bus": busnum,
                    "device": devnum,
                    "usb_id": f"{vid}:{pid}",
                    "vendor": mfg,
                    "product": prod or db_desc or f"USB {vid}:{pid}",
                    "database_name": db_desc,
                    "speed_mbps": float(spd) if (spd and spd.replace(".", "", 1).isdigit()) else None,
                    "usb_version": ver.strip() if ver else None,
                    "max_power": maxpwr,
                    "driver": drv,
                    "is_root_hub": uname.startswith("usb"),
                }
            )
        return usb_list

    def _collect_thunderbolt(self) -> List[Dict[str, Any]]:
        tb_list: List[Dict[str, Any]] = []
        for tdir in sorted(glob.glob("/sys/bus/thunderbolt/devices/*")):
            tname = os.path.basename(tdir)
            if ":" in tname:
                continue
            dn, _ = read_sysfs_str(f"{tdir}/device_name")
            vn, _ = read_sysfs_str(f"{tdir}/vendor_name")
            gen, _ = read_sysfs_int(f"{tdir}/generation")
            sec, _ = read_sysfs_str(f"{tdir}/security")
            auth, _ = read_sysfs_int(f"{tdir}/authorized")
            rx_spd, _ = read_sysfs_str(f"{tdir}/rx_speed")
            tx_spd, _ = read_sysfs_str(f"{tdir}/tx_speed")
            tb_list.append(
                {
                    "id": tname,
                    "vendor_name": vn,
                    "device_name": dn or ("Thunderbolt Domain" if "domain" in tname else tname),
                    "generation": f"Thunderbolt {gen} / USB4" if gen == 4 else (f"Gen {gen}" if gen else None),
                    "security_level": sec,
                    "authorized": auth == 1 if auth is not None else None,
                    "rx_speed": rx_spd,
                    "tx_speed": tx_spd,
                }
            )
        return tb_list

    async def _collect_audio_cameras_bt_input_displays(self) -> Dict[str, Any]:
        # 1. ALSA Sound Cards & Hardware Codecs
        alsa_cards: List[Dict[str, Any]] = []
        cards_txt, _ = read_sysfs_str("/proc/asound/cards")
        if cards_txt:
            lines = cards_txt.splitlines()
            for i in range(0, len(lines), 2):
                m = re.match(r"\s*(\d+)\s+\[([^\]]+)\]:\s+([^\s]+)\s+-\s+(.+)", lines[i])
                if m:
                    cidx = int(m.group(1))
                    detail = lines[i + 1].strip() if i + 1 < len(lines) else ""
                    codecs: List[Dict[str, str]] = []
                    for cf in sorted(glob.glob(f"/proc/asound/card{cidx}/codec#*")):
                        ctxt, _ = read_sysfs_str(cf)
                        if ctxt:
                            ckv: Dict[str, str] = {}
                            for cl in ctxt.splitlines()[:8]:
                                if ":" in cl:
                                    k, v = cl.split(":", 1)
                                    ckv[k.strip()] = v.strip()
                            codecs.append(
                                {
                                    "codec_name": ckv.get("Codec", os.path.basename(cf)),
                                    "vendor_id": ckv.get("Vendor Id", ""),
                                    "subsystem_id": ckv.get("Subsystem Id", ""),
                                }
                            )
                    alsa_cards.append(
                        {
                            "card_index": cidx,
                            "id": m.group(2).strip(),
                            "driver": m.group(3).strip(),
                            "name": m.group(4).strip(),
                            "detail": detail,
                            "codecs": codecs,
                        }
                    )

        # PipeWire Audio Sinks (Speakers/HDMI) & Sources (Microphones) via wpctl status
        sinks: List[Dict[str, Any]] = []
        sources: List[Dict[str, Any]] = []
        rc, wp_out, _, _ = await run_readonly_command(["wpctl", "status"], timeout_sec=2.0)
        if rc == 0 and wp_out:
            in_audio = False
            sec_mode: Optional[str] = None
            for ln in wp_out.splitlines():
                if ln.strip() == "Audio":
                    in_audio = True
                    continue
                if in_audio and ln and not ln.startswith(" ") and not ln.startswith("├") and not ln.startswith("│") and not ln.startswith("└"):
                    in_audio = False
                if not in_audio:
                    continue
                if "Sinks:" in ln:
                    sec_mode = "sinks"
                    continue
                elif "Sources:" in ln:
                    sec_mode = "sources"
                    continue
                elif any(h in ln for h in ("Devices:", "Filters:", "Streams:")):
                    sec_mode = None
                    continue

                if sec_mode in ("sinks", "sources"):
                    clean = re.sub(r"^[│├└─\s]+", "", ln).strip()
                    is_def = clean.startswith("*")
                    if is_def:
                        clean = clean[1:].strip()
                    m_ep = re.match(r"^(\d+)\.\s+(.+?)(?:\s+\[vol:\s*([^\]]+)\])?$", clean)
                    if m_ep:
                        vol_str = (m_ep.group(3) or "").strip()
                        item = {
                            "node_id": int(m_ep.group(1)),
                            "name": m_ep.group(2).strip(),
                            "is_default": is_def,
                            "volume_info": vol_str or None,
                            "muted": "MUTED" in vol_str,
                        }
                        if sec_mode == "sinks":
                            sinks.append(item)
                        else:
                            sources.append(item)

        # 2. Cameras (Video4Linux)
        cameras: List[Dict[str, Any]] = []
        for vd in sorted(glob.glob("/sys/class/video4linux/video*")):
            vname = os.path.basename(vd)
            nm, _ = read_sysfs_str(f"{vd}/name")
            idx, _ = read_sysfs_int(f"{vd}/index")
            cameras.append(
                {
                    "device": f"/dev/{vname}",
                    "name": nm or vname,
                    "node_index": idx,
                    "sysfs_path": os.path.realpath(vd),
                }
            )

        # 3. Bluetooth Adapters
        bt_adapters: List[Dict[str, Any]] = []
        for bt in sorted(glob.glob("/sys/class/bluetooth/hci*")):
            bname = os.path.basename(bt)
            real = os.path.realpath(bt)
            drv_link = f"{bt}/device/driver"
            drv = os.path.basename(os.path.realpath(drv_link)) if os.path.exists(drv_link) else None
            bt_adapters.append({"adapter": bname, "driver": drv, "sysfs_path": real})

        # 4. Input Devices (/proc/bus/input/devices)
        inputs: List[Dict[str, Any]] = []
        inp_txt, _ = read_sysfs_str("/proc/bus/input/devices")
        if inp_txt:
            for blk in inp_txt.strip().split("\n\n"):
                name_v = None
                phys_v = None
                handlers_v = None
                bus_line = None
                for ln in blk.splitlines():
                    if ln.startswith("I:"):
                        bus_line = ln[2:].strip()
                    elif ln.startswith("N: Name="):
                        name_v = ln.split("Name=", 1)[1].strip().strip('"')
                    elif ln.startswith("P: Phys="):
                        phys_v = ln.split("Phys=", 1)[1].strip()
                    elif ln.startswith("H: Handlers="):
                        handlers_v = ln.split("Handlers=", 1)[1].strip()
                if name_v:
                    inputs.append(
                        {
                            "name": name_v,
                            "bus_info": bus_line,
                            "phys": phys_v,
                            "handlers": handlers_v,
                        }
                    )

        # 5. DRM Display Connectors
        displays: List[Dict[str, Any]] = []
        for conn in sorted(glob.glob("/sys/class/drm/card*-*")):
            cname = os.path.basename(conn)
            status_s, _ = read_sysfs_str(f"{conn}/status")
            enabled_s, _ = read_sysfs_str(f"{conn}/enabled")
            modes_s, _ = read_sysfs_str(f"{conn}/modes")
            modes = modes_s.splitlines() if modes_s else []
            displays.append(
                {
                    "connector": cname,
                    "status": status_s,
                    "enabled": enabled_s == "enabled",
                    "preferred_mode": modes[0] if modes else None,
                    "modes_count": len(modes),
                }
            )

        return {
            "audio": {
                "alsa_cards": alsa_cards,
                "pipewire_sinks": sinks,
                "pipewire_sources": sources,
            },
            "cameras": cameras,
            "bluetooth": bt_adapters,
            "input_devices": inputs,
            "displays": displays,
        }

    async def collect(self) -> Tuple[List[ComponentDescriptor], List[MetricReading]]:
        now_iso = utc_now_iso()
        self._hotplug_dirty = False

        pci_devices = await self._collect_pci_devices()
        usb_devices = await self._collect_usb_devices()
        tb_devices = self._collect_thunderbolt()
        extras = await self._collect_audio_cameras_bt_input_displays()

        comps: List[ComponentDescriptor] = [
            ComponentDescriptor(
                component_id="bus-pcie-root",
                category=ComponentCategory.PCIE_USB,
                name=f"PCI Express Topology ({len(pci_devices)} Functions)",
                vendor="Intel Corporation",
                model="Alder Lake PCIe Gen4 Root Complex & PCH-P",
                device_path="/sys/bus/pci/devices",
                discovered_at_utc=now_iso,
                updated_at_utc=now_iso,
                metadata={"pci_device_count": len(pci_devices)},
            ),
            ComponentDescriptor(
                component_id="bus-usb-root",
                category=ComponentCategory.PCIE_USB,
                name=f"USB & Thunderbolt 4 Topology ({len(usb_devices)} USB Nodes)",
                vendor="Intel Corporation",
                model="Alder Lake USB 3.2 xHCI + Thunderbolt 4 NHI",
                device_path="/sys/bus/usb/devices",
                discovered_at_utc=now_iso,
                updated_at_utc=now_iso,
                metadata={"usb_device_count": len(usb_devices), "thunderbolt_count": len(tb_devices)},
            ),
            ComponentDescriptor(
                component_id="peripherals-multimedia",
                category=ComponentCategory.PERIPHERAL,
                name="Audio Codecs, Webcam, Bluetooth & Input Peripherals",
                vendor="Realtek / NVIDIA / Intel / Microdia",
                model="ALC3204 + HDA NVidia + Microdia HD Webcam + AX201 BT",
                device_path="/proc/asound",
                discovered_at_utc=now_iso,
                updated_at_utc=now_iso,
            ),
        ]

        readings: List[MetricReading] = [
            MetricReading(
                metric_id="peripherals.pci.device_count",
                sensor_id="sysfs::bus_pci::device_count",
                component_id="bus-pcie-root",
                category=ComponentCategory.PCIE_USB,
                raw_label="pci_devices_count",
                display_label="Enumerated PCI/PCIe Functions",
                raw_value=len(pci_devices),
                value=len(pci_devices),
                unit="devices",
                measurement_kind=MeasurementKind.DIRECT,
                quality=QualityStatus.VALIDATED,
                timestamp_utc=now_iso,
                source="sysfs_pci",
                source_path="/sys/bus/pci/devices",
                collector_name=self.name,
                poll_interval_ms=self.poll_interval_ms,
            ),
            MetricReading(
                metric_id="peripherals.usb.device_count",
                sensor_id="sysfs::bus_usb::device_count",
                component_id="bus-usb-root",
                category=ComponentCategory.PCIE_USB,
                raw_label="usb_devices_count",
                display_label="Connected USB Buses & Peripherals",
                raw_value=len(usb_devices),
                value=len(usb_devices),
                unit="devices",
                measurement_kind=MeasurementKind.DIRECT,
                quality=QualityStatus.VALIDATED,
                timestamp_utc=now_iso,
                source="sysfs_usb",
                source_path="/sys/bus/usb/devices",
                collector_name=self.name,
                poll_interval_ms=self.poll_interval_ms,
            ),
        ]

        self._registry.set_subsystem_payload(
            "peripherals",
            {
                "timestamp_utc": now_iso,
                "udev_hotplug_monitoring_active": self._udev_observer is not None,
                "hotplug_events": list(self._hotplug_events),
                "pci_devices": pci_devices,
                "usb_devices": usb_devices,
                "thunderbolt_devices": tb_devices,
                **extras,
            },
        )

        return comps, readings
