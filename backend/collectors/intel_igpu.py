"""Intel Alder Lake-P UHD Integrated Graphics Collector (i915 / DRM / fdinfo — Section 8)."""
from __future__ import annotations

import asyncio
import glob
import os
import shutil
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from ..identity import build_stable_sensor_id, utc_now_iso
from ..models import (
    AvailabilityStatus,
    CollectionStatus,
    ComponentCategory,
    ComponentDescriptor,
    MeasurementKind,
    MetricReading,
    QualityStatus,
    ThresholdSource,
)
from ..registry import SensorRegistry
from .base import BaseCollector, read_sysfs_int, read_sysfs_str


def _parse_mem_kib_field(val_str: str) -> int:
    """Parse fdinfo memory value like '3288 KiB' or '0' into exact bytes."""
    parts = val_str.strip().split()
    if not parts:
        return 0
    try:
        num = int(parts[0])
    except ValueError:
        return 0
    if len(parts) >= 2:
        unit = parts[1].lower()
        if unit == "kib":
            return num * 1024
        if unit == "mib":
            return num * 1024 * 1024
        if unit == "gib":
            return num * 1024 * 1024 * 1024
    return num


class IntelIgpuCollector(BaseCollector):
    name = "intel_igpu"
    default_timeout_sec = 5.0

    def __init__(self, registry: SensorRegistry, poll_interval_ms: int = 1500) -> None:
        super().__init__(poll_interval_ms=poll_interval_ms)
        self._registry = registry
        self._prev_rc6: Optional[Tuple[int, float]] = None
        # client_id -> {engine_name: cumulative_ns}
        self._prev_client_engines: Dict[str, Dict[str, int]] = {}
        self._prev_fdinfo_mono: Optional[float] = None

    def _discover_intel_drm_card(self) -> Optional[Dict[str, Any]]:
        for card in sorted(glob.glob("/sys/class/drm/card*")):
            base = os.path.basename(card)
            if "-" in base or not base[4:].isdigit():
                continue
            ven, _ = read_sysfs_str(f"{card}/device/vendor")
            if ven != "0x8086":
                continue
            dev_id, _ = read_sysfs_str(f"{card}/device/device")
            sub_ven, _ = read_sysfs_str(f"{card}/device/subsystem_vendor")
            sub_dev, _ = read_sysfs_str(f"{card}/device/subsystem_device")
            rev, _ = read_sysfs_str(f"{card}/device/revision")
            drv_link = f"{card}/device/driver"
            bound_driver = (
                os.path.basename(os.path.realpath(drv_link))
                if os.path.exists(drv_link)
                else "unbound"
            )
            pci_bdf = os.path.basename(os.path.realpath(f"{card}/device"))
            return {
                "card_name": base,
                "card_path": card,
                "pci_bdf": pci_bdf,
                "vendor_id": ven,
                "device_id": dev_id,
                "pci_id": f"{(ven or '')[2:]}:{(dev_id or '')[2:]}",
                "subsystem_id": f"{(sub_ven or '')[2:]}:{(sub_dev or '')[2:]}",
                "revision": rev,
                "bound_driver": bound_driver,
            }
        return None

    def _scan_accessible_drm_fdinfo(
        self, target_driver: str, target_bdf: str
    ) -> Tuple[Dict[str, Dict[str, int]], List[Dict[str, Any]], int]:
        """
        Scan /proc/<pid>/fdinfo/* for accessible DRM clients bound to target Intel iGPU.
        Deduplicates by drm-client-id so multiple duplicated file descriptors are never double-counted!
        Returns (client_engines_ns_by_client_id, per_process_clients, inaccessible_pids_count).
        """
        seen_clients: Set[str] = set()
        client_engines: Dict[str, Dict[str, int]] = {}
        proc_agg: Dict[int, Dict[str, Any]] = {}
        inaccessible_pids = 0

        for entry in os.listdir("/proc"):
            if not entry.isdigit():
                continue
            pid = int(entry)
            fdinfo_dir = f"/proc/{pid}/fdinfo"
            try:
                fds = os.listdir(fdinfo_dir)
            except PermissionError:
                inaccessible_pids += 1
                continue
            except OSError:
                continue

            for fd in fds:
                try:
                    with open(f"{fdinfo_dir}/{fd}", "r", encoding="utf-8", errors="replace") as f:
                        head = f.read(2048)
                except OSError:
                    continue
                if "drm-driver:" not in head:
                    continue

                kv: Dict[str, str] = {}
                for line in head.splitlines():
                    if ":" in line:
                        k, v = line.split(":", 1)
                        kv[k.strip()] = v.strip()

                if kv.get("drm-driver") != target_driver:
                    continue
                if kv.get("drm-pdev") and kv["drm-pdev"] != target_bdf:
                    continue

                cid = kv.get("drm-client-id")
                if not cid or cid in seen_clients:
                    continue
                seen_clients.add(cid)

                eng_ns: Dict[str, int] = {}
                for ek, ename in (
                    ("drm-engine-render", "render"),
                    ("drm-engine-copy", "copy"),
                    ("drm-engine-video", "video"),
                    ("drm-engine-video-enhance", "video_enhance"),
                ):
                    if ek in kv:
                        raw_ns = kv[ek].split()[0]
                        if raw_ns.isdigit():
                            eng_ns[ename] = int(raw_ns)
                client_engines[cid] = eng_ns

                tot_sys = _parse_mem_kib_field(kv.get("drm-total-system0", "0"))
                res_sys = _parse_mem_kib_field(kv.get("drm-resident-system0", "0"))
                shr_sys = _parse_mem_kib_field(kv.get("drm-shared-system0", "0"))
                act_sys = _parse_mem_kib_field(kv.get("drm-active-system0", "0"))
                pur_sys = _parse_mem_kib_field(kv.get("drm-purgeable-system0", "0"))
                stl_tot = _parse_mem_kib_field(kv.get("drm-total-stolen-system0", "0"))
                stl_res = _parse_mem_kib_field(kv.get("drm-resident-stolen-system0", "0"))

                p_rec = proc_agg.get(pid)
                if p_rec is None:
                    comm, _ = read_sysfs_str(f"/proc/{pid}/comm")
                    p_rec = {
                        "pid": pid,
                        "name": comm or f"pid-{pid}",
                        "client_ids": [cid],
                        "shared_system_total_bytes": tot_sys,
                        "shared_system_resident_bytes": res_sys,
                        "shared_system_shared_bytes": shr_sys,
                        "shared_system_active_bytes": act_sys,
                        "shared_system_purgeable_bytes": pur_sys,
                        "stolen_total_bytes": stl_tot,
                        "stolen_resident_bytes": stl_res,
                        "engine_ns": dict(eng_ns),
                    }
                    proc_agg[pid] = p_rec
                else:
                    p_rec["client_ids"].append(cid)
                    p_rec["shared_system_total_bytes"] += tot_sys
                    p_rec["shared_system_resident_bytes"] += res_sys
                    p_rec["shared_system_shared_bytes"] += shr_sys
                    p_rec["shared_system_active_bytes"] += act_sys
                    p_rec["shared_system_purgeable_bytes"] += pur_sys
                    p_rec["stolen_total_bytes"] += stl_tot
                    p_rec["stolen_resident_bytes"] += stl_res
                    for k, v in eng_ns.items():
                        p_rec["engine_ns"][k] = p_rec["engine_ns"].get(k, 0) + v

        clients_list = sorted(
            proc_agg.values(),
            key=lambda x: x["shared_system_resident_bytes"] + x["shared_system_total_bytes"],
            reverse=True,
        )
        return client_engines, clients_list, inaccessible_pids

    async def collect(self) -> Tuple[List[ComponentDescriptor], List[MetricReading]]:
        now_iso = utc_now_iso()
        now_mono = time.monotonic()
        info = self._discover_intel_drm_card()
        if info is None:
            return [], []

        comp_id = "gpu-intel-0"
        card_path = info["card_path"]
        bdf = info["pci_bdf"]
        driver = info["bound_driver"]

        # Verify loaded state of 'xe' vs 'i915' in /proc/modules (Section 2 & 8!)
        modules_txt, _ = read_sysfs_str("/proc/modules")
        loaded_mods = {ln.split()[0] for ln in (modules_txt or "").splitlines() if ln.strip()}
        xe_loaded = "xe" in loaded_mods
        i915_loaded = "i915" in loaded_mods

        # Enumerate hardware engines exposed in sysfs
        hw_engines: List[Dict[str, Any]] = []
        for ed in sorted(glob.glob(f"{card_path}/engine/*")):
            ename, _ = read_sysfs_str(f"{ed}/name")
            eclass, _ = read_sysfs_int(f"{ed}/class")
            caps, _ = read_sysfs_str(f"{ed}/capabilities")
            if ename:
                hw_engines.append(
                    {"name": ename, "class": eclass, "capabilities": caps or "standard"}
                )

        gt_dir = f"{card_path}/gt/gt0"
        act_mhz, _ = read_sysfs_int(f"{gt_dir}/rps_act_freq_mhz")
        cur_mhz, _ = read_sysfs_int(f"{gt_dir}/rps_cur_freq_mhz")
        req_mhz, _ = read_sysfs_int(f"{gt_dir}/punit_req_freq_mhz")
        min_mhz, _ = read_sysfs_int(f"{gt_dir}/rps_min_freq_mhz")
        max_mhz, _ = read_sysfs_int(f"{gt_dir}/rps_max_freq_mhz")
        boost_mhz, _ = read_sysfs_int(f"{gt_dir}/rps_boost_freq_mhz")
        rp0_mhz, _ = read_sysfs_int(f"{gt_dir}/rps_RP0_freq_mhz")
        rp1_mhz, _ = read_sysfs_int(f"{gt_dir}/rps_RP1_freq_mhz")
        rpn_mhz, _ = read_sysfs_int(f"{gt_dir}/rps_RPn_freq_mhz")
        rc6_ms, _ = read_sysfs_int(f"{gt_dir}/rc6_residency_ms")
        slpc_prof, _ = read_sysfs_str(f"{gt_dir}/slpc_power_profile")

        # Hardware throttle flags
        throttle_flags: Dict[str, Optional[int]] = {}
        active_throttles: List[str] = []
        for tf in sorted(glob.glob(f"{gt_dir}/throttle_reason_*")):
            tkey = os.path.basename(tf).replace("throttle_reason_", "")
            tv, _ = read_sysfs_int(tf)
            throttle_flags[tkey] = tv
            if tkey != "status" and tv == 1:
                active_throttles.append(tkey)

        # RC6 residency & derived hardware-wide GT busyness %
        rc6_pct: Optional[float] = None
        gt_busy_derived_pct: Optional[float] = None
        if rc6_ms is not None:
            if self._prev_rc6 is not None:
                dt_ms = (now_mono - self._prev_rc6[1]) * 1000.0
                d_rc6 = rc6_ms - self._prev_rc6[0]
                if dt_ms > 50.0 and d_rc6 >= 0:
                    rc6_pct = round(max(0.0, min(100.0, (d_rc6 / dt_ms) * 100.0)), 2)
                    gt_busy_derived_pct = round(max(0.0, min(100.0, 100.0 - rc6_pct)), 2)
            self._prev_rc6 = (rc6_ms, now_mono)

        # Unprivileged fdinfo engine deltas & shared system memory (offloaded to worker thread to keep event loop sub-1ms)
        client_engines, clients_list, inacc_pids = await asyncio.to_thread(
            self._scan_accessible_drm_fdinfo, driver, bdf
        )
        engine_busy_pct: Dict[str, Optional[float]] = {
            "render": None,
            "copy": None,
            "video": None,
            "video_enhance": None,
        }
        if self._prev_fdinfo_mono is not None:
            dt_ns = (now_mono - self._prev_fdinfo_mono) * 1e9
            if dt_ns > 50_000_000:
                for ename in engine_busy_pct:
                    total_delta_ns = 0
                    for cid, emap in client_engines.items():
                        if cid in self._prev_client_engines and ename in emap:
                            prev_ns = self._prev_client_engines[cid].get(ename, 0)
                            if emap[ename] >= prev_ns:
                                total_delta_ns += emap[ename] - prev_ns
                    engine_busy_pct[ename] = round(
                        max(0.0, min(100.0, (total_delta_ns / dt_ns) * 100.0)), 2
                    )
        self._prev_client_engines = client_engines
        self._prev_fdinfo_mono = now_mono

        total_shared_res_bytes = sum(c["shared_system_resident_bytes"] for c in clients_list)
        total_shared_alloc_bytes = sum(c["shared_system_total_bytes"] for c in clients_list)
        total_stolen_res_bytes = sum(c["stolen_resident_bytes"] for c in clients_list)

        paranoid, _ = read_sysfs_int("/proc/sys/kernel/perf_event_paranoid")
        has_igt = shutil.which("intel_gpu_top") is not None

        comp_meta = {
            **info,
            "model_name": "Intel Alder Lake-P GT1 [UHD Graphics]",
            "xe_module_loaded_in_kernel": xe_loaded,
            "i915_module_loaded_in_kernel": i915_loaded,
            "driver_binding_note": (
                f"Device {bdf} is actively bound to '{driver}'. "
                + (
                    "Note: 'xe' kernel module is also loaded in memory (/proc/modules) but is NOT bound to this GPU."
                    if xe_loaded and driver == "i915"
                    else ""
                )
            ),
            "hardware_engines": hw_engines,
            "rp0_freq_mhz": rp0_mhz,
            "rp1_freq_mhz": rp1_mhz,
            "rpn_freq_mhz": rpn_mhz,
            "min_freq_mhz": min_mhz,
            "max_freq_mhz": max_mhz,
            "boost_freq_mhz": boost_mhz,
            "slpc_power_profile": slpc_prof,
            "perf_event_paranoid": paranoid,
            "intel_gpu_top_installed": has_igt,
        }

        comp = ComponentDescriptor(
            component_id=comp_id,
            category=ComponentCategory.INTEL_IGPU,
            name="Intel Alder Lake-P GT1 [UHD Graphics]",
            vendor="Intel Corporation",
            model="Alder Lake-P GT1 UHD Graphics",
            driver=driver,
            bus_address=bdf,
            device_path=os.path.realpath(card_path),
            hardware_ids={"pci_id": info["pci_id"], "subsystem_id": info["subsystem_id"]},
            discovered_at_utc=now_iso,
            updated_at_utc=now_iso,
            metadata=comp_meta,
        )

        readings: List[MetricReading] = []

        def emit_gt(
            metric_id: str,
            chan: str,
            raw_lbl: str,
            disp_lbl: str,
            val: Any,
            unit: str,
            path: str,
            kind: MeasurementKind = MeasurementKind.DIRECT,
            notes: Optional[str] = None,
        ) -> None:
            sid, prov = build_stable_sensor_id("drm_i915", card_path, driver, chan)
            readings.append(
                MetricReading(
                    metric_id=metric_id,
                    sensor_id=sid,
                    component_id=comp_id,
                    category=ComponentCategory.INTEL_IGPU,
                    raw_label=raw_lbl,
                    display_label=disp_lbl,
                    chip_name="Alder Lake-P GT1",
                    hardware_id=bdf,
                    raw_value=val,
                    value=val,
                    unit=unit,
                    measurement_kind=kind,
                    quality=(
                        QualityStatus.DERIVED
                        if kind == MeasurementKind.DERIVED
                        else QualityStatus.VALIDATED
                    ),
                    timestamp_utc=now_iso,
                    source=driver,
                    source_path=path,
                    driver=driver,
                    collector_name=self.name,
                    poll_interval_ms=self.poll_interval_ms,
                    is_provisional_id=prov,
                    notes=notes,
                )
            )

        emit_gt(
            "intel_igpu.frequency.actual_mhz",
            "rps_act_freq_mhz",
            "gt0/rps_act_freq_mhz",
            "Intel iGPU Actual GT Frequency",
            act_mhz,
            "MHz",
            f"{gt_dir}/rps_act_freq_mhz",
        )
        emit_gt(
            "intel_igpu.frequency.requested_mhz",
            "rps_cur_freq_mhz",
            "gt0/rps_cur_freq_mhz",
            "Intel iGPU Driver Requested Frequency",
            cur_mhz,
            "MHz",
            f"{gt_dir}/rps_cur_freq_mhz",
        )
        emit_gt(
            "intel_igpu.frequency.punit_req_mhz",
            "punit_req_freq_mhz",
            "gt0/punit_req_freq_mhz",
            "Intel iGPU P-Unit Requested Frequency",
            req_mhz,
            "MHz",
            f"{gt_dir}/punit_req_freq_mhz",
        )
        emit_gt(
            "intel_igpu.rc6.residency_ms",
            "rc6_residency_ms",
            "gt0/rc6_residency_ms",
            "Intel iGPU RC6 Idle Residency (Cumulative)",
            rc6_ms,
            "ms",
            f"{gt_dir}/rc6_residency_ms",
            kind=MeasurementKind.CUMULATIVE,
        )
        emit_gt(
            "intel_igpu.rc6.residency_pct",
            "rc6_residency_pct",
            "delta(rc6_residency_ms)/dt",
            "Intel iGPU RC6 Power-Save Residency",
            rc6_pct,
            "%",
            f"{gt_dir}/rc6_residency_ms",
            kind=MeasurementKind.DERIVED,
            notes="Derived from hardware RC6 residency counter delta over sampling interval.",
        )
        emit_gt(
            "intel_igpu.utilization.gt_active_derived_pct",
            "gt_active_pct",
            "100 - delta(rc6_residency_ms)/dt",
            "Intel iGPU Hardware GT Active Time (100% - RC6%)",
            gt_busy_derived_pct,
            "%",
            f"{gt_dir}/rc6_residency_ms",
            kind=MeasurementKind.DERIVED,
            notes="Derived hardware-wide GT non-RC6 active residency percentage.",
        )

        # Per-engine fdinfo activity
        for ename, hw_tag, disp in (
            ("render", "rcs0", "Intel iGPU Render/3D Engine (rcs0) User-Client Busy"),
            ("copy", "bcs0", "Intel iGPU Blitter/Copy Engine (bcs0) User-Client Busy"),
            ("video", "vcs0", "Intel iGPU Video Codec Engine (vcs0) User-Client Busy"),
            ("video_enhance", "vecs0", "Intel iGPU Video Enhance Engine (vecs0) User-Client Busy"),
        ):
            emit_gt(
                f"intel_igpu.engine.{ename}.busy_pct",
                f"fdinfo_engine_{hw_tag}",
                f"drm-engine-{ename.replace('_', '-')}",
                disp,
                engine_busy_pct[ename],
                "%",
                "/proc/*/fdinfo/*",
                kind=MeasurementKind.DERIVED,
                notes="Derived from cumulative nanosecond deltas across deduplicated drm-client-id entries of accessible user processes.",
            )

        # Shared system memory semantics (Section 8!)
        emit_gt(
            "intel_igpu.memory.shared_resident_bytes",
            "drm_resident_system0",
            "sum(drm-resident-system0)",
            "Intel iGPU Resident Shared System RAM (User DRM Clients)",
            total_shared_res_bytes,
            "B",
            "/proc/*/fdinfo/*",
            kind=MeasurementKind.DERIVED,
            notes="Shared system DDR5 RAM resident for accessible DRM clients — NOT dedicated GDDR VRAM.",
        )
        emit_gt(
            "intel_igpu.memory.shared_allocated_bytes",
            "drm_total_system0",
            "sum(drm-total-system0)",
            "Intel iGPU Allocated Shared System RAM Buffer Objects",
            total_shared_alloc_bytes,
            "B",
            "/proc/*/fdinfo/*",
            kind=MeasurementKind.DERIVED,
            notes="Total GEM buffer objects allocated in shared system RAM across accessible DRM clients.",
        )
        emit_gt(
            "intel_igpu.memory.stolen_resident_bytes",
            "drm_resident_stolen_system0",
            "sum(drm-resident-stolen-system0)",
            "Intel iGPU Hardware-Reserved Stolen Memory Resident (Clients)",
            total_stolen_res_bytes,
            "B",
            "/proc/*/fdinfo/*",
            kind=MeasurementKind.DERIVED,
            notes="Client buffer residency in BIOS-reserved stolen memory.",
        )

        # Throttle status
        sid_th, _ = build_stable_sensor_id("drm_i915", card_path, driver, "throttle_reason_status")
        readings.append(
            MetricReading(
                metric_id="intel_igpu.throttle.status",
                sensor_id=sid_th,
                component_id=comp_id,
                category=ComponentCategory.INTEL_IGPU,
                raw_label="gt0/throttle_reason_status",
                display_label="Intel iGPU Hardware Throttle Status",
                chip_name="Alder Lake-P GT1",
                hardware_id=bdf,
                raw_value=throttle_flags.get("status"),
                value=throttle_flags.get("status"),
                unit="flag",
                measurement_kind=MeasurementKind.DIRECT,
                quality=QualityStatus.VALIDATED,
                timestamp_utc=now_iso,
                source=driver,
                source_path=f"{gt_dir}/throttle_reason_status",
                driver=driver,
                collector_name=self.name,
                poll_interval_ms=self.poll_interval_ms,
                warning_threshold=1.0,
                threshold_source=ThresholdSource.HARDWARE_DEFINED,
            )
        )

        # Explicitly register kernel-wide i915 PMU (intel_gpu_top) permission boundary
        if not has_igt or (paranoid is not None and paranoid > 2):
            sid_pmu, _ = build_stable_sensor_id("pmu_i915", card_path, driver, "pmu_global_engines")
            readings.append(
                MetricReading(
                    metric_id="intel_igpu.pmu.global_busy_pct",
                    sensor_id=sid_pmu,
                    component_id=comp_id,
                    category=ComponentCategory.INTEL_IGPU,
                    raw_label="i915 PMU perf_event_open",
                    display_label="Intel iGPU Kernel-Global PMU Counter (intel_gpu_top)",
                    chip_name="Alder Lake-P GT1",
                    hardware_id=bdf,
                    raw_value=None,
                    value=None,
                    unit="%",
                    measurement_kind=MeasurementKind.DIRECT,
                    availability_status=AvailabilityStatus.INACCESSIBLE,
                    collection_status=CollectionStatus.PERMISSION_DENIED,
                    quality=QualityStatus.VALIDATED,
                    timestamp_utc=now_iso,
                    source="i915_pmu",
                    source_path="/sys/bus/event_source/devices/i915",
                    driver=driver,
                    collector_name=self.name,
                    poll_interval_ms=self.poll_interval_ms,
                    permission_required=f"CAP_PERFMON / root (kernel.perf_event_paranoid={paranoid}); intel_gpu_top installed={has_igt}",
                    remediation_hint="Unprivileged monitoring already works via /proc/<pid>/fdinfo + sysfs rc6_residency_ms. For global PMU: sudo apt install intel-gpu-tools && CAP_PERFMON.",
                    error_detail=f"Restricted by kernel.perf_event_paranoid={paranoid} (and intel_gpu_top={'installed' if has_igt else 'not installed'})",
                )
            )

        self._registry.set_subsystem_payload(
            "intel_igpu",
            {
                "timestamp_utc": now_iso,
                "static": comp_meta,
                "frequencies_mhz": {
                    "actual": act_mhz,
                    "requested": cur_mhz,
                    "punit_requested": req_mhz,
                    "min": min_mhz,
                    "max": max_mhz,
                    "boost": boost_mhz,
                    "rp0": rp0_mhz,
                    "rp1": rp1_mhz,
                    "rpn": rpn_mhz,
                },
                "activity": {
                    "rc6_residency_ms": rc6_ms,
                    "rc6_residency_pct": rc6_pct,
                    "gt_active_derived_pct": gt_busy_derived_pct,
                    "engines_user_fdinfo_pct": engine_busy_pct,
                },
                "shared_memory": {
                    "semantics_note": "Intel UHD Graphics shares system DDR5 memory rather than dedicated GDDR VRAM. Figures below reflect live GEM buffer allocations across accessible user DRM clients.",
                    "shared_resident_bytes": total_shared_res_bytes,
                    "shared_allocated_bytes": total_shared_alloc_bytes,
                    "stolen_resident_bytes": total_stolen_res_bytes,
                    "accessible_drm_clients_count": len(seen_clients_ids := [cid for c in clients_list for cid in c["client_ids"]]),
                    "inaccessible_other_user_pids": inacc_pids,
                },
                "throttling": {
                    "flags": throttle_flags,
                    "active_reasons": active_throttles,
                },
                "clients": clients_list,
            },
        )

        return [comp], readings
