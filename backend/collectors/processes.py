"""Read-Only Interactive Process & Workload Resource Monitor (Section 17)."""
from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Dict, List, Optional, Tuple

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
from .base import BaseCollector


class ProcessesCollector(BaseCollector):
    """
    Non-blocking process telemetry collector correlating /proc, psutil, NVML VRAM,
    and Intel i915 fdinfo shared memory.
    STRICTLY READ-ONLY: zero process kill/signal/renice operations exist.
    """

    name = "processes"
    default_timeout_sec = 6.0

    def __init__(self, registry: SensorRegistry, poll_interval_ms: int = 2000) -> None:
        super().__init__(poll_interval_ms=poll_interval_ms)
        self._registry = registry
        self._proc_cache: Dict[int, psutil.Process] = {}
        self._prev_io: Dict[int, Tuple[int, int, float]] = {}
        self._logical_cpus = max(1, psutil.cpu_count(logical=True) or 1)

    async def collect(self) -> Tuple[List[ComponentDescriptor], List[MetricReading]]:
        nv_payload = self._registry.get_subsystem_payload("nvidia_gpu")
        igpu_payload = self._registry.get_subsystem_payload("intel_igpu")
        comp, readings, payload = await asyncio.to_thread(
            self._collect_sync, nv_payload, igpu_payload
        )
        self._registry.set_subsystem_payload("processes", payload)
        return [comp], readings

    def _collect_sync(
        self, nv_payload: Dict[str, Any], igpu_payload: Dict[str, Any]
    ) -> Tuple[ComponentDescriptor, List[MetricReading], Dict[str, Any]]:
        now_iso = utc_now_iso()
        now_ep = time.time()
        now_mono = time.monotonic()

        # Pull GPU process associations from NVIDIA & Intel iGPU payloads
        nv_procs_by_pid: Dict[int, Dict[str, Any]] = {}
        for gp in nv_payload.get("processes") or []:
            nv_procs_by_pid[int(gp["pid"])] = gp

        igpu_procs_by_pid: Dict[int, Dict[str, Any]] = {}
        for ip in igpu_payload.get("clients") or []:
            igpu_procs_by_pid[int(ip["pid"])] = ip

        seen_pids: set[int] = set()
        rows: List[Dict[str, Any]] = []
        app_groups: Dict[str, Dict[str, Any]] = {}

        for p in psutil.process_iter(["pid", "name", "exe", "username", "status", "num_threads", "create_time", "memory_info", "memory_percent"]):
            try:
                info = p.info
                pid = int(info["pid"])
                seen_pids.add(pid)

                cached_p = self._proc_cache.get(pid)
                if cached_p is None or cached_p.create_time() != info["create_time"]:
                    self._proc_cache[pid] = p
                    cached_p = p

                # Non-blocking CPU delta since previous sample
                raw_cpu_pct = cached_p.cpu_percent(interval=None)
                norm_cpu_pct = round(raw_cpu_pct / self._logical_cpus, 2)
                thread_cpu_pct = round(raw_cpu_pct, 1)

                minfo = info.get("memory_info")
                rss_b = int(minfo.rss) if minfo else 0
                vms_b = int(minfo.vms) if minfo else 0
                mem_pct = round(float(info.get("memory_percent") or 0.0), 2)

                # Disk I/O counters (only accessible for user-owned processes when unprivileged)
                read_bytes_cum: Optional[int] = None
                write_bytes_cum: Optional[int] = None
                read_bps: Optional[float] = None
                write_bps: Optional[float] = None
                try:
                    io_c = cached_p.io_counters()
                    read_bytes_cum = int(io_c.read_bytes)
                    write_bytes_cum = int(io_c.write_bytes)
                    prev_io = self._prev_io.get(pid)
                    self._prev_io[pid] = (read_bytes_cum, write_bytes_cum, now_mono)
                    if prev_io is not None:
                        dt = now_mono - prev_io[2]
                        if dt > 0.05:
                            read_bps = round(max(0, read_bytes_cum - prev_io[0]) / dt, 1)
                            write_bps = round(max(0, write_bytes_cum - prev_io[1]) / dt, 1)
                except (psutil.AccessDenied, psutil.NoSuchProcess, OSError):
                    pass

                nv_rec = nv_procs_by_pid.get(pid)
                ig_rec = igpu_procs_by_pid.get(pid)
                gpu_badges: List[str] = []
                if nv_rec:
                    gpu_badges.append("NVIDIA RTX 3060")
                if ig_rec:
                    gpu_badges.append("Intel UHD iGPU")

                nv_vram_b = nv_rec.get("used_vram_bytes") if nv_rec else None
                ig_mem_b = ig_rec.get("shared_system_resident_bytes") if ig_rec else None

                pname = info.get("name") or f"pid-{pid}"
                exe_path = info.get("exe") or None
                ctime = info.get("create_time")
                uptime_sec = max(0, int(now_ep - ctime)) if ctime else None

                row = {
                    "pid": pid,
                    "name": pname,
                    "exe": exe_path,
                    "username": info.get("username"),
                    "status": info.get("status"),
                    "threads": info.get("num_threads"),
                    "uptime_sec": uptime_sec,
                    "cpu_system_pct": norm_cpu_pct,   # 0-100% of total 16-thread CPU capacity
                    "cpu_thread_pct": thread_cpu_pct, # 0-1600% Solaris/top thread scale
                    "rss_bytes": rss_b,
                    "vms_bytes": vms_b,
                    "memory_pct": mem_pct,
                    "io_read_bytes_cumulative": read_bytes_cum,
                    "io_write_bytes_cumulative": write_bytes_cum,
                    "io_read_bps": read_bps,
                    "io_write_bps": write_bps,
                    "gpus": gpu_badges,
                    "nvidia_vram_bytes": nv_vram_b,
                    "nvidia_workload": nv_rec.get("workload_type") if nv_rec else None,
                    "intel_igpu_shared_bytes": ig_mem_b,
                }
                rows.append(row)

                # Group by application name
                grp = app_groups.setdefault(
                    pname,
                    {
                        "app_name": pname,
                        "process_count": 0,
                        "total_threads": 0,
                        "cpu_system_pct": 0.0,
                        "rss_bytes": 0,
                        "memory_pct": 0.0,
                        "io_read_bps": 0.0,
                        "io_write_bps": 0.0,
                        "nvidia_vram_bytes": 0,
                        "intel_igpu_shared_bytes": 0,
                    },
                )
                grp["process_count"] += 1
                grp["total_threads"] += int(info.get("num_threads") or 0)
                grp["cpu_system_pct"] = round(grp["cpu_system_pct"] + norm_cpu_pct, 2)
                grp["rss_bytes"] += rss_b
                grp["memory_pct"] = round(grp["memory_pct"] + mem_pct, 2)
                if read_bps:
                    grp["io_read_bps"] = round(grp["io_read_bps"] + read_bps, 1)
                if write_bps:
                    grp["io_write_bps"] = round(grp["io_write_bps"] + write_bps, 1)
                if nv_vram_b:
                    grp["nvidia_vram_bytes"] += nv_vram_b
                if ig_mem_b:
                    grp["intel_igpu_shared_bytes"] += ig_mem_b

            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        # Garbage-collect exited PIDs so caches never leak memory over extended sessions!
        stale_pids = set(self._proc_cache.keys()) - seen_pids
        for sp in stale_pids:
            self._proc_cache.pop(sp, None)
            self._prev_io.pop(sp, None)

        # Keep top 250 processes across CPU, RAM, GPU, and Disk I/O so WebSocket payload stays nimble
        top_cpu = sorted(rows, key=lambda r: (r["cpu_system_pct"], r["rss_bytes"]), reverse=True)
        important_pids = {r["pid"] for r in top_cpu[:150]}
        important_pids.update(r["pid"] for r in sorted(rows, key=lambda r: r["rss_bytes"], reverse=True)[:100])
        important_pids.update(r["pid"] for r in rows if r["gpus"] or (r["io_read_bps"] or 0) > 0 or (r["io_write_bps"] or 0) > 0)

        filtered_rows = [r for r in top_cpu if r["pid"] in important_pids]
        grouped_list = sorted(
            app_groups.values(),
            key=lambda g: (g["cpu_system_pct"], g["rss_bytes"]),
            reverse=True,
        )[:100]

        comp = ComponentDescriptor(
            component_id="system-processes-0",
            category=ComponentCategory.PROCESS,
            name="Linux Process & GPU Workload Table (Read-Only)",
            device_path="/proc",
            discovered_at_utc=now_iso,
            updated_at_utc=now_iso,
            metadata={"total_processes": len(rows), "read_only_enforced": True},
        )
        readings = [
            MetricReading(
                metric_id="system.processes.total_count",
                sensor_id="procfs::proc::total_processes",
                component_id="system-processes-0",
                category=ComponentCategory.PROCESS,
                raw_label="process_count",
                display_label="Total Active OS Processes",
                raw_value=len(rows),
                value=len(rows),
                unit="processes",
                measurement_kind=MeasurementKind.DIRECT,
                quality=QualityStatus.VALIDATED,
                timestamp_utc=now_iso,
                source="procfs",
                source_path="/proc",
                collector_name=self.name,
                poll_interval_ms=self.poll_interval_ms,
            )
        ]

        payload = {
            "timestamp_utc": now_iso,
            "total_process_count": len(rows),
            "logical_cpus": self._logical_cpus,
            "read_only_notice": "Process termination, signaling, and priority changes are disabled by security policy.",
            "processes": filtered_rows,
            "application_groups": grouped_list,
        }

        return comp, readings, payload
