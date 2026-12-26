"""System Diagnostics, 5-State Kernel Module Matrix, Kernel Log Events & Self-Overhead Collector (Sections 18 & 20)."""
from __future__ import annotations

import asyncio
import glob
import os
import socket
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

import psutil

from ..identity import utc_now_iso
from ..models import (
    ComponentCategory,
    ComponentDescriptor,
    MeasurementKind,
    MetricReading,
    QualityStatus,
)
from ..registry import SensorRegistry
from ..storage import TelemetryStorage
from .base import BaseCollector, read_sysfs_str, run_readonly_command


# Target hardware modules for 5-state inspection (Section 18)
WATCHED_MODULES: List[Tuple[str, str, List[str], Optional[str]]] = [
    # (module_name, subsystem_group, driver_sysfs_dirs, pci_or_hw_check_path)
    ("nvidia", "NVIDIA RTX 3060", ["/sys/bus/pci/drivers/nvidia"], "/sys/bus/pci/devices/0000:01:00.0"),
    ("nvidia_drm", "NVIDIA RTX 3060", ["/sys/module/nvidia_drm"], "/sys/class/drm/card1"),
    ("nvidia_modeset", "NVIDIA RTX 3060", ["/sys/module/nvidia_modeset"], "/sys/bus/pci/devices/0000:01:00.0"),
    ("nvidia_uvm", "NVIDIA RTX 3060", ["/sys/module/nvidia_uvm"], "/dev/nvidia-uvm"),
    ("i915", "Intel UHD Graphics", ["/sys/bus/pci/drivers/i915"], "/sys/bus/pci/devices/0000:00:02.0"),
    ("xe", "Intel Graphics (Alternative)", ["/sys/bus/pci/drivers/xe"], "/sys/bus/pci/devices/0000:00:02.0"),
    ("nvme", "NVMe Storage", ["/sys/bus/pci/drivers/nvme"], "/sys/class/nvme/nvme0"),
    ("iwlwifi", "Intel Wi-Fi 6 AX201", ["/sys/bus/pci/drivers/iwlwifi"], "/sys/bus/pci/devices/0000:00:14.3"),
    ("r8169", "Realtek Killer E2600 GbE", ["/sys/bus/pci/drivers/r8169"], "/sys/bus/pci/devices/0000:3b:00.0"),
    ("coretemp", "Intel CPU DTS", ["/sys/bus/platform/drivers/coretemp"], "/sys/devices/platform/coretemp.0"),
    ("x86_pkg_temp_thermal", "CPU Package Thermal Zone", ["/sys/module/x86_pkg_temp_thermal"], "/sys/class/thermal"),
    ("intel_rapl_msr", "Intel RAPL Powercap", ["/sys/bus/platform/drivers/intel_rapl_msr"], "/sys/class/powercap/intel-rapl:0"),
    ("processor_thermal_device_pci", "Intel Thermal Framework", ["/sys/bus/pci/drivers/proc_thermal_pci"], "/sys/bus/pci/devices/0000:00:04.0"),
    ("dell_smm_hwmon", "Dell SMM EC Fans/Thermals", ["/sys/bus/wmi/drivers/dell-smm-hwmon", "/sys/module/dell_smm_hwmon"], "/sys/class/hwmon"),
    ("dell_wmi_ddv", "Dell DDV WMI Telemetry", ["/sys/bus/wmi/drivers/dell-wmi-ddv"], "/sys/class/hwmon"),
    ("alienware_wmi", "Dell/Alienware G-Series WMI", ["/sys/bus/platform/drivers/alienware-wmi", "/sys/module/alienware_wmi"], "/sys/class/hwmon"),
    ("dell_wmi", "Dell WMI Events", ["/sys/bus/wmi/drivers/dell-wmi"], "/sys/bus/wmi/devices"),
    ("dell_laptop", "Dell Laptop Platform", ["/sys/bus/platform/drivers/dell-laptop", "/sys/module/dell_laptop"], "/sys/class/dmi/id"),
    ("thunderbolt", "Intel Thunderbolt 4", ["/sys/bus/pci/drivers/thunderbolt"], "/sys/bus/pci/devices/0000:00:0d.2"),
    ("snd_sof_pci_intel_tgl", "Intel SOF Audio DSP", ["/sys/bus/pci/drivers/sof-audio-pci-intel-tgl"], "/sys/bus/pci/devices/0000:00:1f.3"),
    ("snd_hda_intel", "HDA Audio (NVIDIA HDMI)", ["/sys/bus/pci/drivers/snd_hda_intel"], "/sys/bus/pci/devices/0000:01:00.1"),
    ("i2c_i801", "Intel PCH SMBus", ["/sys/bus/pci/drivers/i801_smbus"], "/sys/bus/pci/devices/0000:00:1f.4"),
    ("btusb", "Intel AX201 Bluetooth", ["/sys/bus/usb/drivers/btusb"], "/sys/class/bluetooth/hci0"),
    ("uvcvideo", "Integrated HD Webcam", ["/sys/bus/usb/drivers/uvcvideo"], "/sys/class/video4linux/video0"),
]


class DiagnosticsCollector(BaseCollector):
    name = "diagnostics"
    default_timeout_sec = 8.0

    def __init__(
        self,
        registry: SensorRegistry,
        storage: Optional[TelemetryStorage] = None,
        ws_clients_getter: Optional[Callable[[], int]] = None,
        poll_interval_ms: int = 15000,
    ) -> None:
        super().__init__(poll_interval_ms=poll_interval_ms)
        self._registry = registry
        self._storage = storage
        self._ws_clients_getter = ws_clients_getter
        self._self_proc = psutil.Process(os.getpid())
        self._self_proc.cpu_percent(interval=None)
        self._modinfo_cache: Dict[str, Optional[str]] = {}
        self._os_info: Dict[str, Any] = {}

    async def initialize(self) -> None:
        self._os_info = self._read_static_os_dmi()
        for mod_name, _, _, _ in WATCHED_MODULES:
            rc, out, _, _ = await run_readonly_command(
                ["modinfo", "-F", "filename", mod_name], timeout_sec=2.0
            )
            self._modinfo_cache[mod_name] = out.strip() if (rc == 0 and out.strip()) else None

    def _read_static_os_dmi(self) -> Dict[str, Any]:
        os_rel: Dict[str, str] = {}
        os_txt, _ = read_sysfs_str("/etc/os-release")
        if os_txt:
            for ln in os_txt.splitlines():
                if "=" in ln:
                    k, v = ln.split("=", 1)
                    os_rel[k.strip()] = v.strip().strip('"')

        u = os.uname()
        dmi: Dict[str, Optional[str]] = {}
        for field in (
            "sys_vendor",
            "product_name",
            "product_family",
            "product_sku",
            "board_vendor",
            "board_name",
            "board_version",
            "bios_vendor",
            "bios_version",
            "bios_date",
            "bios_release",
            "ec_firmware_release",
        ):
            val, err = read_sysfs_str(f"/sys/class/dmi/id/{field}")
            dmi[field] = val if not err else None

        return {
            "distro_pretty": os_rel.get("PRETTY_NAME", "Linux"),
            "distro_id": os_rel.get("ID", "linux"),
            "distro_version": os_rel.get("VERSION_ID", ""),
            "kernel_release": u.release,
            "kernel_version": u.version,
            "architecture": u.machine,
            "hostname": socket.gethostname(),
            "dmi": dmi,
        }

    def _inspect_5state_modules(self) -> Tuple[int, List[Dict[str, Any]]]:
        loaded_map: Dict[str, Dict[str, Any]] = {}
        mod_txt, _ = read_sysfs_str("/proc/modules")
        if mod_txt:
            for ln in mod_txt.splitlines():
                parts = ln.split()
                if len(parts) >= 4:
                    loaded_map[parts[0]] = {
                        "size_bytes": int(parts[1]),
                        "ref_count": int(parts[2]),
                        "used_by": [x for x in parts[3].strip(",").split(",") if x and x != "-"],
                    }

        hwmon_names = {
            read_sysfs_str(f"{hw}/name")[0]
            for hw in glob.glob("/sys/class/hwmon/hwmon*")
        }

        matrix: List[Dict[str, Any]] = []
        for mod_name, group, drv_dirs, hw_path in WATCHED_MODULES:
            ko_path = self._modinfo_cache.get(mod_name)
            is_loaded = (mod_name in loaded_map) or os.path.exists(f"/sys/module/{mod_name}")
            is_avail = (ko_path is not None) or is_loaded
            hw_detected = os.path.exists(hw_path) if hw_path else False

            bound_devices: List[str] = []
            for dd in drv_dirs:
                if "/drivers/" in dd and os.path.isdir(dd):
                    for entry in os.listdir(dd):
                        full = os.path.join(dd, entry)
                        if os.path.islink(full) and entry not in ("module",):
                            bound_devices.append(entry)

            # Determine actual device binding & driver functioning (never inferred from availability/load alone!)
            if mod_name == "xe":
                # Verify specifically whether 0000:00:02.0 is bound to xe
                dev_bound = len(bound_devices) > 0
                functioning = dev_bound
            elif mod_name in ("nvidia_drm", "nvidia_modeset", "nvidia_uvm"):
                # Sub-modules attached to bound nvidia parent driver
                nvidia_bound = os.path.exists("/sys/bus/pci/drivers/nvidia/0000:01:00.0")
                dev_bound = is_loaded and nvidia_bound
                functioning = dev_bound and hw_detected
            elif mod_name == "dell_smm_hwmon":
                dev_bound = "dell_smm" in hwmon_names
                functioning = dev_bound
            elif mod_name == "dell_wmi_ddv":
                dev_bound = "dell_ddv" in hwmon_names
                functioning = dev_bound
            elif mod_name == "alienware_wmi":
                dev_bound = "alienware_wmi" in hwmon_names
                functioning = dev_bound
            elif mod_name == "x86_pkg_temp_thermal":
                tz_types = {
                    read_sysfs_str(f"{tz}/type")[0]
                    for tz in glob.glob("/sys/class/thermal/thermal_zone*")
                }
                dev_bound = "x86_pkg_temp" in tz_types
                functioning = dev_bound
            else:
                dev_bound = len(bound_devices) > 0 or (
                    is_loaded and not any("/drivers/" in d for d in drv_dirs) and hw_detected
                )
                functioning = dev_bound and hw_detected

            linfo = loaded_map.get(mod_name, {})
            matrix.append(
                {
                    "module": mod_name,
                    "group": group,
                    "hardware_detected": hw_detected,
                    "module_available": is_avail,
                    "module_loaded": is_loaded,
                    "device_bound": dev_bound,
                    "driver_functioning": functioning,
                    "bound_devices": bound_devices,
                    "size_bytes": linfo.get("size_bytes"),
                    "ref_count": linfo.get("ref_count"),
                    "used_by": linfo.get("used_by", []),
                    "ko_path": ko_path,
                }
            )

        return len(loaded_map), matrix

    async def _scan_kernel_hardware_events(self) -> List[Dict[str, Any]]:
        """Read genuine hardware/thermal/ACPI/PCIe/NVMe/OOM events from journalctl -k (adm group)."""
        rc, out, _, _ = await run_readonly_command(
            [
                "journalctl",
                "-k",
                "-b",
                "--no-pager",
                "-n",
                "120",
                "-o",
                "short-iso",
                "-g",
                "thermal|throttle|overheat|ACPI|AER|PCIe|nvme|nvidia|i915|iwlwifi|oom-kill|Out of memory|dell|ucsi|hardware error|MCE",
            ],
            timeout_sec=3.5,
        )
        events: List[Dict[str, Any]] = []
        if rc == 0 and out:
            for ln in reversed(out.strip().splitlines()):
                if not ln.strip() or ln.startswith("--"):
                    continue
                parts = ln.split(" kernel: ", 1)
                if len(parts) == 2:
                    ts_host = parts[0].strip().split(" ", 1)
                    ts_s = ts_host[0]
                    msg = parts[1].strip()
                else:
                    ts_s = ""
                    msg = ln.strip()

                low = msg.lower()
                if any(w in low for w in ("critical", "oom-kill", "out of memory", "hardware error", "mce", "fatal")):
                    sev = "critical"
                elif any(w in low for w in ("error", "fail", "throttle", "warn", "aer")):
                    sev = "warning"
                else:
                    sev = "informational"

                events.append({"timestamp": ts_s, "severity": sev, "message": msg})
                if len(events) >= 60:
                    break
        return events

    async def collect(self) -> Tuple[List[ComponentDescriptor], List[MetricReading]]:
        if not self._os_info:
            await self.initialize()

        now_iso = utc_now_iso()
        up_txt, _ = read_sysfs_str("/proc/uptime")
        uptime_sec = float(up_txt.split()[0]) if up_txt else 0.0

        total_loaded_mods, module_matrix = self._inspect_5state_modules()
        kernel_events = await self._scan_kernel_hardware_events()

        # Dashboard self-overhead measurement (Section 20 & 27!)
        logical_cpus = max(1, psutil.cpu_count(logical=True) or 1)
        self_cpu_raw = self._self_proc.cpu_percent(interval=None)
        self_cpu_sys_pct = round(self_cpu_raw / logical_cpus, 3)
        self_mem = self._self_proc.memory_info()
        self_rss_b = int(self_mem.rss)
        self_vms_b = int(self_mem.vms)
        self_threads = self._self_proc.num_threads()
        try:
            self_fds = self._self_proc.num_fds()
        except Exception:
            self_fds = None

        db_diag = await self._storage.get_storage_diagnostics() if self._storage else {}
        ws_clients = self._ws_clients_getter() if self._ws_clients_getter else 0

        cpu_payload = self._registry.get_subsystem_payload("cpu")
        microcode = cpu_payload.get("static", {}).get("microcode")

        # PSI summaries across CPU, Memory, IO
        psi_summary: Dict[str, str] = {}
        for res in ("cpu", "memory", "io"):
            ptxt, err = read_sysfs_str(f"/proc/pressure/{res}")
            if ptxt and not err:
                psi_summary[res] = ptxt

        comp_sys = ComponentDescriptor(
            component_id="system-host-0",
            category=ComponentCategory.SYSTEM,
            name=f"{self._os_info.get('dmi', {}).get('sys_vendor') or 'Dell'} {self._os_info.get('dmi', {}).get('product_name') or 'G15 5520'}",
            vendor=self._os_info.get("dmi", {}).get("sys_vendor"),
            model=self._os_info.get("dmi", {}).get("product_name"),
            driver=f"Linux {self._os_info.get('kernel_release')}",
            device_path="/sys/class/dmi/id",
            discovered_at_utc=now_iso,
            updated_at_utc=now_iso,
            metadata={**self._os_info, "cpu_microcode": microcode},
        )
        comp_app = ComponentDescriptor(
            component_id="application-self-0",
            category=ComponentCategory.APPLICATION,
            name="Hardware Observability Telemetry Engine (Self-Overhead)",
            model="FastAPI + Asyncio + SQLite WAL",
            device_path=f"/proc/{os.getpid()}",
            discovered_at_utc=now_iso,
            updated_at_utc=now_iso,
        )

        readings: List[MetricReading] = [
            MetricReading(
                metric_id="system.uptime_seconds",
                sensor_id="procfs::proc_uptime::uptime_sec",
                component_id="system-host-0",
                category=ComponentCategory.SYSTEM,
                raw_label="uptime",
                display_label="System Uptime",
                raw_value=uptime_sec,
                value=round(uptime_sec, 1),
                unit="s",
                measurement_kind=MeasurementKind.CUMULATIVE,
                quality=QualityStatus.VALIDATED,
                timestamp_utc=now_iso,
                source="procfs",
                source_path="/proc/uptime",
                collector_name=self.name,
                poll_interval_ms=self.poll_interval_ms,
            ),
            MetricReading(
                metric_id="system.kernel.loaded_modules_count",
                sensor_id="procfs::proc_modules::loaded_count",
                component_id="system-host-0",
                category=ComponentCategory.SYSTEM,
                raw_label="/proc/modules count",
                display_label="Loaded Kernel Modules Count",
                raw_value=total_loaded_mods,
                value=total_loaded_mods,
                unit="modules",
                measurement_kind=MeasurementKind.DIRECT,
                quality=QualityStatus.VALIDATED,
                timestamp_utc=now_iso,
                source="procfs",
                source_path="/proc/modules",
                collector_name=self.name,
                poll_interval_ms=self.poll_interval_ms,
            ),
            MetricReading(
                metric_id="app.self.cpu_percent",
                sensor_id="self::backend::cpu_system_pct",
                component_id="application-self-0",
                category=ComponentCategory.APPLICATION,
                raw_label="self_cpu_pct",
                display_label="Dashboard Backend CPU Overhead (% of Total CPU)",
                raw_value=self_cpu_raw,
                value=self_cpu_sys_pct,
                unit="%",
                measurement_kind=MeasurementKind.DERIVED,
                quality=QualityStatus.DERIVED,
                timestamp_utc=now_iso,
                source="psutil_self",
                source_path=f"/proc/{os.getpid()}/stat",
                collector_name=self.name,
                poll_interval_ms=self.poll_interval_ms,
            ),
            MetricReading(
                metric_id="app.self.rss_bytes",
                sensor_id="self::backend::rss_bytes",
                component_id="application-self-0",
                category=ComponentCategory.APPLICATION,
                raw_label="self_rss",
                display_label="Dashboard Backend Resident Memory (RSS)",
                raw_value=self_rss_b,
                value=self_rss_b,
                unit="B",
                measurement_kind=MeasurementKind.DIRECT,
                quality=QualityStatus.VALIDATED,
                timestamp_utc=now_iso,
                source="psutil_self",
                source_path=f"/proc/{os.getpid()}/statm",
                collector_name=self.name,
                poll_interval_ms=self.poll_interval_ms,
            ),
            MetricReading(
                metric_id="app.self.sqlite_size_bytes",
                sensor_id="self::sqlite::db_total_bytes",
                component_id="application-self-0",
                category=ComponentCategory.APPLICATION,
                raw_label="db_plus_wal_bytes",
                display_label="Telemetry SQLite Database + WAL Size",
                raw_value=db_diag.get("db_size_bytes", 0),
                value=db_diag.get("db_size_bytes", 0),
                unit="B",
                measurement_kind=MeasurementKind.DIRECT,
                quality=QualityStatus.VALIDATED,
                timestamp_utc=now_iso,
                source="sqlite",
                source_path=str(db_diag.get("db_path", "")),
                collector_name=self.name,
                poll_interval_ms=self.poll_interval_ms,
            ),
        ]

        self._registry.set_subsystem_payload(
            "diagnostics",
            {
                "timestamp_utc": now_iso,
                "os": self._os_info,
                "cpu_microcode": microcode,
                "uptime_seconds": round(uptime_sec, 1),
                "total_loaded_kernel_modules": total_loaded_mods,
                "module_matrix": module_matrix,
                "psi_pressure": psi_summary,
                "kernel_hardware_events": kernel_events,
                "self_overhead": {
                    "pid": os.getpid(),
                    "cpu_system_pct": self_cpu_sys_pct,
                    "cpu_single_core_pct": round(self_cpu_raw, 2),
                    "rss_bytes": self_rss_b,
                    "vms_bytes": self_vms_b,
                    "threads": self_threads,
                    "open_fds": self_fds,
                    "asyncio_tasks": len(asyncio.all_tasks()),
                    "websocket_clients": ws_clients,
                    "storage": db_diag,
                },
            },
        )

        return [comp_sys, comp_app], readings
