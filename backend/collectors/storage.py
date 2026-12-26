"""NVMe SMART Diagnostics, Historical Baseline Comparison, Block I/O & Filesystem Collector (Sections 3 & 10)."""
from __future__ import annotations

import glob
import json
import os
import time
from typing import Any, Dict, List, Optional, Tuple

from ..identity import (
    build_stable_sensor_id,
    filter_valid_temp_threshold_celsius,
    utc_now_iso,
)
from ..models import (
    AvailabilityStatus,
    CollectionStatus,
    ComponentCategory,
    ComponentDescriptor,
    HealthSeverity,
    MeasurementKind,
    MetricReading,
    QualityStatus,
    ThresholdSource,
)
from ..registry import SensorRegistry
from ..storage import TelemetryStorage
from .base import BaseCollector, read_sysfs_int, read_sysfs_str, run_readonly_command


# Section 3 Historical SMART Baseline for Samsung SSD 990 PRO 2TB (/dev/nvme0n1)
SAMSUNG_990_PRO_BASELINE: Dict[str, Any] = {
    "device_model": "Samsung SSD 990 PRO 2TB",
    "firmware": "8B2QJXD7",
    "smart_health": "PASSED",
    "critical_warning": 0,
    "composite_temp_c": 40.0,
    "sensor_1_temp_c": 40.0,
    "sensor_2_temp_c": 51.0,
    "warning_threshold_c": 82.0,
    "critical_threshold_c": 85.0,
    "available_spare_pct": 100,
    "spare_threshold_pct": 10,
    "percentage_used": 6,
    "total_read_bytes_approx": 121_000_000_000_000,   # ~121 TB baseline snapshot
    "total_written_bytes_approx": 87_400_000_000_000, # ~87.4 TB baseline snapshot
    "power_cycles": 792,
    "power_on_hours": 11516,
    "unsafe_shutdowns": 125,
    "media_errors": 0,
    "error_log_entries": 0,
    "warning_temp_time_min": 41,
    "critical_temp_time_min": 1,
    "rated_endurance_tbw": 1200.0,  # Manufacturer specification for 2TB 990 PRO (separate from NVMe Percentage Used!)
    "selftest_baseline_summary": "2 short completed without error, 4 short aborted, 1 extended aborted (none running at capture).",
}


class StorageCollector(BaseCollector):
    name = "storage_io"
    default_timeout_sec = 8.0

    def __init__(
        self,
        registry: SensorRegistry,
        storage: Optional[TelemetryStorage] = None,
        poll_interval_ms: int = 1000,
        smart_interval_ms: int = 30000,
        fs_interval_ms: int = 20000,
    ) -> None:
        super().__init__(poll_interval_ms=poll_interval_ms)
        self._registry = registry
        self._storage = storage
        self.smart_interval_ms = smart_interval_ms
        self.fs_interval_ms = fs_interval_ms
        self._last_smart_mono = 0.0
        self._last_fs_mono = 0.0
        self._prev_diskstats: Dict[str, Tuple[Tuple[int, ...], float]] = {}
        self._cached_smart_by_ctrl: Dict[str, Dict[str, Any]] = {}
        self._session_initial_smart: Dict[str, Dict[str, Any]] = {}
        self._cached_lsblk: List[Dict[str, Any]] = []
        self._smartctl_status_by_dev: Dict[str, Tuple[str, str]] = {}

    def _discover_nvme_controllers(self) -> List[Dict[str, Any]]:
        ctrls: List[Dict[str, Any]] = []
        for cpath in sorted(glob.glob("/sys/class/nvme/nvme*")):
            cname = os.path.basename(cpath)
            model, _ = read_sysfs_str(f"{cpath}/model")
            serial, _ = read_sysfs_str(f"{cpath}/serial")
            fw, _ = read_sysfs_str(f"{cpath}/firmware_rev")
            addr, _ = read_sysfs_str(f"{cpath}/address")
            state, _ = read_sysfs_str(f"{cpath}/state")
            nqn, _ = read_sysfs_str(f"{cpath}/subsysnqn")
            qcnt, _ = read_sysfs_int(f"{cpath}/queue_count")
            sqsz, _ = read_sysfs_int(f"{cpath}/sqsize")
            tran, _ = read_sysfs_str(f"{cpath}/transport")

            pci_path = f"/sys/bus/pci/devices/{addr}" if addr else ""
            ven, _ = read_sysfs_str(f"{pci_path}/vendor") if pci_path else (None, None)
            dev, _ = read_sysfs_str(f"{pci_path}/device") if pci_path else (None, None)
            sven, _ = read_sysfs_str(f"{pci_path}/subsystem_vendor") if pci_path else (None, None)
            sdev, _ = read_sysfs_str(f"{pci_path}/subsystem_device") if pci_path else (None, None)
            cur_spd, _ = read_sysfs_str(f"{pci_path}/current_link_speed") if pci_path else (None, None)
            cur_wid, _ = read_sysfs_str(f"{pci_path}/current_link_width") if pci_path else (None, None)

            namespaces: List[Dict[str, Any]] = []
            for ns_dir in sorted(glob.glob(f"{cpath}/{cname}n*")):
                ns_name = os.path.basename(ns_dir)
                sz_sectors, _ = read_sysfs_int(f"{ns_dir}/size")
                nsid, _ = read_sysfs_int(f"{ns_dir}/nsid")
                namespaces.append(
                    {
                        "name": ns_name,
                        "dev_path": f"/dev/{ns_name}",
                        "nsid": nsid,
                        "size_bytes": (sz_sectors * 512) if sz_sectors is not None else None,
                    }
                )

            # Find associated hwmon directory
            hwmons = glob.glob(f"{os.path.realpath(cpath)}/hwmon*")
            hwmon_dir = hwmons[0] if hwmons else None

            ctrls.append(
                {
                    "ctrl_name": cname,
                    "sysfs_path": cpath,
                    "model": model or "NVMe SSD",
                    "serial": serial,
                    "firmware": fw,
                    "pci_bdf": addr,
                    "pci_id": f"{(ven or '')[2:]}:{(dev or '')[2:]}" if ven and dev else None,
                    "subsystem_id": f"{(sven or '')[2:]}:{(sdev or '')[2:]}" if sven and sdev else None,
                    "pcie_link_speed": cur_spd,
                    "pcie_link_width": cur_wid,
                    "state": state,
                    "transport": tran,
                    "queue_count": qcnt,
                    "sqsize": sqsz,
                    "subsysnqn": nqn,
                    "namespaces": namespaces,
                    "hwmon_dir": hwmon_dir,
                }
            )
        return ctrls

    async def _poll_nvme_smart(self, ctrl: Dict[str, Any]) -> Dict[str, Any]:
        """
        Attempt direct smartctl JSON read first; if unprivileged (/dev/nvme0n1 0660 root:disk),
        record permission boundary AND collect live NVMe SMART attributes via UDisks2 D-Bus!
        """
        ns_dev = ctrl["namespaces"][0]["dev_path"] if ctrl["namespaces"] else f"/dev/{ctrl['ctrl_name']}n1"
        rc, out, err, _ = await run_readonly_command(
            ["smartctl", "-j", "-a", "-n", "standby", ns_dev], timeout_sec=4.0
        )
        if out.strip():
            try:
                sj = json.loads(out)
                if "nvme_smart_health_information_log" in sj:
                    self._smartctl_status_by_dev[ns_dev] = ("ok", "")
                    log = sj["nvme_smart_health_information_log"]
                    du_read = int(log.get("data_units_read", 0))
                    du_written = int(log.get("data_units_written", 0))
                    # 1 NVMe Data Unit = 1,000 * 512 bytes = 512,000 bytes
                    return {
                        "source": "smartctl",
                        "smart_passed": bool(sj.get("smart_status", {}).get("passed", True)),
                        "critical_warning": int(log.get("critical_warning", 0)),
                        "composite_temp_c": float(log.get("temperature", 0)),
                        "temp_sensors_c": [float(x) for x in log.get("temperature_sensors", [])],
                        "available_spare_pct": int(log.get("available_spare", 0)),
                        "spare_thresh_pct": int(log.get("available_spare_threshold", 0)),
                        "percentage_used": int(log.get("percentage_used", 0)),
                        "data_units_read": du_read,
                        "data_units_written": du_written,
                        "total_read_bytes": du_read * 512_000,
                        "total_written_bytes": du_written * 512_000,
                        "host_reads": int(log.get("host_reads", 0)),
                        "host_writes": int(log.get("host_writes", 0)),
                        "controller_busy_time_min": int(log.get("controller_busy_time", 0)),
                        "power_cycles": int(log.get("power_cycles", 0)),
                        "power_on_hours": int(log.get("power_on_hours", 0)),
                        "unsafe_shutdowns": int(log.get("unsafe_shutdowns", 0)),
                        "media_errors": int(log.get("media_errors", 0)),
                        "num_err_log_entries": int(log.get("num_err_log_entries", 0)),
                        "warning_temp_time_min": int(log.get("warning_temp_time", 0)),
                        "critical_temp_time_min": int(log.get("critical_comp_time", 0)),
                    }
                else:
                    msgs = sj.get("smartctl", {}).get("messages") or []
                    m_txt = msgs[0].get("string", "Permission denied") if msgs else (err.strip() or "Permission denied")
                    self._smartctl_status_by_dev[ns_dev] = ("permission_denied", m_txt)
            except Exception as exc:
                self._smartctl_status_by_dev[ns_dev] = ("parse_error", str(exc))
        else:
            self._smartctl_status_by_dev[ns_dev] = ("permission_denied", err.strip() or "Permission denied")

        # Dynamic unprivileged fallback via org.freedesktop.UDisks2.NVMe.Controller over system D-Bus!
        rc_tree, tree_out, _, _ = await run_readonly_command(
            ["busctl", "--list", "tree", "org.freedesktop.UDisks2"], timeout_sec=3.0
        )
        if rc_tree == 0 and tree_out:
            serial = ctrl.get("serial") or ""
            model_slug = (ctrl.get("model") or "").replace(" ", "_")
            candidate_paths = [
                ln.strip()
                for ln in tree_out.splitlines()
                if ln.strip().startswith("/org/freedesktop/UDisks2/drives/")
            ]
            chosen_obj: Optional[str] = None
            for cp in candidate_paths:
                if (serial and serial in cp) or (model_slug and model_slug in cp):
                    chosen_obj = cp
                    break
            if chosen_obj is None and len(candidate_paths) == 1:
                chosen_obj = candidate_paths[0]

            if chosen_obj:
                rc_attr, attr_out, _, _ = await run_readonly_command(
                    [
                        "busctl",
                        "--json=short",
                        "call",
                        "org.freedesktop.UDisks2",
                        chosen_obj,
                        "org.freedesktop.UDisks2.NVMe.Controller",
                        "SmartGetAttributes",
                        "a{sv}",
                        "0",
                    ],
                    timeout_sec=3.0,
                )
                rc_props, props_out, _, _ = await run_readonly_command(
                    [
                        "busctl",
                        "--json=short",
                        "get-property",
                        "org.freedesktop.UDisks2",
                        chosen_obj,
                        "org.freedesktop.UDisks2.NVMe.Controller",
                        "SmartPowerOnHours",
                        "SmartCriticalWarning",
                        "SmartTemperature",
                        "SmartSelftestStatus",
                        "SmartUpdated",
                    ],
                    timeout_sec=3.0,
                )
                if rc_attr == 0 and attr_out.strip():
                    try:
                        aj = json.loads(attr_out)["data"][0]
                        poh = None
                        crit_flags: List[str] = []
                        comp_k = 0
                        selftest_st = None
                        updated_ep = None
                        if rc_props == 0 and props_out.strip():
                            # busctl get-property with multiple props outputs one JSON object per line
                            pobjs = [json.loads(line) for line in props_out.strip().splitlines() if line.strip()]
                            if len(pobjs) >= 5:
                                poh = int(pobjs[0].get("data", 0))
                                crit_flags = list(pobjs[1].get("data") or [])
                                comp_k = int(pobjs[2].get("data", 0))
                                selftest_st = str(pobjs[3].get("data") or "")
                                updated_ep = int(pobjs[4].get("data", 0))

                        def _g(k: str, default: Any = None) -> Any:
                            v = aj.get(k)
                            return v.get("data", default) if isinstance(v, dict) else default

                        tsens_k = [int(x) for x in (_g("temp_sensors", []) or []) if int(x) > 0]
                        tsens_c = [round(k - 273.15, 2) for k in tsens_k]
                        tot_r = int(_g("total_data_read", 0))
                        tot_w = int(_g("total_data_written", 0))
                        wctemp_k = int(_g("wctemp", 0))
                        cctemp_k = int(_g("cctemp", 0))
                        crit_warn_num = len(crit_flags)

                        return {
                            "source": "udisks2-dbus-nvme",
                            "dbus_object": chosen_obj,
                            "smart_passed": (crit_warn_num == 0 and int(_g("media_errors", 0)) == 0),
                            "critical_warning": crit_warn_num,
                            "critical_warning_flags": crit_flags,
                            "composite_temp_c": round(comp_k - 273.15, 2) if comp_k > 0 else (tsens_c[0] if tsens_c else None),
                            "temp_sensors_c": tsens_c,
                            "wctemp_c": round(wctemp_k - 273.15, 2) if wctemp_k > 0 else None,
                            "cctemp_c": round(cctemp_k - 273.15, 2) if cctemp_k > 0 else None,
                            "available_spare_pct": int(_g("avail_spare", 0)),
                            "spare_thresh_pct": int(_g("spare_thresh", 0)),
                            "percentage_used": int(_g("percent_used", 0)),
                            "data_units_read": tot_r // 512_000 if tot_r else None,
                            "data_units_written": tot_w // 512_000 if tot_w else None,
                            "total_read_bytes": tot_r,
                            "total_written_bytes": tot_w,
                            "host_reads": None,   # Not exposed by UDisks2 D-Bus method; requires direct smartctl
                            "host_writes": None,
                            "controller_busy_time_min": int(_g("ctrl_busy_time", 0)),
                            "power_cycles": int(_g("power_cycles", 0)),
                            "power_on_hours": poh,
                            "unsafe_shutdowns": int(_g("unsafe_shutdowns", 0)),
                            "media_errors": int(_g("media_errors", 0)),
                            "num_err_log_entries": int(_g("num_err_log_entries", 0)),
                            "warning_temp_time_min": int(_g("warning_temp_time", 0)),
                            "critical_temp_time_min": int(_g("critical_temp_time", 0)),
                            "last_selftest_status": selftest_st,
                            "smart_updated_epoch": updated_ep,
                        }
                    except Exception:
                        pass
        return {}

    async def _poll_lsblk(self) -> List[Dict[str, Any]]:
        rc, out, _, _ = await run_readonly_command(
            [
                "lsblk",
                "-J",
                "-b",
                "-o",
                "NAME,KNAME,PATH,TYPE,SIZE,FSTYPE,FSVER,LABEL,PARTLABEL,UUID,MOUNTPOINT,FSUSED,FSAVAIL,FSUSE%,MODEL,SERIAL,REV,TRAN,ROTA",
            ],
            timeout_sec=3.0,
        )
        if rc == 0 and out.strip():
            try:
                all_devs = json.loads(out).get("blockdevices", [])
                return [d for d in all_devs if d.get("type") != "loop"]
            except Exception:
                return []
        return []

    async def collect(self) -> Tuple[List[ComponentDescriptor], List[MetricReading]]:
        now_iso = utc_now_iso()
        now_mono = time.monotonic()
        ctrls = self._discover_nvme_controllers()

        need_smart = (
            not self._cached_smart_by_ctrl
            or (now_mono - self._last_smart_mono) * 1000.0 >= self.smart_interval_ms
        )
        if need_smart:
            self._last_smart_mono = now_mono
            for c in ctrls:
                sm = await self._poll_nvme_smart(c)
                if sm:
                    cname = c["ctrl_name"]
                    self._cached_smart_by_ctrl[cname] = sm
                    if cname not in self._session_initial_smart:
                        self._session_initial_smart[cname] = dict(sm)
                    if self._storage is not None:
                        await self._storage.record_smart_snapshot(
                            device_id=c.get("pci_bdf") or cname,
                            source=sm.get("source", "unknown"),
                            counters=sm,
                        )

        need_fs = (
            not self._cached_lsblk
            or (now_mono - self._last_fs_mono) * 1000.0 >= self.fs_interval_ms
        )
        if need_fs:
            self._last_fs_mono = now_mono
            self._cached_lsblk = await self._poll_lsblk()

        # Parse /proc/diskstats for real-time 1s I/O deltas
        diskstats_live: Dict[str, Dict[str, Any]] = {}
        ds_txt, _ = read_sysfs_str("/proc/diskstats")
        if ds_txt:
            for line in ds_txt.splitlines():
                parts = line.split()
                if len(parts) < 14:
                    continue
                dname = parts[2]
                if dname.startswith("loop") or dname.startswith("ram"):
                    continue
                vals = tuple(int(x) for x in parts[3:14])
                # vals:
                # 0: reads_completed, 1: reads_merged, 2: sectors_read, 3: read_time_ms,
                # 4: writes_completed, 5: writes_merged, 6: sectors_written, 7: write_time_ms,
                # 8: ios_in_progress, 9: io_ticks_ms, 10: weighted_io_time_ms
                prev_entry = self._prev_diskstats.get(dname)
                self._prev_diskstats[dname] = (vals, now_mono)

                perf: Dict[str, Any] = {
                    "reads_completed_cumulative": vals[0],
                    "writes_completed_cumulative": vals[4],
                    "bytes_read_cumulative": vals[2] * 512,
                    "bytes_written_cumulative": vals[6] * 512,
                    "queue_in_flight": vals[8],
                    "read_bytes_per_sec": None,
                    "write_bytes_per_sec": None,
                    "read_iops": None,
                    "write_iops": None,
                    "avg_read_req_kib": None,
                    "avg_write_req_kib": None,
                    "utilization_pct": None,
                    "avg_queue_depth": None,
                    "derived_avg_read_wait_ms": None,
                    "derived_avg_write_wait_ms": None,
                }
                if prev_entry is not None:
                    pvals, pt = prev_entry
                    dt = now_mono - pt
                    if dt > 0.05:
                        d_r_ops = max(0, vals[0] - pvals[0])
                        d_r_sec = max(0, vals[2] - pvals[2])
                        d_r_ms = max(0, vals[3] - pvals[3])
                        d_w_ops = max(0, vals[4] - pvals[4])
                        d_w_sec = max(0, vals[6] - pvals[6])
                        d_w_ms = max(0, vals[7] - pvals[7])
                        d_ioticks = max(0, vals[9] - pvals[9])
                        d_wtime = max(0, vals[10] - pvals[10])

                        perf["read_bytes_per_sec"] = round((d_r_sec * 512) / dt, 1)
                        perf["write_bytes_per_sec"] = round((d_w_sec * 512) / dt, 1)
                        perf["read_iops"] = round(d_r_ops / dt, 2)
                        perf["write_iops"] = round(d_w_ops / dt, 2)
                        perf["avg_read_req_kib"] = round((d_r_sec * 0.5) / d_r_ops, 2) if d_r_ops > 0 else None
                        perf["avg_write_req_kib"] = round((d_w_sec * 0.5) / d_w_ops, 2) if d_w_ops > 0 else None
                        perf["utilization_pct"] = round(min(100.0, (d_ioticks / (dt * 1000.0)) * 100.0), 2)
                        perf["avg_queue_depth"] = round(d_wtime / (dt * 1000.0), 3)
                        perf["derived_avg_read_wait_ms"] = round(d_r_ms / d_r_ops, 3) if d_r_ops > 0 else None
                        perf["derived_avg_write_wait_ms"] = round(d_w_ms / d_w_ops, 3) if d_w_ops > 0 else None

                diskstats_live[dname] = perf

        comps: List[ComponentDescriptor] = []
        readings: List[MetricReading] = []
        nvme_payload_list: List[Dict[str, Any]] = []

        for c in ctrls:
            cname = c["ctrl_name"]
            bdf = c["pci_bdf"] or cname
            comp_id = f"storage-nvme-{bdf}"
            is_990_pro = "990 PRO" in (c.get("model") or "") or c.get("pci_id") == "144d:a80c"

            comps.append(
                ComponentDescriptor(
                    component_id=comp_id,
                    category=ComponentCategory.STORAGE,
                    name=c["model"],
                    vendor="Samsung Electronics Co Ltd" if "Samsung" in c["model"] else None,
                    model=c["model"],
                    driver="nvme",
                    bus_address=c["pci_bdf"],
                    device_path=c["sysfs_path"],
                    hardware_ids={
                        "pci_id": str(c.get("pci_id") or ""),
                        "subsystem_id": str(c.get("subsystem_id") or ""),
                        "firmware": str(c.get("firmware") or ""),
                        "serial": str(c.get("serial") or ""),
                    },
                    discovered_at_utc=now_iso,
                    updated_at_utc=now_iso,
                    metadata={k: v for k, v in c.items() if k != "hwmon_dir"},
                )
            )

            # 1. Live 1-second NVMe hwmon temperatures (Composite, Sensor 1, Sensor 2)
            hw_temps: List[Dict[str, Any]] = []
            hw_dir = c.get("hwmon_dir")
            if hw_dir and os.path.exists(hw_dir):
                for inp in sorted(glob.glob(f"{hw_dir}/temp*_input")):
                    prefix = inp[:-6]
                    chan = os.path.basename(prefix)
                    lbl, _ = read_sysfs_str(f"{prefix}_label")
                    raw_lbl = lbl or chan
                    raw_mc, err = read_sysfs_int(inp)
                    min_mc, _ = read_sysfs_int(f"{prefix}_min")
                    max_mc, _ = read_sysfs_int(f"{prefix}_max")
                    crit_mc, _ = read_sysfs_int(f"{prefix}_crit")
                    alarm_v, _ = read_sysfs_int(f"{prefix}_alarm")

                    val_c = round(raw_mc / 1000.0, 2) if (raw_mc is not None and not err) else None
                    min_c_raw = min_mc / 1000.0 if min_mc is not None else None
                    max_c_raw = max_mc / 1000.0 if max_mc is not None else None
                    warn_c = filter_valid_temp_threshold_celsius(max_c_raw, min_c_raw, max_c_raw)
                    crit_c = filter_valid_temp_threshold_celsius(
                        crit_mc / 1000.0 if crit_mc is not None else None
                    )

                    slug_lbl = raw_lbl.lower().replace(" ", "_")
                    metric_id = (
                        f"storage.nvme.temperature.{slug_lbl}"
                        if cname == "nvme0"
                        else f"storage.{cname}.temperature.{slug_lbl}"
                    )
                    sid, prov = build_stable_sensor_id("hwmon", hw_dir, "nvme", raw_lbl)

                    readings.append(
                        MetricReading(
                            metric_id=metric_id,
                            sensor_id=sid,
                            component_id=comp_id,
                            category=ComponentCategory.STORAGE,
                            raw_label=raw_lbl,
                            display_label=f"{c['model']} {raw_lbl} Temperature",
                            chip_name="S4LV008" if is_990_pro else "nvme",
                            hardware_id=bdf,
                            raw_value=raw_mc,
                            value=val_c,
                            unit="C",
                            measurement_kind=MeasurementKind.DIRECT,
                            health_severity=HealthSeverity.CRITICAL if alarm_v == 1 else HealthSeverity.NORMAL,
                            quality=QualityStatus.VALIDATED,
                            timestamp_utc=now_iso,
                            source="nvme_hwmon",
                            source_path=os.path.realpath(inp),
                            driver="nvme",
                            collector_name=self.name,
                            poll_interval_ms=self.poll_interval_ms,
                            warning_threshold=warn_c,
                            critical_threshold=crit_c,
                            threshold_source=ThresholdSource.HARDWARE_DEFINED if (warn_c or crit_c) else None,
                            is_provisional_id=prov,
                        )
                    )
                    hw_temps.append(
                        {
                            "label": raw_lbl,
                            "channel": chan,
                            "temperature_c": val_c,
                            "warning_threshold_c": warn_c,
                            "critical_threshold_c": crit_c,
                            "raw_min_sentinel_filtered": min_c_raw is not None and filter_valid_temp_threshold_celsius(min_c_raw) is None,
                            "raw_max_sentinel_filtered": max_c_raw is not None and warn_c is None,
                        }
                    )

            # 2. SMART counters & baseline comparison
            sm = self._cached_smart_by_ctrl.get(cname, {})
            sm_src = sm.get("source", "udisks2-dbus-nvme")
            ns_dev = c["namespaces"][0]["dev_path"] if c["namespaces"] else f"/dev/{cname}n1"
            sctl_state, sctl_msg = self._smartctl_status_by_dev.get(ns_dev, ("unknown", ""))

            # Register direct smartctl raw device status if permission-restricted
            if sctl_state == "permission_denied":
                readings.append(
                    MetricReading(
                        metric_id="storage.nvme.smartctl_direct_passthrough",
                        sensor_id=f"smartctl::pci:{bdf}::nvme_admin_passthrough",
                        component_id=comp_id,
                        category=ComponentCategory.STORAGE,
                        raw_label=f"smartctl -j -a {ns_dev}",
                        display_label="Direct NVMe Admin SMART Passthrough (smartctl)",
                        chip_name="nvme",
                        hardware_id=bdf,
                        raw_value=None,
                        value=None,
                        unit="json",
                        measurement_kind=MeasurementKind.DIRECT,
                        availability_status=AvailabilityStatus.INACCESSIBLE,
                        collection_status=CollectionStatus.PERMISSION_DENIED,
                        quality=QualityStatus.VALIDATED,
                        timestamp_utc=now_iso,
                        source="smartctl",
                        source_path=ns_dev,
                        driver="nvme",
                        collector_name=self.name,
                        poll_interval_ms=self.smart_interval_ms,
                        permission_required=f"Read/ioctl access to {ns_dev} (0660 root:disk / CAP_SYS_RAWIO)",
                        remediation_hint="Live NVMe SMART telemetry IS actively collected unprivileged via org.freedesktop.UDisks2.NVMe.Controller! Optional read-only smartctl helper is only needed for host_read_commands / full self-test log table.",
                        error_detail=sctl_msg,
                    )
                )

            baseline_diff: Dict[str, Any] = {}
            session_diff: Dict[str, Any] = {}
            if sm:
                for m_id, chan, r_lbl, d_lbl, val, unit, kind in (
                    ("storage.nvme.smart.health_passed", "smart_passed", "smart_health", "NVMe SMART Overall Health Passed", sm.get("smart_passed"), "bool", MeasurementKind.DIRECT),
                    ("storage.nvme.smart.critical_warning", "critical_warning", "critical_warning", "NVMe SMART Critical Warning Bitmask", sm.get("critical_warning"), "bitmask", MeasurementKind.DIRECT),
                    ("storage.nvme.smart.available_spare_pct", "avail_spare", "avail_spare", "NVMe Available Spare", sm.get("available_spare_pct"), "%", MeasurementKind.DIRECT),
                    ("storage.nvme.smart.spare_threshold_pct", "spare_thresh", "spare_thresh", "NVMe Available Spare Threshold", sm.get("spare_thresh_pct"), "%", MeasurementKind.STATIC),
                    ("storage.nvme.smart.percentage_used", "percent_used", "percent_used", "NVMe Percentage Used (Controller Health Indicator)", sm.get("percentage_used"), "%", MeasurementKind.CUMULATIVE),
                    ("storage.nvme.smart.total_read_bytes", "total_data_read", "total_data_read", "NVMe Lifetime Total Data Read", sm.get("total_read_bytes"), "B", MeasurementKind.CUMULATIVE),
                    ("storage.nvme.smart.total_written_bytes", "total_data_written", "total_data_written", "NVMe Lifetime Total Data Written", sm.get("total_written_bytes"), "B", MeasurementKind.CUMULATIVE),
                    ("storage.nvme.smart.controller_busy_min", "ctrl_busy_time", "ctrl_busy_time", "NVMe Lifetime Controller Busy Time", sm.get("controller_busy_time_min"), "min", MeasurementKind.CUMULATIVE),
                    ("storage.nvme.smart.power_cycles", "power_cycles", "power_cycles", "NVMe Lifetime Power Cycles", sm.get("power_cycles"), "cycles", MeasurementKind.CUMULATIVE),
                    ("storage.nvme.smart.power_on_hours", "power_on_hours", "power_on_hours", "NVMe Lifetime Power-On Hours", sm.get("power_on_hours"), "h", MeasurementKind.CUMULATIVE),
                    ("storage.nvme.smart.unsafe_shutdowns", "unsafe_shutdowns", "unsafe_shutdowns", "NVMe Lifetime Unsafe Shutdowns", sm.get("unsafe_shutdowns"), "count", MeasurementKind.CUMULATIVE),
                    ("storage.nvme.smart.media_errors", "media_errors", "media_errors", "NVMe Media and Data Integrity Errors", sm.get("media_errors"), "errors", MeasurementKind.CUMULATIVE),
                    ("storage.nvme.smart.error_log_entries", "num_err_log_entries", "num_err_log_entries", "NVMe Error Information Log Entries", sm.get("num_err_log_entries"), "entries", MeasurementKind.CUMULATIVE),
                    ("storage.nvme.smart.warning_temp_time_min", "warning_temp_time", "warning_temp_time", "NVMe Lifetime Warning Temperature Time (>=82C)", sm.get("warning_temp_time_min"), "min", MeasurementKind.CUMULATIVE),
                    ("storage.nvme.smart.critical_temp_time_min", "critical_temp_time", "critical_temp_time", "NVMe Lifetime Critical Temperature Time (>=85C)", sm.get("critical_temp_time_min"), "min", MeasurementKind.CUMULATIVE),
                ):
                    if val is None:
                        continue
                    readings.append(
                        MetricReading(
                            metric_id=m_id,
                            sensor_id=f"nvme_smart::pci:{bdf}::{chan}",
                            component_id=comp_id,
                            category=ComponentCategory.STORAGE,
                            raw_label=r_lbl,
                            display_label=d_lbl,
                            chip_name="S4LV008" if is_990_pro else "nvme",
                            hardware_id=bdf,
                            raw_value=val,
                            value=val,
                            unit=unit,
                            measurement_kind=kind,
                            quality=QualityStatus.VALIDATED,
                            timestamp_utc=now_iso,
                            source=sm_src,
                            source_path=sm.get("dbus_object") or ns_dev,
                            driver="nvme",
                            collector_name=self.name,
                            poll_interval_ms=self.smart_interval_ms,
                        )
                    )

                # Compare against Section 3 Historical SMART Baseline when Samsung 990 PRO
                if is_990_pro:
                    b = SAMSUNG_990_PRO_BASELINE
                    written_tb = (sm.get("total_written_bytes") or 0) / 1e12
                    tbw_rated = b["rated_endurance_tbw"]
                    baseline_diff = {
                        "baseline_reference": b,
                        "deltas_since_historical_baseline": {
                            "total_read_bytes_delta": (sm["total_read_bytes"] - b["total_read_bytes_approx"]) if sm.get("total_read_bytes") is not None else None,
                            "total_written_bytes_delta": (sm["total_written_bytes"] - b["total_written_bytes_approx"]) if sm.get("total_written_bytes") is not None else None,
                            "power_cycles_delta": (sm["power_cycles"] - b["power_cycles"]) if sm.get("power_cycles") is not None else None,
                            "power_on_hours_delta": (sm["power_on_hours"] - b["power_on_hours"]) if sm.get("power_on_hours") is not None else None,
                            "unsafe_shutdowns_delta": (sm["unsafe_shutdowns"] - b["unsafe_shutdowns"]) if sm.get("unsafe_shutdowns") is not None else None,
                            "percentage_used_delta": (sm["percentage_used"] - b["percentage_used"]) if sm.get("percentage_used") is not None else None,
                            "media_errors_delta": (sm["media_errors"] - b["media_errors"]) if sm.get("media_errors") is not None else None,
                            "warning_temp_time_min_delta": (sm["warning_temp_time_min"] - b["warning_temp_time_min"]) if sm.get("warning_temp_time_min") is not None else None,
                            "critical_temp_time_min_delta": (sm["critical_temp_time_min"] - b["critical_temp_time_min"]) if sm.get("critical_temp_time_min") is not None else None,
                        },
                        "endurance_separation": {
                            "nvme_percentage_used_pct": sm.get("percentage_used"),
                            "manufacturer_rated_tbw": tbw_rated,
                            "current_written_tb_decimal": round(written_tb, 3),
                            "derived_manufacturer_tbw_consumed_pct": round((written_tb / tbw_rated) * 100.0, 2) if tbw_rated > 0 else None,
                            "note": "NVMe SMART 'Percentage Used' (firmware wear indicator) and Samsung's 1,200 TBW warranty rating are separate measurements and must not be conflated.",
                        },
                        "unsafe_shutdown_note": "Unsafe shutdown count reflects power-loss/hard-reset events without clean NVMe shutdown notification — NOT confirmed media or drive failure.",
                    }

                init_sm = self._session_initial_smart.get(cname)
                if init_sm:
                    session_diff = {
                        "session_read_bytes_increment": (sm.get("total_read_bytes") or 0) - (init_sm.get("total_read_bytes") or 0),
                        "session_written_bytes_increment": (sm.get("total_written_bytes") or 0) - (init_sm.get("total_written_bytes") or 0),
                        "session_busy_min_increment": (sm.get("controller_busy_time_min") or 0) - (init_sm.get("controller_busy_time_min") or 0),
                    }

            # 3. Live Block I/O performance for primary namespace
            for ns in c["namespaces"]:
                ns_name = ns["name"]
                perf = diskstats_live.get(ns_name, {})
                if perf:
                    for m_key, p_field, d_lbl, unit, kind in (
                        ("read_bps", "read_bytes_per_sec", f"{ns_name} Read Throughput", "B/s", MeasurementKind.DERIVED),
                        ("write_bps", "write_bytes_per_sec", f"{ns_name} Write Throughput", "B/s", MeasurementKind.DERIVED),
                        ("read_iops", "read_iops", f"{ns_name} Read IOPS", "IOPS", MeasurementKind.DERIVED),
                        ("write_iops", "write_iops", f"{ns_name} Write IOPS", "IOPS", MeasurementKind.DERIVED),
                        ("utilization_pct", "utilization_pct", f"{ns_name} Block I/O Busy Utilization", "%", MeasurementKind.DERIVED),
                        ("queue_in_flight", "queue_in_flight", f"{ns_name} Active In-Flight Requests", "reqs", MeasurementKind.DIRECT),
                        ("avg_read_wait_ms", "derived_avg_read_wait_ms", f"{ns_name} Derived Aggregate Mean Read Wait", "ms", MeasurementKind.DERIVED),
                        ("avg_write_wait_ms", "derived_avg_write_wait_ms", f"{ns_name} Derived Aggregate Mean Write Wait", "ms", MeasurementKind.DERIVED),
                    ):
                        readings.append(
                            MetricReading(
                                metric_id=f"storage.{ns_name}.{m_key}",
                                sensor_id=f"diskstats::pci:{bdf}::{ns_name}_{m_key}",
                                component_id=comp_id,
                                category=ComponentCategory.STORAGE,
                                raw_label=f"/proc/diskstats:{ns_name}:{p_field}",
                                display_label=d_lbl,
                                hardware_id=bdf,
                                raw_value=perf.get(p_field),
                                value=perf.get(p_field),
                                unit=unit,
                                measurement_kind=kind,
                                quality=QualityStatus.DERIVED if kind == MeasurementKind.DERIVED else QualityStatus.VALIDATED,
                                timestamp_utc=now_iso,
                                source="diskstats",
                                source_path="/proc/diskstats",
                                driver="nvme",
                                collector_name=self.name,
                                poll_interval_ms=self.poll_interval_ms,
                                notes=(
                                    "Aggregate interval timing estimate (delta_ms / delta_ops); NOT individual per-request latency distribution."
                                    if "wait_ms" in m_key
                                    else None
                                ),
                            )
                        )

            # Match lsblk partition tree for this controller's namespaces
            ns_names = {ns["name"] for ns in c["namespaces"]}
            blk_entries = [b for b in self._cached_lsblk if b.get("name") in ns_names]
            for b in blk_entries:
                for part in b.get("children") or []:
                    mp = part.get("mountpoint")
                    fsused = part.get("fsused")
                    fsavail = part.get("fsavail")
                    psz = part.get("size")
                    if mp and isinstance(fsused, int) and isinstance(fsavail, int) and (fsused + fsavail) > 0:
                        upct = round((fsused / (fsused + fsavail)) * 100.0, 2)
                        slug_mp = "root" if mp == "/" else mp.strip("/").replace("/", "_")
                        readings.append(
                            MetricReading(
                                metric_id=f"storage.fs.{slug_mp}.used_percent",
                                sensor_id=f"statvfs::pci:{bdf}::{part['name']}_used_pct",
                                component_id=comp_id,
                                category=ComponentCategory.STORAGE,
                                raw_label=f"{part['name']} ({mp}) fsuse%",
                                display_label=f"Filesystem {mp} ({part['name']}) Used Percentage",
                                hardware_id=bdf,
                                raw_value=upct,
                                value=upct,
                                unit="%",
                                measurement_kind=MeasurementKind.DERIVED,
                                quality=QualityStatus.DERIVED,
                                timestamp_utc=now_iso,
                                source="lsblk",
                                source_path=mp,
                                collector_name=self.name,
                                poll_interval_ms=self.fs_interval_ms,
                            )
                        )

            nvme_payload_list.append(
                {
                    "controller": {k: v for k, v in c.items() if k != "hwmon_dir"},
                    "temperatures": hw_temps,
                    "smart": sm,
                    "smartctl_direct_status": {"status": sctl_state, "detail": sctl_msg},
                    "baseline_comparison": baseline_diff,
                    "session_increments": session_diff,
                    "io_performance": {
                        ns["name"]: diskstats_live.get(ns["name"], {}) for ns in c["namespaces"]
                    },
                    "block_tree": blk_entries,
                    "ebpf_latency_histogram": {
                        "enabled": False,
                        "accessible_unprivileged": os.geteuid() == 0,
                        "note": "Per-request block latency histograms require CAP_BPF + CAP_PERFMON (eBPF biolatency) and add per-I/O kprobe/tracepoint overhead; disabled by default in least-privilege mode.",
                    },
                }
            )

        self._registry.set_subsystem_payload(
            "storage",
            {
                "timestamp_utc": now_iso,
                "nvme_devices": nvme_payload_list,
                "all_block_devices": self._cached_lsblk,
            },
        )

        return comps, readings
