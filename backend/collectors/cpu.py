"""Detailed CPU Telemetry, Hybrid Alder Lake Topology, Thermals & RAPL Collector (Section 6)."""
from __future__ import annotations

import glob
import os
import time
from typing import Any, Dict, List, Optional, Set, Tuple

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
from .base import BaseCollector, read_sysfs_int, read_sysfs_str


def _parse_cpu_list(spec: Optional[str]) -> Set[int]:
    """Parse Linux cpu list notation like '0-11' or '0,2-4' into a set of ints."""
    out: Set[int] = set()
    if not spec:
        return out
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            try:
                out.update(range(int(a), int(b) + 1))
            except ValueError:
                continue
        else:
            try:
                out.add(int(part))
            except ValueError:
                continue
    return out


class CpuCollector(BaseCollector):
    name = "cpu"
    default_timeout_sec = 5.0

    def __init__(self, registry: SensorRegistry, poll_interval_ms: int = 1000) -> None:
        super().__init__(poll_interval_ms=poll_interval_ms)
        self._registry = registry
        self._prev_stat: Dict[str, Tuple[int, ...]] = {}
        self._prev_ctxt: Optional[Tuple[int, float]] = None
        self._prev_intr: Optional[Tuple[int, float]] = None
        self._prev_rapl: Dict[str, Tuple[int, float]] = {}
        self._prev_pkg_throttle_ms: Optional[int] = None
        self._static_info: Dict[str, Any] = {}
        self._logical_topology: Dict[int, Dict[str, Any]] = {}
        self._physical_cores: Dict[int, Dict[str, Any]] = {}

    async def initialize(self) -> None:
        self._discover_static_topology()

    def _discover_static_topology(self) -> None:
        p_cpus = _parse_cpu_list(read_sysfs_str("/sys/devices/cpu_core/cpus")[0])
        e_cpus = _parse_cpu_list(read_sysfs_str("/sys/devices/cpu_atom/cpus")[0])

        # Parse /proc/cpuinfo once for model, microcode, flags, family/model/stepping
        model_name = "Unknown CPU"
        vendor_id = "Unknown"
        microcode = None
        cpu_family = None
        model_num = None
        stepping = None
        flags: List[str] = []
        bugs: List[str] = []
        address_sizes = None

        cpuinfo_txt, _ = read_sysfs_str("/proc/cpuinfo")
        if cpuinfo_txt:
            for line in cpuinfo_txt.splitlines():
                if ":" not in line:
                    continue
                k, v = [x.strip() for x in line.split(":", 1)]
                if k == "model name" and model_name == "Unknown CPU":
                    model_name = v
                elif k == "vendor_id" and vendor_id == "Unknown":
                    vendor_id = v
                elif k == "microcode" and microcode is None:
                    microcode = v
                elif k == "cpu family" and cpu_family is None:
                    cpu_family = v
                elif k == "model" and model_num is None:
                    model_num = v
                elif k == "stepping" and stepping is None:
                    stepping = v
                elif k == "flags" and not flags:
                    flags = v.split()
                elif k == "bugs" and not bugs:
                    bugs = v.split()
                elif k == "address sizes" and address_sizes is None:
                    address_sizes = v

        # Discover per-logical-CPU topology & caches
        logical: Dict[int, Dict[str, Any]] = {}
        phys: Dict[int, Dict[str, Any]] = {}

        cpu_dirs = sorted(
            [
                d
                for d in glob.glob("/sys/devices/system/cpu/cpu[0-9]*")
                if os.path.basename(d)[3:].isdigit()
            ],
            key=lambda p: int(os.path.basename(p)[3:]),
        )

        for cdir in cpu_dirs:
            lid = int(os.path.basename(cdir)[3:])
            core_id, _ = read_sysfs_int(f"{cdir}/topology/core_id")
            pkg_id, _ = read_sysfs_int(f"{cdir}/topology/physical_package_id")
            sibs_str, _ = read_sysfs_str(f"{cdir}/topology/thread_siblings_list")
            sibs = sorted(_parse_cpu_list(sibs_str)) or [lid]
            max_khz, _ = read_sysfs_int(f"{cdir}/cpufreq/cpuinfo_max_freq")
            min_khz, _ = read_sysfs_int(f"{cdir}/cpufreq/cpuinfo_min_freq")
            base_khz, _ = read_sysfs_int(f"{cdir}/cpufreq/base_frequency")

            if lid in p_cpus:
                core_type = "P-core"
                core_type_source = "/sys/devices/cpu_core/cpus"
            elif lid in e_cpus:
                core_type = "E-core"
                core_type_source = "/sys/devices/cpu_atom/cpus"
            else:
                core_type = "Standard"
                core_type_source = "topology"

            logical[lid] = {
                "logical_id": lid,
                "package_id": pkg_id if pkg_id is not None else 0,
                "physical_core_id": core_id,
                "core_type": core_type,
                "core_type_source": core_type_source,
                "thread_siblings": sibs,
                "is_smt": len(sibs) > 1,
                "cpuinfo_min_mhz": round(min_khz / 1000.0, 1) if min_khz else None,
                "cpuinfo_max_mhz": round(max_khz / 1000.0, 1) if max_khz else None,
                "base_mhz": round(base_khz / 1000.0, 1) if base_khz else None,
            }

            if core_id is not None:
                if core_id not in phys:
                    phys[core_id] = {
                        "physical_core_id": core_id,
                        "package_id": pkg_id if pkg_id is not None else 0,
                        "core_type": core_type,
                        "logical_cpus": [],
                        "max_turbo_mhz": round(max_khz / 1000.0, 1) if max_khz else None,
                    }
                phys[core_id]["logical_cpus"].append(lid)

        # Cache summary across unique cache nodes
        caches: List[Dict[str, Any]] = []
        seen_caches: Set[Tuple[str, str, str]] = set()
        for cdir in cpu_dirs:
            for idx_dir in sorted(glob.glob(f"{cdir}/cache/index*")):
                lvl, _ = read_sysfs_str(f"{idx_dir}/level")
                ctype, _ = read_sysfs_str(f"{idx_dir}/type")
                csize, _ = read_sysfs_str(f"{idx_dir}/size")
                shared, _ = read_sysfs_str(f"{idx_dir}/shared_cpu_list")
                ways, _ = read_sysfs_str(f"{idx_dir}/ways_of_associativity")
                if lvl and ctype and csize:
                    sig = (lvl, ctype, shared or "")
                    if sig not in seen_caches:
                        seen_caches.add(sig)
                        caches.append(
                            {
                                "level": f"L{lvl}",
                                "type": ctype,
                                "size": csize,
                                "shared_cpus": shared,
                                "ways": ways,
                            }
                        )

        # Summarize cache totals by level/type
        cache_summary: Dict[str, Any] = {}
        for c in caches:
            key = f"{c['level']}_{c['type']}"
            cache_summary.setdefault(key, {"instances": 0, "per_instance_size": c["size"], "sizes": []})
            cache_summary[key]["instances"] += 1
            if c["size"] not in cache_summary[key]["sizes"]:
                cache_summary[key]["sizes"].append(c["size"])

        # Notable verified ISA capabilities
        notable_isa = [
            isa
            for isa in (
                "avx",
                "avx2",
                "avx_vnni",
                "fma",
                "aes",
                "vaes",
                "sha_ni",
                "gfni",
                "pclmulqdq",
                "vpclmulqdq",
                "bmi1",
                "bmi2",
                "adx",
                "f16c",
                "rdrand",
                "rdseed",
                "vmx",
                "hfi",
                "hwp",
                "intel_pt",
                "ibt",
                "user_shstk",
            )
            if isa in flags
        ]

        # Vulnerabilities
        vulns: Dict[str, str] = {}
        for vf in sorted(glob.glob("/sys/devices/system/cpu/vulnerabilities/*")):
            vtxt, _ = read_sysfs_str(vf)
            if vtxt:
                vulns[os.path.basename(vf)] = vtxt

        numa_nodes = sorted(
            os.path.basename(n) for n in glob.glob("/sys/devices/system/node/node[0-9]*")
        )

        microarch = "Intel Hybrid (Alder Lake — Golden Cove P-cores + Gracemont E-cores)" if (
            vendor_id == "GenuineIntel" and cpu_family == "6" and model_num in ("151", "154")
        ) else f"{vendor_id} Family {cpu_family} Model {model_num}"

        self._logical_topology = logical
        self._physical_cores = dict(sorted(phys.items(), key=lambda kv: kv[1]["logical_cpus"][0]))
        self._static_info = {
            "model_name": model_name,
            "vendor_id": vendor_id,
            "architecture": os.uname().machine,
            "microarchitecture": microarch,
            "family": cpu_family,
            "model": model_num,
            "stepping": stepping,
            "microcode": microcode,
            "physical_cores_count": len(self._physical_cores),
            "logical_cpus_count": len(self._logical_topology),
            "p_cores_count": sum(1 for c in self._physical_cores.values() if c["core_type"] == "P-core"),
            "e_cores_count": sum(1 for c in self._physical_cores.values() if c["core_type"] == "E-core"),
            "p_core_logical_cpus": sorted(p_cpus),
            "e_core_logical_cpus": sorted(e_cpus),
            "virtualization": "VT-x (VMX)" if "vmx" in flags else ("AMD-V (SVM)" if "svm" in flags else "Not detected"),
            "notable_instruction_sets": notable_isa,
            "all_flags_count": len(flags),
            "all_flags": flags,
            "address_sizes": address_sizes,
            "numa_nodes": numa_nodes,
            "cache_summary": cache_summary,
            "cache_instances": caches,
            "vulnerabilities": vulns,
        }

    async def collect(self) -> Tuple[List[ComponentDescriptor], List[MetricReading]]:
        if not self._static_info:
            self._discover_static_topology()

        now_iso = utc_now_iso()
        now_mono = time.monotonic()
        comp_id = "cpu-package-0"
        readings: List[MetricReading] = []

        comp = ComponentDescriptor(
            component_id=comp_id,
            category=ComponentCategory.CPU,
            name=self._static_info.get("model_name", "CPU Package 0"),
            vendor=self._static_info.get("vendor_id"),
            model=self._static_info.get("model_name"),
            driver="intel_pstate / coretemp",
            device_path="/sys/devices/system/cpu",
            hardware_ids={
                "family_model_stepping": f"{self._static_info.get('family')}.{self._static_info.get('model')}.{self._static_info.get('stepping')}",
                "microcode": str(self._static_info.get("microcode") or ""),
            },
            discovered_at_utc=now_iso,
            updated_at_utc=now_iso,
            metadata=self._static_info,
        )

        # ------------------------------------------------------------------
        # 1. /proc/stat Utilization Deltas, Context Switches & Interrupts
        # ------------------------------------------------------------------
        logical_utils: Dict[int, Dict[str, Optional[float]]] = {}
        overall_util: Dict[str, Optional[float]] = {}
        stat_txt, stat_err = read_sysfs_str("/proc/stat")
        if stat_txt and not stat_err:
            for line in stat_txt.splitlines():
                parts = line.split()
                if not parts:
                    continue
                tag = parts[0]
                if tag == "cpu" or (tag.startswith("cpu") and tag[3:].isdigit()):
                    nums = tuple(int(x) for x in parts[1:11])
                    prev = self._prev_stat.get(tag)
                    self._prev_stat[tag] = nums
                    if prev is not None and len(nums) >= 8 and len(prev) >= 8:
                        deltas = [max(0, nums[i] - prev[i]) for i in range(min(len(nums), len(prev)))]
                        total_d = sum(deltas[:8])
                        if total_d > 0:
                            user_pct = ((deltas[0] + deltas[1]) / total_d) * 100.0
                            sys_pct = (deltas[2] / total_d) * 100.0
                            idle_pct = (deltas[3] / total_d) * 100.0
                            iowait_pct = (deltas[4] / total_d) * 100.0
                            irq_pct = (deltas[5] / total_d) * 100.0
                            softirq_pct = (deltas[6] / total_d) * 100.0
                            steal_pct = (deltas[7] / total_d) * 100.0
                            busy_pct = max(0.0, min(100.0, 100.0 - idle_pct - iowait_pct))
                            u_dict: Dict[str, Optional[float]] = {
                                "total": round(busy_pct, 2),
                                "user": round(user_pct, 2),
                                "system": round(sys_pct, 2),
                                "idle": round(idle_pct, 2),
                                "iowait": round(iowait_pct, 2),
                                "irq": round(irq_pct, 2),
                                "softirq": round(softirq_pct, 2),
                                "steal": round(steal_pct, 2),
                            }
                            if tag == "cpu":
                                overall_util = u_dict
                            else:
                                logical_utils[int(tag[3:])] = u_dict
                        else:
                            if tag == "cpu":
                                overall_util = {}
                    # Also emit cumulative total CPU jiffies for provenance
                    if tag == "cpu":
                        readings.append(
                            MetricReading(
                                metric_id="cpu.time.total_jiffies",
                                sensor_id="procfs::proc_stat::cpu::total_jiffies",
                                component_id=comp_id,
                                category=ComponentCategory.CPU,
                                raw_label="cpu jiffies",
                                display_label="CPU Cumulative Time Counter",
                                raw_value=sum(nums[:8]),
                                value=sum(nums[:8]),
                                unit="USER_HZ",
                                measurement_kind=MeasurementKind.CUMULATIVE,
                                quality=QualityStatus.VALIDATED,
                                timestamp_utc=now_iso,
                                source="procfs",
                                source_path="/proc/stat",
                                collector_name=self.name,
                                poll_interval_ms=self.poll_interval_ms,
                            )
                        )
                elif tag == "ctxt" and len(parts) >= 2:
                    ctxt_val = int(parts[1])
                    readings.append(
                        MetricReading(
                            metric_id="cpu.context_switches.cumulative",
                            sensor_id="procfs::proc_stat::cpu::ctxt_total",
                            component_id=comp_id,
                            category=ComponentCategory.CPU,
                            raw_label="ctxt",
                            display_label="Context Switches (Cumulative)",
                            raw_value=ctxt_val,
                            value=ctxt_val,
                            unit="switches",
                            measurement_kind=MeasurementKind.CUMULATIVE,
                            quality=QualityStatus.VALIDATED,
                            timestamp_utc=now_iso,
                            source="procfs",
                            source_path="/proc/stat",
                            collector_name=self.name,
                            poll_interval_ms=self.poll_interval_ms,
                        )
                    )
                    if self._prev_ctxt is not None:
                        dt = now_mono - self._prev_ctxt[1]
                        if dt > 0 and ctxt_val >= self._prev_ctxt[0]:
                            rate = round((ctxt_val - self._prev_ctxt[0]) / dt, 1)
                            readings.append(
                                MetricReading(
                                    metric_id="cpu.context_switches.per_sec",
                                    sensor_id="procfs::proc_stat::cpu::ctxt_rate",
                                    component_id=comp_id,
                                    category=ComponentCategory.CPU,
                                    raw_label="ctxt delta/dt",
                                    display_label="Context Switch Rate",
                                    raw_value=ctxt_val,
                                    value=rate,
                                    unit="switches/s",
                                    measurement_kind=MeasurementKind.DERIVED,
                                    quality=QualityStatus.DERIVED,
                                    timestamp_utc=now_iso,
                                    source="procfs",
                                    source_path="/proc/stat",
                                    collector_name=self.name,
                                    poll_interval_ms=self.poll_interval_ms,
                                )
                            )
                    self._prev_ctxt = (ctxt_val, now_mono)
                elif tag == "intr" and len(parts) >= 2:
                    intr_val = int(parts[1])
                    readings.append(
                        MetricReading(
                            metric_id="cpu.interrupts.cumulative",
                            sensor_id="procfs::proc_stat::cpu::intr_total",
                            component_id=comp_id,
                            category=ComponentCategory.CPU,
                            raw_label="intr",
                            display_label="Hardware Interrupts (Cumulative)",
                            raw_value=intr_val,
                            value=intr_val,
                            unit="interrupts",
                            measurement_kind=MeasurementKind.CUMULATIVE,
                            quality=QualityStatus.VALIDATED,
                            timestamp_utc=now_iso,
                            source="procfs",
                            source_path="/proc/stat",
                            collector_name=self.name,
                            poll_interval_ms=self.poll_interval_ms,
                        )
                    )
                    if self._prev_intr is not None:
                        dt = now_mono - self._prev_intr[1]
                        if dt > 0 and intr_val >= self._prev_intr[0]:
                            rate = round((intr_val - self._prev_intr[0]) / dt, 1)
                            readings.append(
                                MetricReading(
                                    metric_id="cpu.interrupts.per_sec",
                                    sensor_id="procfs::proc_stat::cpu::intr_rate",
                                    component_id=comp_id,
                                    category=ComponentCategory.CPU,
                                    raw_label="intr delta/dt",
                                    display_label="Interrupt Rate",
                                    raw_value=intr_val,
                                    value=rate,
                                    unit="irq/s",
                                    measurement_kind=MeasurementKind.DERIVED,
                                    quality=QualityStatus.DERIVED,
                                    timestamp_utc=now_iso,
                                    source="procfs",
                                    source_path="/proc/stat",
                                    collector_name=self.name,
                                    poll_interval_ms=self.poll_interval_ms,
                                )
                            )
                    self._prev_intr = (intr_val, now_mono)

        # Emit overall CPU utilization breakdown when counter delta exists
        for field_key, label in (
            ("total", "CPU Total Utilization"),
            ("user", "CPU User Utilization"),
            ("system", "CPU System Utilization"),
            ("idle", "CPU Idle Percentage"),
            ("iowait", "CPU I/O Wait"),
            ("irq", "CPU Hardware IRQ Time"),
            ("softirq", "CPU Software IRQ Time"),
            ("steal", "CPU Steal Time"),
        ):
            val = overall_util.get(field_key)
            readings.append(
                MetricReading(
                    metric_id=f"cpu.utilization.{field_key}",
                    sensor_id=f"procfs::proc_stat::cpu::util_{field_key}",
                    component_id=comp_id,
                    category=ComponentCategory.CPU,
                    raw_label=f"cpu.{field_key}",
                    display_label=label,
                    raw_value=val,
                    value=val,  # None on very first warm-up tick, NEVER 0!
                    unit="%",
                    measurement_kind=MeasurementKind.DERIVED,
                    quality=QualityStatus.DERIVED,
                    timestamp_utc=now_iso,
                    source="procfs",
                    source_path="/proc/stat",
                    collector_name=self.name,
                    poll_interval_ms=self.poll_interval_ms,
                    notes="Derived from /proc/stat counter deltas over sampling interval.",
                )
            )

        # Load averages & runnable entities (/proc/loadavg)
        load_txt, _ = read_sysfs_str("/proc/loadavg")
        if load_txt:
            lparts = load_txt.split()
            if len(lparts) >= 4:
                for idx, win in enumerate(("1m", "5m", "15m")):
                    try:
                        lv = float(lparts[idx])
                    except ValueError:
                        lv = None
                    readings.append(
                        MetricReading(
                            metric_id=f"cpu.load_avg.{win}",
                            sensor_id=f"procfs::proc_loadavg::cpu::load_{win}",
                            component_id=comp_id,
                            category=ComponentCategory.CPU,
                            raw_label=f"loadavg_{win}",
                            display_label=f"Load Average ({win})",
                            raw_value=lv,
                            value=lv,
                            unit="load",
                            measurement_kind=MeasurementKind.DIRECT,
                            quality=QualityStatus.VALIDATED,
                            timestamp_utc=now_iso,
                            source="procfs",
                            source_path="/proc/loadavg",
                            collector_name=self.name,
                            poll_interval_ms=self.poll_interval_ms,
                        )
                    )
                if "/" in lparts[3]:
                    run_s, tot_s = lparts[3].split("/", 1)
                    if run_s.isdigit():
                        readings.append(
                            MetricReading(
                                metric_id="cpu.running_threads",
                                sensor_id="procfs::proc_loadavg::cpu::running_threads",
                                component_id=comp_id,
                                category=ComponentCategory.CPU,
                                raw_label="running_entities",
                                display_label="Running Kernel Scheduling Entities",
                                raw_value=int(run_s),
                                value=int(run_s),
                                unit="threads",
                                measurement_kind=MeasurementKind.DIRECT,
                                quality=QualityStatus.VALIDATED,
                                timestamp_utc=now_iso,
                                source="procfs",
                                source_path="/proc/loadavg",
                                collector_name=self.name,
                                poll_interval_ms=self.poll_interval_ms,
                            )
                        )

        # ------------------------------------------------------------------
        # 2. Per-Logical-CPU Frequency & Utilization + Derived Physical Cores
        # ------------------------------------------------------------------
        logical_live: List[Dict[str, Any]] = []
        freqs_all: List[float] = []
        freqs_p: List[float] = []
        freqs_e: List[float] = []

        for lid, topo in self._logical_topology.items():
            cdir = f"/sys/devices/system/cpu/cpu{lid}/cpufreq"
            cur_khz, _ = read_sysfs_int(f"{cdir}/scaling_cur_freq")
            smin_khz, _ = read_sysfs_int(f"{cdir}/scaling_min_freq")
            smax_khz, _ = read_sysfs_int(f"{cdir}/scaling_max_freq")
            gov, _ = read_sysfs_str(f"{cdir}/scaling_governor")
            drv, _ = read_sysfs_str(f"{cdir}/scaling_driver")
            epp, _ = read_sysfs_str(f"{cdir}/energy_performance_preference")
            trans, _ = read_sysfs_int(f"{cdir}/stats/total_trans")

            cur_mhz = round(cur_khz / 1000.0, 1) if cur_khz is not None else None
            if cur_mhz is not None:
                freqs_all.append(cur_mhz)
                if topo["core_type"] == "P-core":
                    freqs_p.append(cur_mhz)
                elif topo["core_type"] == "E-core":
                    freqs_e.append(cur_mhz)

            u_info = logical_utils.get(lid, {})
            u_total = u_info.get("total")

            readings.append(
                MetricReading(
                    metric_id=f"cpu.logical.{lid}.utilization",
                    sensor_id=f"procfs::proc_stat::cpu{lid}::util_total",
                    component_id=comp_id,
                    category=ComponentCategory.CPU,
                    raw_label=f"cpu{lid}",
                    display_label=f"Logical CPU {lid} ({topo['core_type']}) Utilization",
                    raw_value=u_total,
                    value=u_total,
                    unit="%",
                    measurement_kind=MeasurementKind.DERIVED,
                    quality=QualityStatus.DERIVED,
                    timestamp_utc=now_iso,
                    source="procfs",
                    source_path="/proc/stat",
                    collector_name=self.name,
                    poll_interval_ms=self.poll_interval_ms,
                )
            )

            readings.append(
                MetricReading(
                    metric_id=f"cpu.logical.{lid}.frequency_mhz",
                    sensor_id=f"cpufreq::cpu{lid}::scaling_cur_freq",
                    component_id=comp_id,
                    category=ComponentCategory.CPU,
                    raw_label=f"cpu{lid}/scaling_cur_freq",
                    display_label=f"Logical CPU {lid} ({topo['core_type']}) Scaling Frequency",
                    raw_value=cur_khz,
                    value=cur_mhz,
                    unit="MHz",
                    measurement_kind=MeasurementKind.DIRECT,
                    quality=QualityStatus.VALIDATED,
                    timestamp_utc=now_iso,
                    source=drv or "cpufreq",
                    source_path=f"{cdir}/scaling_cur_freq",
                    driver=drv,
                    collector_name=self.name,
                    poll_interval_ms=self.poll_interval_ms,
                )
            )

            logical_live.append(
                {
                    **topo,
                    "utilization_pct": u_total,
                    "user_pct": u_info.get("user"),
                    "system_pct": u_info.get("system"),
                    "iowait_pct": u_info.get("iowait"),
                    "scaling_cur_mhz": cur_mhz,
                    "scaling_min_mhz": round(smin_khz / 1000.0, 1) if smin_khz else None,
                    "scaling_max_mhz": round(smax_khz / 1000.0, 1) if smax_khz else None,
                    "governor": gov,
                    "driver": drv,
                    "epp": epp,
                    "transitions": trans,
                }
            )

        if freqs_all:
            avg_freq = round(sum(freqs_all) / len(freqs_all), 1)
            max_freq = round(max(freqs_all), 1)
            readings.append(
                MetricReading(
                    metric_id="cpu.frequency.average_mhz",
                    sensor_id="cpufreq::package0::avg_scaling_freq",
                    component_id=comp_id,
                    category=ComponentCategory.CPU,
                    raw_label="mean(scaling_cur_freq)",
                    display_label="CPU Average Scaling Frequency",
                    raw_value=avg_freq,
                    value=avg_freq,
                    unit="MHz",
                    measurement_kind=MeasurementKind.DERIVED,
                    quality=QualityStatus.DERIVED,
                    timestamp_utc=now_iso,
                    source="intel_pstate",
                    source_path="/sys/devices/system/cpu/cpu*/cpufreq/scaling_cur_freq",
                    collector_name=self.name,
                    poll_interval_ms=self.poll_interval_ms,
                )
            )
            readings.append(
                MetricReading(
                    metric_id="cpu.frequency.peak_mhz",
                    sensor_id="cpufreq::package0::max_scaling_freq",
                    component_id=comp_id,
                    category=ComponentCategory.CPU,
                    raw_label="max(scaling_cur_freq)",
                    display_label="CPU Peak Active Core Frequency",
                    raw_value=max_freq,
                    value=max_freq,
                    unit="MHz",
                    measurement_kind=MeasurementKind.DERIVED,
                    quality=QualityStatus.DERIVED,
                    timestamp_utc=now_iso,
                    source="intel_pstate",
                    source_path="/sys/devices/system/cpu/cpu*/cpufreq/scaling_cur_freq",
                    collector_name=self.name,
                    poll_interval_ms=self.poll_interval_ms,
                )
            )

        # Probe hardware MSR effective frequency (APERF/MPERF via /dev/cpu/0/msr)
        msr_readable = os.access("/dev/cpu/0/msr", os.R_OK)
        if not msr_readable:
            readings.append(
                MetricReading(
                    metric_id="cpu.frequency.msr_effective_mhz",
                    sensor_id="msr::cpu0::aperf_mperf_effective_freq",
                    component_id=comp_id,
                    category=ComponentCategory.CPU,
                    raw_label="MSR IA32_APERF/IA32_MPERF",
                    display_label="CPU Direct MSR Effective Frequency (turbostat)",
                    raw_value=None,
                    value=None,
                    unit="MHz",
                    measurement_kind=MeasurementKind.DIRECT,
                    availability_status=AvailabilityStatus.INACCESSIBLE,
                    collection_status=CollectionStatus.PERMISSION_DENIED,
                    quality=QualityStatus.VALIDATED,
                    timestamp_utc=now_iso,
                    source="msr",
                    source_path="/dev/cpu/0/msr",
                    collector_name=self.name,
                    poll_interval_ms=self.poll_interval_ms,
                    permission_required="CAP_SYS_RAWIO (root) required for direct /dev/cpu/*/msr reads",
                    remediation_hint="Kernel intel_pstate scaling_cur_freq already incorporates APERF/MPERF feedback unprivileged; direct turbostat MSR access intentionally kept restricted for security.",
                    error_detail="Permission denied reading /dev/cpu/0/msr without CAP_SYS_RAWIO",
                )
            )

        # ------------------------------------------------------------------
        # 3. Coretemp DTS Temperatures (Package + Verified P-core/E-core Map)
        # ------------------------------------------------------------------
        core_temps_by_phys_id: Dict[int, float] = {}
        pkg_temp_c: Optional[float] = None
        for hw in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
            chip, _ = read_sysfs_str(f"{hw}/name")
            if chip != "coretemp":
                continue
            for inp in sorted(glob.glob(f"{hw}/temp*_input")):
                prefix = inp[:-6]  # strip _input
                chan = os.path.basename(prefix)
                lbl, _ = read_sysfs_str(f"{prefix}_label")
                raw_label = lbl or chan
                raw_mc, err = read_sysfs_int(inp)
                max_mc, _ = read_sysfs_int(f"{prefix}_max")
                crit_mc, _ = read_sysfs_int(f"{prefix}_crit")
                alarm_v, _ = read_sysfs_int(f"{prefix}_crit_alarm")

                val_c = round(raw_mc / 1000.0, 2) if (raw_mc is not None and not err) else None
                warn_c = filter_valid_temp_threshold_celsius(
                    max_mc / 1000.0 if max_mc is not None else None
                )
                crit_c = filter_valid_temp_threshold_celsius(
                    crit_mc / 1000.0 if crit_mc is not None else None
                )
                # On Intel Alder Lake coretemp, both temp_max and temp_crit are TjMax (100.0 C);
                # keep critical=100.0 C and avoid identical warning=critical unless distinct.
                if warn_c is not None and crit_c is not None and warn_c >= crit_c:
                    warn_c = None

                sid, prov = build_stable_sensor_id("hwmon", hw, "coretemp", raw_label)
                dup_group: Optional[str] = None
                metric_id: str
                disp: str

                if raw_label.startswith("Package id"):
                    pkg_temp_c = val_c
                    metric_id = "cpu.package.temperature"
                    disp = "CPU Package Temperature (DTS)"
                    dup_group = "dup:cpu.package.temp"
                elif raw_label.startswith("Core "):
                    cid_str = raw_label.split("Core ", 1)[1].strip()
                    if cid_str.isdigit():
                        pcid = int(cid_str)
                        if val_c is not None:
                            core_temps_by_phys_id[pcid] = val_c
                        ctype = self._physical_cores.get(pcid, {}).get("core_type", "Core")
                        metric_id = f"cpu.core.{pcid}.temperature"
                        disp = f"CPU Physical Core {pcid} ({ctype}) Temperature"
                    else:
                        metric_id = f"cpu.coretemp.{chan}.temperature"
                        disp = f"CPU {raw_label} Temperature"
                else:
                    metric_id = f"cpu.coretemp.{chan}.temperature"
                    disp = f"CPU {raw_label} Temperature"

                sev = (
                    HealthSeverity.CRITICAL
                    if alarm_v == 1
                    else HealthSeverity.NORMAL
                )
                readings.append(
                    MetricReading(
                        metric_id=metric_id,
                        sensor_id=sid,
                        component_id=comp_id,
                        category=ComponentCategory.CPU,
                        raw_label=raw_label,
                        display_label=disp,
                        chip_name="coretemp",
                        raw_value=raw_mc,
                        value=val_c,
                        unit="C",
                        measurement_kind=MeasurementKind.DIRECT,
                        availability_status=AvailabilityStatus.AVAILABLE,
                        collection_status=(
                            CollectionStatus.SUCCESS if err is None else CollectionStatus.COLLECTION_ERROR
                        ),
                        health_severity=sev,
                        quality=QualityStatus.VALIDATED,
                        timestamp_utc=now_iso,
                        source="coretemp",
                        source_path=os.path.realpath(inp),
                        driver="coretemp",
                        collector_name=self.name,
                        poll_interval_ms=self.poll_interval_ms,
                        warning_threshold=warn_c,
                        critical_threshold=crit_c,
                        threshold_source=ThresholdSource.HARDWARE_DEFINED if crit_c else None,
                        duplicate_group_id=dup_group,
                        is_primary_in_group=True,
                        is_provisional_id=prov,
                        error_detail=err,
                    )
                )

        # Build verified Physical Core aggregation (labeled DERIVED per Section 6.B!)
        physical_live: List[Dict[str, Any]] = []
        for idx, (pcid, pinfo) in enumerate(self._physical_cores.items()):
            lids: List[int] = pinfo["logical_cpus"]
            thread_utils = [
                logical_utils[l]["total"]
                for l in lids
                if l in logical_utils and logical_utils[l].get("total") is not None
            ]
            derived_util: Optional[float] = None
            if len(thread_utils) == len(lids) and len(thread_utils) > 0:
                derived_util = round(sum(thread_utils) / len(thread_utils), 2)

            readings.append(
                MetricReading(
                    metric_id=f"cpu.physical_core.{pcid}.utilization",
                    sensor_id=f"derived::cpu_topology::core_{pcid}::utilization",
                    component_id=comp_id,
                    category=ComponentCategory.CPU,
                    raw_label=f"mean(cpu{lids})",
                    display_label=f"Physical Core {pcid} ({pinfo['core_type']}, #{idx}) Derived Utilization",
                    raw_value=derived_util,
                    value=derived_util,
                    unit="%",
                    measurement_kind=MeasurementKind.DERIVED,
                    quality=QualityStatus.DERIVED,
                    timestamp_utc=now_iso,
                    source="topology+procfs",
                    source_path=f"/sys/devices/system/cpu/cpu{lids[0]}/topology",
                    collector_name=self.name,
                    poll_interval_ms=self.poll_interval_ms,
                    notes=f"Derived mean utilization across verified SMT thread siblings {lids}.",
                )
            )

            thread_freqs = [
                next((x["scaling_cur_mhz"] for x in logical_live if x["logical_id"] == l), None)
                for l in lids
            ]
            valid_tf = [f for f in thread_freqs if f is not None]
            physical_live.append(
                {
                    "index": idx,
                    "physical_core_id": pcid,
                    "core_type": pinfo["core_type"],
                    "logical_cpus": lids,
                    "max_turbo_mhz": pinfo["max_turbo_mhz"],
                    "derived_utilization_pct": derived_util,
                    "max_thread_freq_mhz": max(valid_tf) if valid_tf else None,
                    "temperature_c": core_temps_by_phys_id.get(pcid),
                }
            )

        # ------------------------------------------------------------------
        # 4. Thermal Throttle Counters (/sys/devices/system/cpu/cpu0/thermal_throttle)
        # ------------------------------------------------------------------
        pkg_throt_cnt, _ = read_sysfs_int(
            "/sys/devices/system/cpu/cpu0/thermal_throttle/package_throttle_count"
        )
        pkg_throt_ms, _ = read_sysfs_int(
            "/sys/devices/system/cpu/cpu0/thermal_throttle/package_throttle_total_time_ms"
        )
        if pkg_throt_cnt is not None:
            readings.append(
                MetricReading(
                    metric_id="cpu.thermal_throttle.package_count",
                    sensor_id="sysfs::cpu0_thermal_throttle::package_throttle_count",
                    component_id=comp_id,
                    category=ComponentCategory.CPU,
                    raw_label="package_throttle_count",
                    display_label="CPU Package Thermal Throttle Count (Boot Cumulative)",
                    raw_value=pkg_throt_cnt,
                    value=pkg_throt_cnt,
                    unit="events",
                    measurement_kind=MeasurementKind.CUMULATIVE,
                    quality=QualityStatus.VALIDATED,
                    timestamp_utc=now_iso,
                    source="sysfs",
                    source_path="/sys/devices/system/cpu/cpu0/thermal_throttle/package_throttle_count",
                    collector_name=self.name,
                    poll_interval_ms=self.poll_interval_ms,
                )
            )
        active_throttling: Optional[bool] = None
        if pkg_throt_ms is not None:
            if self._prev_pkg_throttle_ms is not None:
                active_throttling = pkg_throt_ms > self._prev_pkg_throttle_ms
            self._prev_pkg_throttle_ms = pkg_throt_ms
            readings.append(
                MetricReading(
                    metric_id="cpu.thermal_throttle.package_time_ms",
                    sensor_id="sysfs::cpu0_thermal_throttle::package_throttle_total_time_ms",
                    component_id=comp_id,
                    category=ComponentCategory.CPU,
                    raw_label="package_throttle_total_time_ms",
                    display_label="CPU Package Thermal Throttle Time (Boot Cumulative)",
                    raw_value=pkg_throt_ms,
                    value=pkg_throt_ms,
                    unit="ms",
                    measurement_kind=MeasurementKind.CUMULATIVE,
                    quality=QualityStatus.VALIDATED,
                    timestamp_utc=now_iso,
                    source="sysfs",
                    source_path="/sys/devices/system/cpu/cpu0/thermal_throttle/package_throttle_total_time_ms",
                    collector_name=self.name,
                    poll_interval_ms=self.poll_interval_ms,
                )
            )

        # ------------------------------------------------------------------
        # 5. Intel RAPL Powercap Domains (/sys/class/powercap/intel-rapl*)
        # ------------------------------------------------------------------
        rapl_domains_info: List[Dict[str, Any]] = []
        exposed_domain_names: Set[str] = set()

        for dom_link in sorted(glob.glob("/sys/class/powercap/intel-rapl*:*")):
            dom_real = os.path.realpath(dom_link)
            dom_key = os.path.basename(dom_link)  # e.g., intel-rapl:0, intel-rapl:0:0, intel-rapl-mmio:0
            dname, _ = read_sysfs_str(f"{dom_real}/name")
            if not dname:
                continue
            exposed_domain_names.add(dname.lower())
            max_range_uj, _ = read_sysfs_int(f"{dom_real}/max_energy_range_uj")

            # Read exposed PL1/PL2/PL4 power limits (readable unprivileged!)
            constraints: Dict[str, float] = {}
            for cf in sorted(glob.glob(f"{dom_real}/constraint_*_name")):
                cidx = os.path.basename(cf).split("_")[1]
                cname, _ = read_sysfs_str(cf)
                puw, _ = read_sysfs_int(f"{dom_real}/constraint_{cidx}_power_limit_uw")
                if cname and puw is not None and puw > 0:
                    pw_w = round(puw / 1_000_000.0, 2)
                    constraints[cname] = pw_w
                    readings.append(
                        MetricReading(
                            metric_id=f"cpu.rapl.{dom_key.replace(':', '_')}.limit_{cname}_w",
                            sensor_id=f"powercap::{dom_key}::limit_{cname}",
                            component_id=comp_id,
                            category=ComponentCategory.CPU,
                            raw_label=f"{dom_key}/{cname}_power_limit_uw",
                            display_label=f"RAPL {dname} ({dom_key}) {cname.replace('_', ' ').title()} Power Limit",
                            raw_value=puw,
                            value=pw_w,
                            unit="W",
                            measurement_kind=MeasurementKind.DIRECT,
                            quality=QualityStatus.VALIDATED,
                            timestamp_utc=now_iso,
                            source="intel_rapl",
                            source_path=f"{dom_real}/constraint_{cidx}_power_limit_uw",
                            collector_name=self.name,
                            poll_interval_ms=self.poll_interval_ms,
                        )
                    )

            # Attempt reading energy_uj
            e_path = f"{dom_real}/energy_uj"
            e_uj, e_err = read_sysfs_int(e_path)
            is_mmio = "mmio" in dom_key
            slug_dom = dom_key.replace(":", "_").replace("-", "_")
            friendly_metric = (
                "cpu.power.package_avg_w"
                if dom_key == "intel-rapl:0"
                else f"cpu.rapl.{slug_dom}.avg_power_w"
            )

            if e_err == "permission_denied":
                readings.append(
                    MetricReading(
                        metric_id=friendly_metric,
                        sensor_id=f"powercap::{dom_key}::derived_power_w",
                        component_id=comp_id,
                        category=ComponentCategory.CPU,
                        raw_label=f"{dom_key}/energy_uj delta/dt",
                        display_label=f"RAPL {dname} ({'MMIO' if is_mmio else 'MSR'}) Derived Average Power",
                        raw_value=None,
                        value=None,  # NEVER 0!
                        unit="W",
                        measurement_kind=MeasurementKind.DERIVED,
                        availability_status=AvailabilityStatus.INACCESSIBLE,
                        collection_status=CollectionStatus.PERMISSION_DENIED,
                        quality=QualityStatus.DERIVED,
                        timestamp_utc=now_iso,
                        source="intel_rapl",
                        source_path=e_path,
                        collector_name=self.name,
                        poll_interval_ms=self.poll_interval_ms,
                        permission_required="Read permission on /sys/class/powercap/intel-rapl*/energy_uj (mode 0400 root:root due to Linux PLATYPUS CVE-2020-8694 mitigation)",
                        remediation_hint="sudo chmod o+r /sys/devices/virtual/powercap/intel-rapl*/*/energy_uj /sys/devices/virtual/powercap/intel-rapl*/*/*/energy_uj (or install optional read-only udev rule in docs/PERMISSIONS.md)",
                        error_detail="Permission denied (0400 root:root)",
                    )
                )
                rapl_domains_info.append(
                    {
                        "domain_key": dom_key,
                        "name": dname,
                        "interface": "MMIO" if is_mmio else "MSR",
                        "accessible": False,
                        "error": "permission_denied (0400 root:root)",
                        "energy_j": None,
                        "derived_power_w": None,
                        "max_range_j": round(max_range_uj / 1e6, 2) if max_range_uj else None,
                        "power_limits_w": constraints,
                    }
                )
            elif e_uj is not None and e_err is None:
                energy_j = round(e_uj / 1_000_000.0, 3)
                readings.append(
                    MetricReading(
                        metric_id=f"cpu.rapl.{slug_dom}.energy_j",
                        sensor_id=f"powercap::{dom_key}::energy_uj",
                        component_id=comp_id,
                        category=ComponentCategory.CPU,
                        raw_label=f"{dom_key}/energy_uj",
                        display_label=f"RAPL {dname} ({'MMIO' if is_mmio else 'MSR'}) Cumulative Energy",
                        raw_value=e_uj,
                        value=energy_j,
                        unit="J",
                        measurement_kind=MeasurementKind.CUMULATIVE,
                        quality=QualityStatus.VALIDATED,
                        timestamp_utc=now_iso,
                        source="intel_rapl",
                        source_path=e_path,
                        collector_name=self.name,
                        poll_interval_ms=self.poll_interval_ms,
                    )
                )

                derived_w: Optional[float] = None
                prev_e = self._prev_rapl.get(dom_key)
                self._prev_rapl[dom_key] = (e_uj, now_mono)
                if prev_e is not None:
                    dt = now_mono - prev_e[1]
                    if dt > 0.05:
                        if e_uj >= prev_e[0]:
                            de_uj = e_uj - prev_e[0]
                        elif max_range_uj and max_range_uj > prev_e[0]:
                            # Documented counter wraparound handling (Section 6.E)
                            de_uj = (max_range_uj - prev_e[0]) + e_uj
                        else:
                            de_uj = 0
                        pw = (de_uj / 1_000_000.0) / dt
                        if 0.0 <= pw <= 500.0:
                            derived_w = round(pw, 2)

                readings.append(
                    MetricReading(
                        metric_id=friendly_metric,
                        sensor_id=f"powercap::{dom_key}::derived_power_w",
                        component_id=comp_id,
                        category=ComponentCategory.CPU,
                        raw_label=f"{dom_key}/energy_uj delta/dt",
                        display_label=f"RAPL {dname} ({'MMIO' if is_mmio else 'MSR'}) Derived Average Power",
                        raw_value=e_uj,
                        value=derived_w,
                        unit="W",
                        measurement_kind=MeasurementKind.DERIVED,
                        quality=QualityStatus.DERIVED,
                        timestamp_utc=now_iso,
                        source="intel_rapl",
                        source_path=e_path,
                        collector_name=self.name,
                        poll_interval_ms=self.poll_interval_ms,
                        duplicate_group_id="dup:cpu.rapl.package_power" if dname == "package-0" else None,
                        is_primary_in_group=(not is_mmio),
                        notes="Derived average power P_avg = (E2 - E1) / (t2 - t1) with max_energy_range_uj wraparound handling.",
                    )
                )
                rapl_domains_info.append(
                    {
                        "domain_key": dom_key,
                        "name": dname,
                        "interface": "MMIO" if is_mmio else "MSR",
                        "accessible": True,
                        "error": None,
                        "energy_j": energy_j,
                        "derived_power_w": derived_w,
                        "max_range_j": round(max_range_uj / 1e6, 2) if max_range_uj else None,
                        "power_limits_w": constraints,
                    }
                )

        # Explicitly report DRAM RAPL domain if hardware/BIOS does not expose it
        if "dram" not in exposed_domain_names:
            readings.append(
                MetricReading(
                    metric_id="cpu.rapl.dram.avg_power_w",
                    sensor_id="powercap::intel_rapl::dram::derived_power_w",
                    component_id=comp_id,
                    category=ComponentCategory.CPU,
                    raw_label="intel-rapl/dram",
                    display_label="RAPL DRAM Domain Power",
                    raw_value=None,
                    value=None,
                    unit="W",
                    measurement_kind=MeasurementKind.DERIVED,
                    availability_status=AvailabilityStatus.NOT_EXPOSED,
                    collection_status=CollectionStatus.UNSUPPORTED_OPERATION,
                    quality=QualityStatus.VALIDATED,
                    timestamp_utc=now_iso,
                    source="intel_rapl",
                    source_path="/sys/class/powercap",
                    collector_name=self.name,
                    poll_interval_ms=self.poll_interval_ms,
                    error_detail="DRAM RAPL sub-domain is not exposed by Alder Lake-H mobile firmware (exposed domains: package-0, core, uncore, psys).",
                )
            )

        # Intel P-state global state
        no_turbo, _ = read_sysfs_int("/sys/devices/system/cpu/intel_pstate/no_turbo")
        max_perf_pct, _ = read_sysfs_int("/sys/devices/system/cpu/intel_pstate/max_perf_pct")
        min_perf_pct, _ = read_sysfs_int("/sys/devices/system/cpu/intel_pstate/min_perf_pct")

        self._registry.set_subsystem_payload(
            "cpu",
            {
                "timestamp_utc": now_iso,
                "static": self._static_info,
                "utilization": overall_util,
                "package_temperature_c": pkg_temp_c,
                "avg_freq_mhz": round(sum(freqs_all) / len(freqs_all), 1) if freqs_all else None,
                "peak_freq_mhz": round(max(freqs_all), 1) if freqs_all else None,
                "avg_p_core_freq_mhz": round(sum(freqs_p) / len(freqs_p), 1) if freqs_p else None,
                "avg_e_core_freq_mhz": round(sum(freqs_e) / len(freqs_e), 1) if freqs_e else None,
                "pstate": {
                    "turbo_enabled": (no_turbo == 0) if no_turbo is not None else None,
                    "max_perf_pct": max_perf_pct,
                    "min_perf_pct": min_perf_pct,
                },
                "throttling": {
                    "package_throttle_count": pkg_throt_cnt,
                    "package_throttle_total_time_ms": pkg_throt_ms,
                    "currently_throttling": active_throttling,
                },
                "logical_cpus": logical_live,
                "physical_cores": physical_live,
                "rapl_domains": rapl_domains_info,
            },
        )

        return [comp], readings
