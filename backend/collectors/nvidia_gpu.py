"""NVIDIA RTX 3060 Laptop GPU Persistent NVML Collector with Capability Matrix (Section 7)."""
from __future__ import annotations

import os
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..identity import utc_now_iso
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
from .base import BaseCollector, read_sysfs_str, run_readonly_command

try:
    import pynvml  # type: ignore

    HAS_PYNVML = True
except ImportError:
    pynvml = None  # type: ignore
    HAS_PYNVML = False


THROTTLE_REASONS_MAP: List[Tuple[int, str, bool]] = [
    # (bitmask, name, is_adverse_throttle)
    (0x0000000000000001, "GpuIdle", False),
    (0x0000000000000002, "ApplicationsClocksSetting", False),
    (0x0000000000000004, "SwPowerCap", True),
    (0x0000000000000008, "HwSlowdown", True),
    (0x0000000000000010, "SyncBoost", False),
    (0x0000000000000020, "SwThermalSlowdown", True),
    (0x0000000000000040, "HwThermalSlowdown", True),
    (0x0000000000000080, "HwPowerBrakeSlowdown", True),
    (0x0000000000000100, "DisplayClockSetting", False),
]


def _classify_gpu_workload(comm: str, cmdline: str) -> str:
    low = f"{comm} {cmdline}".lower()
    if "ollama" in low:
        return "Ollama LLM Runtime"
    if "lmstudio" in low or "llama" in low:
        return "Local LLM Inference"
    if "vllm" in low:
        return "vLLM Serving"
    if "torch" in low or "pytorch" in low:
        return "PyTorch / CUDA"
    if "tensorflow" in low:
        return "TensorFlow"
    if "python" in low or "jupyter" in low or "ipykernel" in low:
        return "Python / Compute"
    if "gnome-shell" in low or "mutter" in low or "xorg" in low or "xwayland" in low or "gnome-remote" in low:
        return "Desktop Compositor / Display"
    if "firefox" in low or "zen" in low or "chrome" in low or "chromium" in low or "antigravity" in low:
        return "Hardware-Accelerated App"
    if "steam" in low or "wine" in low or "proton" in low or "vulkan" in low:
        return "Gaming / Graphics"
    return "GPU Client"


class NvidiaGpuCollector(BaseCollector):
    name = "nvidia_gpu"
    default_timeout_sec = 5.0

    def __init__(self, registry: SensorRegistry, poll_interval_ms: int = 1000) -> None:
        super().__init__(poll_interval_ms=poll_interval_ms)
        self._registry = registry
        self._nvml_active = False
        self._handle: Any = None
        self._last_proc_sample_ts_us = 0
        self._static_meta: Dict[str, Any] = {}
        self._capability_matrix: Dict[str, Dict[str, Any]] = {}

    async def initialize(self) -> None:
        if not HAS_PYNVML:
            return
        try:
            pynvml.nvmlInit()
            count = pynvml.nvmlDeviceGetCount()
            if count > 0:
                self._handle = pynvml.nvmlDeviceGetHandleByIndex(0)
                self._nvml_active = True
                self._probe_static_and_capabilities()
        except Exception:
            self._nvml_active = False
            self._handle = None

    async def shutdown(self) -> None:
        if self._nvml_active and HAS_PYNVML:
            try:
                pynvml.nvmlShutdown()
            except Exception:
                pass
            self._nvml_active = False
            self._handle = None

    def _safe_nvml(self, key: str, fn: Callable[[], Any]) -> Tuple[Any, Optional[str], str]:
        """
        Execute an NVML call, recording capability support & failure reason.
        Returns (result_or_none, error_message_or_none, status_tag).
        """
        try:
            val = fn()
            self._capability_matrix[key] = {"supported": True, "source": "pynvml", "error": None}
            return val, None, "ok"
        except Exception as exc:
            ename = exc.__class__.__name__
            msg = f"{ename}: {exc}"
            if "NotSupported" in ename or "NotSupported" in str(exc):
                tag = "unsupported"
            elif "NoPermission" in ename or "Permission" in str(exc):
                tag = "permission_denied"
            elif "NotFound" in ename:
                tag = "not_found"
            else:
                tag = "error"
            self._capability_matrix[key] = {
                "supported": tag not in ("unsupported",),
                "source": "pynvml",
                "error": msg,
            }
            return None, msg, tag

    def _probe_static_and_capabilities(self) -> None:
        h = self._handle
        if h is None:
            return
        name, _, _ = self._safe_nvml("device_name", lambda: pynvml.nvmlDeviceGetName(h))
        uuid_s, _, _ = self._safe_nvml("uuid", lambda: pynvml.nvmlDeviceGetUUID(h))
        pci_info, _, _ = self._safe_nvml("pci_info", lambda: pynvml.nvmlDeviceGetPciInfo(h))
        drv_ver, _, _ = self._safe_nvml("driver_version", lambda: pynvml.nvmlSystemGetDriverVersion())
        nvml_ver, _, _ = self._safe_nvml("nvml_version", lambda: pynvml.nvmlSystemGetNVMLVersion())
        vbios, _, _ = self._safe_nvml("vbios_version", lambda: pynvml.nvmlDeviceGetVbiosVersion(h))
        cuda_ver, _, _ = self._safe_nvml(
            "cuda_driver_version", lambda: pynvml.nvmlSystemGetCudaDriverVersion_v2()
        )
        max_gfx, _, _ = self._safe_nvml(
            "max_clock_graphics", lambda: pynvml.nvmlDeviceGetMaxClockInfo(h, pynvml.NVML_CLOCK_GRAPHICS)
        )
        max_sm, _, _ = self._safe_nvml(
            "max_clock_sm", lambda: pynvml.nvmlDeviceGetMaxClockInfo(h, pynvml.NVML_CLOCK_SM)
        )
        max_mem, _, _ = self._safe_nvml(
            "max_clock_mem", lambda: pynvml.nvmlDeviceGetMaxClockInfo(h, pynvml.NVML_CLOCK_MEM)
        )
        t_slow, _, _ = self._safe_nvml(
            "temp_threshold_slowdown",
            lambda: pynvml.nvmlDeviceGetTemperatureThreshold(h, pynvml.NVML_TEMPERATURE_THRESHOLD_SLOWDOWN),
        )
        t_shut, _, _ = self._safe_nvml(
            "temp_threshold_shutdown",
            lambda: pynvml.nvmlDeviceGetTemperatureThreshold(h, pynvml.NVML_TEMPERATURE_THRESHOLD_SHUTDOWN),
        )
        t_max, _, _ = self._safe_nvml(
            "temp_threshold_gpu_max",
            lambda: pynvml.nvmlDeviceGetTemperatureThreshold(h, pynvml.NVML_TEMPERATURE_THRESHOLD_GPU_MAX),
        )
        pwr_constraints, _, _ = self._safe_nvml(
            "power_limit_constraints", lambda: pynvml.nvmlDeviceGetPowerManagementLimitConstraints(h)
        )
        pcie_gen_max, _, _ = self._safe_nvml(
            "pcie_gen_max", lambda: pynvml.nvmlDeviceGetMaxPcieLinkGeneration(h)
        )
        pcie_width_max, _, _ = self._safe_nvml(
            "pcie_width_max", lambda: pynvml.nvmlDeviceGetMaxPcieLinkWidth(h)
        )

        bus_id = (
            pci_info.busId.decode("utf-8", errors="replace")
            if pci_info and isinstance(pci_info.busId, bytes)
            else (str(pci_info.busId) if pci_info else "0000:01:00.0")
        )
        # Normalize 00000000:01:00.0 -> 0000:01:00.0
        if bus_id.startswith("00000000:"):
            bus_id = bus_id[4:]

        # Check root port max link width in sysfs (explains x8 active width on Dell G15 5520!)
        rp_max_width, _ = read_sysfs_str("/sys/bus/pci/devices/0000:00:01.0/max_link_width")

        cuda_str = (
            f"{cuda_ver // 1000}.{(cuda_ver % 1000) // 10}" if isinstance(cuda_ver, int) else None
        )

        self._static_meta = {
            "name": name or "NVIDIA GeForce RTX 3060 Laptop GPU",
            "architecture": "Ampere (GA106M)",
            "uuid": uuid_s,
            "pci_bus_id": bus_id.lower(),
            "pci_device_id": "10de:2560",
            "driver_version": drv_ver,
            "nvml_version": nvml_ver,
            "cuda_version": cuda_str,
            "vbios_version": vbios,
            "max_clock_graphics_mhz": max_gfx,
            "max_clock_sm_mhz": max_sm,
            "max_clock_mem_mhz": max_mem,
            "temp_slowdown_c": t_slow,
            "temp_shutdown_c": t_shut,
            "temp_gpu_max_c": t_max,
            "power_min_limit_w": round(pwr_constraints[0] / 1000.0, 1) if pwr_constraints else None,
            "power_max_limit_w": round(pwr_constraints[1] / 1000.0, 1) if pwr_constraints else None,
            "gpu_max_pcie_gen": pcie_gen_max,
            "gpu_max_pcie_width": pcie_width_max,
            "host_root_port_max_pcie_width": int(rp_max_width) if (rp_max_width and rp_max_width.isdigit()) else None,
        }

    async def collect(self) -> Tuple[List[ComponentDescriptor], List[MetricReading]]:
        if not self._nvml_active:
            await self.initialize()
        if not self._nvml_active or self._handle is None:
            return await self._collect_smi_fallback()

        now_iso = utc_now_iso()
        h = self._handle
        comp_id = "gpu-nvidia-0"
        hw_anchor = self._static_meta.get("uuid") or self._static_meta.get("pci_bus_id") or "nvidia0"
        bus_id = self._static_meta.get("pci_bus_id") or "0000:01:00.0"

        comp = ComponentDescriptor(
            component_id=comp_id,
            category=ComponentCategory.NVIDIA_GPU,
            name=self._static_meta.get("name", "NVIDIA GeForce RTX 3060 Laptop GPU"),
            vendor="NVIDIA Corporation",
            model=self._static_meta.get("name"),
            driver=f"nvidia ({self._static_meta.get('driver_version')})",
            bus_address=bus_id,
            device_path=f"/sys/bus/pci/devices/{bus_id}",
            hardware_ids={
                "pci_id": "10de:2560",
                "uuid": str(self._static_meta.get("uuid") or ""),
                "vbios": str(self._static_meta.get("vbios_version") or ""),
            },
            discovered_at_utc=now_iso,
            updated_at_utc=now_iso,
            metadata=self._static_meta,
        )

        readings: List[MetricReading] = []

        def emit(
            metric_id: str,
            chan: str,
            raw_lbl: str,
            disp_lbl: str,
            val: Any,
            unit: str,
            kind: MeasurementKind = MeasurementKind.DIRECT,
            status_tag: str = "ok",
            err_msg: Optional[str] = None,
            raw_val: Any = None,
            warn_t: Optional[float] = None,
            crit_t: Optional[float] = None,
            t_src: Optional[ThresholdSource] = None,
            notes: Optional[str] = None,
        ) -> None:
            if status_tag == "ok" and val is not None:
                avail = AvailabilityStatus.AVAILABLE
                coll = CollectionStatus.SUCCESS
            elif status_tag == "unsupported":
                avail = AvailabilityStatus.UNSUPPORTED
                coll = CollectionStatus.UNSUPPORTED_OPERATION
                val = None
            elif status_tag == "permission_denied":
                avail = AvailabilityStatus.INACCESSIBLE
                coll = CollectionStatus.PERMISSION_DENIED
                val = None
            else:
                avail = AvailabilityStatus.AVAILABLE
                coll = CollectionStatus.COLLECTION_ERROR
                val = None

            qual = (
                QualityStatus.DERIVED
                if kind == MeasurementKind.DERIVED
                else QualityStatus.VALIDATED
            )

            readings.append(
                MetricReading(
                    metric_id=metric_id,
                    sensor_id=f"nvml::{hw_anchor}::{chan}",
                    component_id=comp_id,
                    category=ComponentCategory.NVIDIA_GPU,
                    raw_label=raw_lbl,
                    display_label=disp_lbl,
                    chip_name="GA106M",
                    hardware_id=hw_anchor,
                    raw_value=raw_val if raw_val is not None else val,
                    value=val,
                    unit=unit,
                    measurement_kind=kind,
                    availability_status=avail,
                    collection_status=coll,
                    quality=qual,
                    timestamp_utc=now_iso,
                    source="pynvml",
                    source_path=f"nvml:{bus_id}:{chan}",
                    driver="nvidia",
                    collector_name=self.name,
                    poll_interval_ms=self.poll_interval_ms,
                    warning_threshold=warn_t,
                    critical_threshold=crit_t,
                    threshold_source=t_src,
                    error_detail=err_msg,
                    notes=notes,
                )
            )

        # 1. Utilization: Compute vs Memory-Interface vs Encoder vs Decoder (strictly separate!)
        util, u_err, u_tag = self._safe_nvml("utilization_rates", lambda: pynvml.nvmlDeviceGetUtilizationRates(h))
        emit(
            "nvidia.utilization.gpu",
            "utilization.gpu",
            "nvmlDeviceGetUtilizationRates.gpu",
            "NVIDIA GPU Compute/SM Utilization",
            float(util.gpu) if util is not None else None,
            "%",
            status_tag=u_tag,
            err_msg=u_err,
            notes="Percent of time over past sample period during which one or more GPU kernels were executing.",
        )
        emit(
            "nvidia.utilization.memory_interface",
            "utilization.memory_bus",
            "nvmlDeviceGetUtilizationRates.memory",
            "NVIDIA GDDR6 Memory-Interface Bus Activity",
            float(util.memory) if util is not None else None,
            "%",
            status_tag=u_tag,
            err_msg=u_err,
            notes="Memory controller read/write bus busyness — NOT VRAM capacity allocation.",
        )

        enc, enc_err, enc_tag = self._safe_nvml("encoder_util", lambda: pynvml.nvmlDeviceGetEncoderUtilization(h))
        emit(
            "nvidia.utilization.encoder",
            "utilization.encoder",
            "nvmlDeviceGetEncoderUtilization",
            "NVIDIA NVENC Encoder Utilization",
            float(enc[0]) if enc is not None else None,
            "%",
            status_tag=enc_tag,
            err_msg=enc_err,
        )

        dec, dec_err, dec_tag = self._safe_nvml("decoder_util", lambda: pynvml.nvmlDeviceGetDecoderUtilization(h))
        emit(
            "nvidia.utilization.decoder",
            "utilization.decoder",
            "nvmlDeviceGetDecoderUtilization",
            "NVIDIA NVDEC Decoder Utilization",
            float(dec[0]) if dec is not None else None,
            "%",
            status_tag=dec_tag,
            err_msg=dec_err,
        )

        # 2. VRAM & BAR1 Memory (strictly in bytes + derived percentage)
        mem, m_err, m_tag = self._safe_nvml("memory_info", lambda: pynvml.nvmlDeviceGetMemoryInfo(h))
        vram_used_pct: Optional[float] = None
        if mem is not None and mem.total > 0:
            vram_used_pct = round((mem.used / mem.total) * 100.0, 2)
        emit(
            "nvidia.memory.total_bytes",
            "memory.total",
            "nvmlDeviceGetMemoryInfo.total",
            "NVIDIA Dedicated VRAM Total Capacity",
            int(mem.total) if mem is not None else None,
            "B",
            kind=MeasurementKind.STATIC,
            status_tag=m_tag,
            err_msg=m_err,
        )
        emit(
            "nvidia.memory.used_bytes",
            "memory.used",
            "nvmlDeviceGetMemoryInfo.used",
            "NVIDIA Dedicated VRAM Allocated",
            int(mem.used) if mem is not None else None,
            "B",
            status_tag=m_tag,
            err_msg=m_err,
        )
        emit(
            "nvidia.memory.free_bytes",
            "memory.free",
            "nvmlDeviceGetMemoryInfo.free",
            "NVIDIA Dedicated VRAM Free",
            int(mem.free) if mem is not None else None,
            "B",
            status_tag=m_tag,
            err_msg=m_err,
        )
        emit(
            "nvidia.memory.used_percent",
            "memory.used_pct",
            "used / total * 100",
            "NVIDIA Dedicated VRAM Occupancy",
            vram_used_pct,
            "%",
            kind=MeasurementKind.DERIVED,
            status_tag=m_tag,
            err_msg=m_err,
        )

        bar1, b_err, b_tag = self._safe_nvml("bar1_memory", lambda: pynvml.nvmlDeviceGetBAR1MemoryInfo(h))
        emit(
            "nvidia.bar1.used_bytes",
            "bar1.used",
            "nvmlDeviceGetBAR1MemoryInfo.bar1Used",
            "NVIDIA BAR1 Aperture Used",
            int(bar1.bar1Used) if bar1 is not None else None,
            "B",
            status_tag=b_tag,
            err_msg=b_err,
        )
        emit(
            "nvidia.bar1.total_bytes",
            "bar1.total",
            "nvmlDeviceGetBAR1MemoryInfo.bar1Total",
            "NVIDIA BAR1 Aperture Total",
            int(bar1.bar1Total) if bar1 is not None else None,
            "B",
            kind=MeasurementKind.STATIC,
            status_tag=b_tag,
            err_msg=b_err,
        )

        # 3. Temperatures (Core + explicitly test Hotspot & Memory Junction capabilities!)
        t_gpu, tg_err, tg_tag = self._safe_nvml(
            "temperature_gpu", lambda: pynvml.nvmlDeviceGetTemperature(h, pynvml.NVML_TEMPERATURE_GPU)
        )
        t_slow = self._static_meta.get("temp_slowdown_c")
        t_shut = self._static_meta.get("temp_shutdown_c")
        emit(
            "nvidia.temperature.gpu",
            "temperature.gpu",
            "NVML_TEMPERATURE_GPU",
            "NVIDIA GPU Core Die Temperature",
            float(t_gpu) if t_gpu is not None else None,
            "C",
            status_tag=tg_tag,
            err_msg=tg_err,
            warn_t=float(t_slow) if t_slow else None,
            crit_t=float(t_shut) if t_shut else None,
            t_src=ThresholdSource.HARDWARE_DEFINED if (t_slow or t_shut) else None,
        )

        # Explicitly register unexposed Hotspot & GDDR6 junction temperatures on GA106M NVML
        _, memt_err, memt_tag = self._safe_nvml(
            "temp_threshold_mem_max",
            lambda: pynvml.nvmlDeviceGetTemperatureThreshold(h, pynvml.NVML_TEMPERATURE_THRESHOLD_MEM_MAX),
        )
        emit(
            "nvidia.temperature.memory_junction",
            "temperature.memory",
            "NVML_TEMPERATURE_MEMORY",
            "NVIDIA GDDR6 Memory Junction Temperature",
            None,
            "C",
            status_tag="unsupported",
            err_msg=memt_err or "NVMLError_NotSupported: GA106M (RTX 3060 Laptop) does not expose GDDR6 junction temperature via NVML (note: Dell EC ACPI zone VRAM exposes board-level proximity sensor separately).",
        )
        emit(
            "nvidia.temperature.hotspot",
            "temperature.hotspot",
            "NVML_TEMPERATURE_HOTSPOT",
            "NVIDIA GPU Hotspot Temperature",
            None,
            "C",
            status_tag="unsupported",
            err_msg="Not exposed by NVIDIA Linux NVML public API for GA106M.",
        )

        # 4. Power & Energy
        pwr_mw, p_err, p_tag = self._safe_nvml("power_usage", lambda: pynvml.nvmlDeviceGetPowerUsage(h))
        lim_mw, l_err, l_tag = self._safe_nvml("power_limit", lambda: pynvml.nvmlDeviceGetEnforcedPowerLimit(h))
        en_mj, e_err, e_tag = self._safe_nvml(
            "total_energy_consumption", lambda: pynvml.nvmlDeviceGetTotalEnergyConsumption(h)
        )

        pwr_w = round(pwr_mw / 1000.0, 2) if pwr_mw is not None else None
        lim_w = round(lim_mw / 1000.0, 2) if lim_mw is not None else None
        en_j = round(en_mj / 1000.0, 2) if en_mj is not None else None

        emit(
            "nvidia.power.draw_w",
            "power.draw",
            "nvmlDeviceGetPowerUsage",
            "NVIDIA GPU Board Power Draw",
            pwr_w,
            "W",
            raw_val=pwr_mw,
            status_tag=p_tag,
            err_msg=p_err,
        )
        emit(
            "nvidia.power.limit_w",
            "power.enforced_limit",
            "nvmlDeviceGetEnforcedPowerLimit",
            "NVIDIA GPU Enforced Power Limit",
            lim_w,
            "W",
            raw_val=lim_mw,
            status_tag=l_tag,
            err_msg=l_err,
        )
        emit(
            "nvidia.energy.cumulative_j",
            "energy.total_mj",
            "nvmlDeviceGetTotalEnergyConsumption",
            "NVIDIA GPU Cumulative Energy Consumption",
            en_j,
            "J",
            raw_val=en_mj,
            kind=MeasurementKind.CUMULATIVE,
            status_tag=e_tag,
            err_msg=e_err,
        )

        # 5. Clocks & Performance State
        pstate, ps_err, ps_tag = self._safe_nvml("pstate", lambda: pynvml.nvmlDeviceGetPerformanceState(h))
        emit(
            "nvidia.pstate",
            "pstate",
            "nvmlDeviceGetPerformanceState",
            "NVIDIA Performance State",
            f"P{pstate}" if pstate is not None else None,
            "state",
            raw_val=pstate,
            status_tag=ps_tag,
            err_msg=ps_err,
        )

        for clk_id, m_suffix, lbl, nvml_const in (
            ("graphics", "graphics_mhz", "NVIDIA Graphics Clock", pynvml.NVML_CLOCK_GRAPHICS),
            ("sm", "sm_mhz", "NVIDIA SM Clock", pynvml.NVML_CLOCK_SM),
            ("mem", "memory_mhz", "NVIDIA Memory Clock", pynvml.NVML_CLOCK_MEM),
            ("video", "video_mhz", "NVIDIA Video Clock", pynvml.NVML_CLOCK_VIDEO),
        ):
            cv, c_err, c_tag = self._safe_nvml(
                f"clock_{clk_id}", lambda c=nvml_const: pynvml.nvmlDeviceGetClockInfo(h, c)
            )
            emit(
                f"nvidia.clock.{m_suffix}",
                f"clock.{clk_id}",
                f"NVML_CLOCK_{clk_id.upper()}",
                lbl,
                int(cv) if cv is not None else None,
                "MHz",
                status_tag=c_tag,
                err_msg=c_err,
            )

        # Explicitly register unsupported GPU Voltage, NVML Fan, and ECC
        emit(
            "nvidia.voltage.core_mv",
            "voltage.core",
            "NVML_VOLTAGE",
            "NVIDIA GPU Core Voltage",
            None,
            "mV",
            status_tag="unsupported",
            err_msg="Core voltage telemetry is not exposed by public NVML API on GeForce RTX 3060 Laptop GPU.",
        )

        fan_v, fan_err, fan_tag = self._safe_nvml("fan_speed", lambda: pynvml.nvmlDeviceGetFanSpeed(h))
        emit(
            "nvidia.fan.speed_pct",
            "fan.speed",
            "nvmlDeviceGetFanSpeed",
            "NVIDIA Dedicated GPU PWM Fan (NVML)",
            fan_v,
            "%",
            status_tag=fan_tag,
            err_msg=f"{fan_err} — On Dell G15 5520, the GPU cooling fan is managed by the Dell Embedded Controller (see Fans & Cooling -> GPU Fan / fan2_input).",
        )

        ecc_v, ecc_err, ecc_tag = self._safe_nvml("ecc_mode", lambda: pynvml.nvmlDeviceGetEccMode(h))
        emit(
            "nvidia.ecc.enabled",
            "ecc.mode",
            "nvmlDeviceGetEccMode",
            "NVIDIA ECC Memory Mode",
            bool(ecc_v[0]) if ecc_v is not None else None,
            "bool",
            kind=MeasurementKind.STATIC,
            status_tag=ecc_tag,
            err_msg=ecc_err,
        )

        # 6. Clocks Throttle / Event Reasons
        throt_mask, th_err, th_tag = self._safe_nvml(
            "throttle_reasons", lambda: pynvml.nvmlDeviceGetCurrentClocksThrottleReasons(h)
        )
        active_reasons: List[str] = []
        adverse_reasons: List[str] = []
        if isinstance(throt_mask, int):
            for bit, rname, is_adverse in THROTTLE_REASONS_MAP:
                if throt_mask & bit:
                    active_reasons.append(rname)
                    if is_adverse:
                        adverse_reasons.append(rname)
            if not active_reasons:
                active_reasons.append("None (Full Boost Active)")

        emit(
            "nvidia.throttle.adverse_active",
            "throttle.adverse_count",
            "nvmlDeviceGetCurrentClocksThrottleReasons",
            "NVIDIA Active Thermal/Power Throttling Flags",
            len(adverse_reasons) if throt_mask is not None else None,
            "flags",
            raw_val=hex(throt_mask) if isinstance(throt_mask, int) else None,
            status_tag=th_tag,
            err_msg=th_err,
            warn_t=1.0,
            t_src=ThresholdSource.HARDWARE_DEFINED,
            notes=f"Active reasons: {', '.join(active_reasons)}" if active_reasons else None,
        )

        # 7. PCIe Link Generation, Width & Live Throughput
        pgen, pg_err, pg_tag = self._safe_nvml(
            "pcie_gen_cur", lambda: pynvml.nvmlDeviceGetCurrPcieLinkGeneration(h)
        )
        pwid, pw_err, pw_tag = self._safe_nvml(
            "pcie_width_cur", lambda: pynvml.nvmlDeviceGetCurrPcieLinkWidth(h)
        )
        ptx, ptx_err, ptx_tag = self._safe_nvml(
            "pcie_tx_kbps", lambda: pynvml.nvmlDeviceGetPcieThroughput(h, pynvml.NVML_PCIE_UTIL_TX_BYTES)
        )
        prx, prx_err, prx_tag = self._safe_nvml(
            "pcie_rx_kbps", lambda: pynvml.nvmlDeviceGetPcieThroughput(h, pynvml.NVML_PCIE_UTIL_RX_BYTES)
        )

        emit(
            "nvidia.pcie.current_gen",
            "pcie.gen_current",
            "nvmlDeviceGetCurrPcieLinkGeneration",
            "NVIDIA PCIe Current Link Generation",
            int(pgen) if pgen is not None else None,
            "Gen",
            status_tag=pg_tag,
            err_msg=pg_err,
        )
        emit(
            "nvidia.pcie.current_width",
            "pcie.width_current",
            "nvmlDeviceGetCurrPcieLinkWidth",
            "NVIDIA PCIe Current Link Width",
            int(pwid) if pwid is not None else None,
            "lanes",
            status_tag=pw_tag,
            err_msg=pw_err,
        )
        emit(
            "nvidia.pcie.tx_kbps",
            "pcie.tx_kbps",
            "NVML_PCIE_UTIL_TX_BYTES",
            "NVIDIA PCIe TX Throughput",
            float(ptx) if ptx is not None else None,
            "KB/s",
            status_tag=ptx_tag,
            err_msg=ptx_err,
        )
        emit(
            "nvidia.pcie.rx_kbps",
            "pcie.rx_kbps",
            "NVML_PCIE_UTIL_RX_BYTES",
            "NVIDIA PCIe RX Throughput",
            float(prx) if prx is not None else None,
            "KB/s",
            status_tag=prx_tag,
            err_msg=prx_err,
        )

        # 8. GPU Processes & Per-Process Utilization Samples (never distribute total GPU %!)
        proc_map: Dict[int, Dict[str, Any]] = {}
        c_procs, _, _ = self._safe_nvml(
            "compute_processes", lambda: pynvml.nvmlDeviceGetComputeRunningProcesses(h)
        )
        g_procs, _, _ = self._safe_nvml(
            "graphics_processes", lambda: pynvml.nvmlDeviceGetGraphicsRunningProcesses(h)
        )

        for plist, ctx_kind in ((c_procs or [], "Compute"), (g_procs or [], "Graphics")):
            for p in plist:
                pid = int(p.pid)
                mem_b = int(p.usedGpuMemory) if p.usedGpuMemory is not None else None
                entry = proc_map.get(pid)
                if entry is None:
                    comm, _ = read_sysfs_str(f"/proc/{pid}/comm")
                    cmd_raw, _ = read_sysfs_str(f"/proc/{pid}/cmdline")
                    cmdline = cmd_raw.replace("\x00", " ").strip() if cmd_raw else ""
                    pname = comm or f"pid-{pid}"
                    proc_map[pid] = {
                        "pid": pid,
                        "name": pname,
                        "cmdline": cmdline[:240],
                        "workload_type": _classify_gpu_workload(pname, cmdline),
                        "contexts": [ctx_kind],
                        "used_vram_bytes": mem_b,
                        "sm_util_pct": None,
                        "mem_util_pct": None,
                        "enc_util_pct": None,
                        "dec_util_pct": None,
                    }
                else:
                    if ctx_kind not in entry["contexts"]:
                        entry["contexts"].append(ctx_kind)
                    if mem_b is not None:
                        entry["used_vram_bytes"] = max(entry["used_vram_bytes"] or 0, mem_b)

        # Query NVML process utilization samples if any were recorded
        proc_util_note = "Supported via nvmlDeviceGetProcessUtilization (no active kernel samples in window when GPU is idle)."
        try:
            samples = pynvml.nvmlDeviceGetProcessUtilization(h, self._last_proc_sample_ts_us)
            max_ts = self._last_proc_sample_ts_us
            for s in samples:
                if s.timeStamp > max_ts:
                    max_ts = s.timeStamp
                pid = int(s.pid)
                if pid in proc_map:
                    proc_map[pid]["sm_util_pct"] = s.smUtil if s.smUtil <= 100 else None
                    proc_map[pid]["mem_util_pct"] = s.memUtil if s.memUtil <= 100 else None
                    proc_map[pid]["enc_util_pct"] = s.encUtil if s.encUtil <= 100 else None
                    proc_map[pid]["dec_util_pct"] = s.decUtil if s.decUtil <= 100 else None
            self._last_proc_sample_ts_us = max_ts
            if samples:
                proc_util_note = "Active per-process SM/Mem/Enc/Dec utilization samples collected via NVML."
        except Exception as exc:
            if "NotFound" not in exc.__class__.__name__:
                proc_util_note = f"Per-process utilization unavailable ({exc.__class__.__name__}); displaying verified per-process VRAM allocation only."

        gpu_processes = sorted(
            proc_map.values(),
            key=lambda x: (x["used_vram_bytes"] or 0),
            reverse=True,
        )

        self._registry.set_subsystem_payload(
            "nvidia_gpu",
            {
                "timestamp_utc": now_iso,
                "collector_mode": "pynvml_persistent",
                "static": self._static_meta,
                "live": {
                    "gpu_util_pct": float(util.gpu) if util else None,
                    "mem_bus_util_pct": float(util.memory) if util else None,
                    "encoder_util_pct": float(enc[0]) if enc else None,
                    "decoder_util_pct": float(dec[0]) if dec else None,
                    "vram_total_bytes": int(mem.total) if mem else None,
                    "vram_used_bytes": int(mem.used) if mem else None,
                    "vram_free_bytes": int(mem.free) if mem else None,
                    "vram_used_pct": vram_used_pct,
                    "bar1_total_bytes": int(bar1.bar1Total) if bar1 else None,
                    "bar1_used_bytes": int(bar1.bar1Used) if bar1 else None,
                    "temperature_gpu_c": float(t_gpu) if t_gpu is not None else None,
                    "power_draw_w": pwr_w,
                    "power_limit_w": lim_w,
                    "energy_cumulative_j": en_j,
                    "pstate": f"P{pstate}" if pstate is not None else None,
                    "clock_graphics_mhz": next((r.value for r in readings if r.metric_id == "nvidia.clock.graphics_mhz"), None),
                    "clock_sm_mhz": next((r.value for r in readings if r.metric_id == "nvidia.clock.sm_mhz"), None),
                    "clock_memory_mhz": next((r.value for r in readings if r.metric_id == "nvidia.clock.memory_mhz"), None),
                    "clock_video_mhz": next((r.value for r in readings if r.metric_id == "nvidia.clock.video_mhz"), None),
                    "pcie_gen_current": pgen,
                    "pcie_width_current": pwid,
                    "pcie_tx_kbps": ptx,
                    "pcie_rx_kbps": prx,
                    "throttle_bitmask": hex(throt_mask) if isinstance(throt_mask, int) else None,
                    "throttle_reasons_active": active_reasons,
                    "throttle_reasons_adverse": adverse_reasons,
                },
                "processes": gpu_processes,
                "process_utilization_note": proc_util_note,
                "capabilities": self._capability_matrix,
            },
        )

        return [comp], readings

    async def _collect_smi_fallback(self) -> Tuple[List[ComponentDescriptor], List[MetricReading]]:
        """Fallback collector using nvidia-smi CSV query if pynvml cannot initialize."""
        now_iso = utc_now_iso()
        rc, out, err, tag = await run_readonly_command(
            [
                "nvidia-smi",
                "--query-gpu=name,uuid,pci.bus_id,driver_version,temperature.gpu,utilization.gpu,utilization.memory,memory.total,memory.used,memory.free,power.draw,power.limit,clocks.current.graphics,clocks.current.memory,pstate",
                "--format=csv,noheader,nounits",
            ],
            timeout_sec=3.0,
        )
        if rc != 0 or not out.strip():
            return [], []

        parts = [x.strip() for x in out.strip().splitlines()[0].split(",")]
        if len(parts) < 15:
            return [], []

        name, uuid_s, bus_id, drv, t_gpu, u_gpu, u_mem, m_tot, m_used, m_free, p_draw, p_lim, c_gfx, c_mem, pst = parts

        def _f(s: str) -> Optional[float]:
            try:
                return float(s)
            except ValueError:
                return None

        comp = ComponentDescriptor(
            component_id="gpu-nvidia-0",
            category=ComponentCategory.NVIDIA_GPU,
            name=name,
            vendor="NVIDIA Corporation",
            model=name,
            driver=f"nvidia ({drv})",
            bus_address=bus_id.lower(),
            discovered_at_utc=now_iso,
            updated_at_utc=now_iso,
        )
        readings = [
            MetricReading(
                metric_id="nvidia.temperature.gpu",
                sensor_id=f"nvsmi::{uuid_s}::temperature.gpu",
                component_id="gpu-nvidia-0",
                category=ComponentCategory.NVIDIA_GPU,
                raw_label="temperature.gpu",
                display_label="NVIDIA GPU Core Die Temperature",
                value=_f(t_gpu),
                unit="C",
                measurement_kind=MeasurementKind.DIRECT,
                timestamp_utc=now_iso,
                source="nvidia-smi",
                source_path="nvidia-smi",
                collector_name=self.name,
                poll_interval_ms=self.poll_interval_ms,
            ),
            MetricReading(
                metric_id="nvidia.utilization.gpu",
                sensor_id=f"nvsmi::{uuid_s}::utilization.gpu",
                component_id="gpu-nvidia-0",
                category=ComponentCategory.NVIDIA_GPU,
                raw_label="utilization.gpu",
                display_label="NVIDIA GPU Compute Utilization",
                value=_f(u_gpu),
                unit="%",
                measurement_kind=MeasurementKind.DIRECT,
                timestamp_utc=now_iso,
                source="nvidia-smi",
                source_path="nvidia-smi",
                collector_name=self.name,
                poll_interval_ms=self.poll_interval_ms,
            ),
        ]
        return [comp], readings
