"""Central TelemetryManager orchestrating independent collectors, storage, alerts, and WebSockets."""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Dict, List, Optional, Set

from fastapi import WebSocket

from .alerts import AlertEngine
from .collectors.base import BaseCollector
from .collectors.battery_power import BatteryPowerCollector
from .collectors.cpu import CpuCollector
from .collectors.diagnostics import DiagnosticsCollector
from .collectors.intel_igpu import IntelIgpuCollector
from .collectors.memory import MemoryCollector
from .collectors.motherboard import MotherboardCollector
from .collectors.network import NetworkCollector
from .collectors.nvidia_gpu import NvidiaGpuCollector
from .collectors.peripherals import PeripheralsCollector
from .collectors.processes import ProcessesCollector
from .collectors.storage import StorageCollector
from .collectors.thermal_fans import ThermalFansCollector
from .config import AppConfig
from .identity import utc_now_iso
from .models import CollectorHealthStatus, ComponentDescriptor, MetricReading
from .registry import SensorRegistry
from .storage import TelemetryStorage

logger = logging.getLogger("hwobs.manager")


class TelemetryManager:
    def __init__(self, config: AppConfig) -> None:
        self.config = config
        self.registry = SensorRegistry()
        self.storage = TelemetryStorage(config.storage)
        self.alerts = AlertEngine(self.storage)
        self._ws_clients: Set[WebSocket] = set()
        self._broadcast_task: Optional[asyncio.Task[None]] = None
        self._stop_event = asyncio.Event()
        self.started_at_utc = utc_now_iso()

        iv = config.polling_intervals_ms
        self.collectors: Dict[str, BaseCollector] = {
            "cpu": CpuCollector(self.registry, poll_interval_ms=iv.get("cpu", 1000)),
            "nvidia_gpu": NvidiaGpuCollector(self.registry, poll_interval_ms=iv.get("nvidia_gpu", 1000)),
            "intel_igpu": IntelIgpuCollector(self.registry, poll_interval_ms=iv.get("intel_igpu", 1500)),
            "memory": MemoryCollector(self.registry, poll_interval_ms=iv.get("memory", 1000)),
            "storage_io": StorageCollector(
                self.registry,
                storage=self.storage,
                poll_interval_ms=iv.get("storage_io", 1000),
                smart_interval_ms=iv.get("storage_smart", 30000),
                fs_interval_ms=iv.get("storage_fs", 20000),
            ),
            "thermal_fans": ThermalFansCollector(self.registry, poll_interval_ms=iv.get("thermal_fans", 1500)),
            "battery_power": BatteryPowerCollector(self.registry, poll_interval_ms=iv.get("battery_power", 3000)),
            "motherboard": MotherboardCollector(self.registry, poll_interval_ms=iv.get("motherboard", 2000)),
            "network": NetworkCollector(self.registry, poll_interval_ms=iv.get("network", 1000)),
            "peripherals": PeripheralsCollector(self.registry, poll_interval_ms=iv.get("peripherals", 30000)),
            "processes": ProcessesCollector(self.registry, poll_interval_ms=iv.get("processes", 2000)),
            "diagnostics": DiagnosticsCollector(
                self.registry,
                storage=self.storage,
                ws_clients_getter=lambda: len(self._ws_clients),
                poll_interval_ms=iv.get("diagnostics", 15000),
            ),
        }

    async def start(self) -> None:
        await self.storage.initialize()
        await self.alerts.initialize()

        # Perform initial warm-up pass across fast collectors so very first HTTP/WS response has counter deltas!
        for c in self.collectors.values():
            await c.initialize()

        await asyncio.gather(
            *(c.run_once(self._on_collector_readings) for c in self.collectors.values()),
            return_exceptions=True,
        )
        await asyncio.sleep(0.15)
        # Second quick pass on delta collectors so CPU/Disk/Net rates are immediately populated
        for fast_key in ("cpu", "intel_igpu", "memory", "storage_io", "network", "processes"):
            await self.collectors[fast_key].run_once(self._on_collector_readings)

        self._stop_event.clear()
        for c in self.collectors.values():
            c.start(self._on_collector_readings)

        self._broadcast_task = asyncio.create_task(
            self._ws_broadcast_loop(), name="ws-telemetry-broadcaster"
        )
        logger.info("TelemetryManager started with %d independent collectors.", len(self.collectors))

    async def stop(self) -> None:
        self._stop_event.set()
        if self._broadcast_task is not None:
            self._broadcast_task.cancel()
            try:
                await self._broadcast_task
            except asyncio.CancelledError:
                pass
            self._broadcast_task = None

        await asyncio.gather(*(c.stop() for c in self.collectors.values()), return_exceptions=True)
        await self.storage.shutdown()
        logger.info("TelemetryManager stopped cleanly.")

    async def _on_collector_readings(
        self,
        collector_name: str,
        components: List[ComponentDescriptor],
        readings: List[MetricReading],
    ) -> None:
        for comp in components:
            self.registry.register_component(comp)
        accepted = self.registry.ingest_readings(readings)
        await self.alerts.evaluate_readings(accepted)
        self.storage.enqueue_batch(components, accepted)

    async def register_ws(self, ws: WebSocket) -> None:
        await ws.accept()
        self._ws_clients.add(ws)
        # Immediately push full initial snapshot on connection
        try:
            await ws.send_text(json.dumps(self.build_live_frame(), default=str))
        except Exception:
            self._ws_clients.discard(ws)

    def unregister_ws(self, ws: WebSocket) -> None:
        self._ws_clients.discard(ws)

    async def _ws_broadcast_loop(self) -> None:
        interval_sec = max(0.25, self.config.server.ws_broadcast_interval_ms / 1000.0)
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval_sec)
            except asyncio.TimeoutError:
                if not self._ws_clients:
                    continue
                payload_txt = json.dumps(self.build_live_frame(), default=str)
                dead: List[WebSocket] = []
                for ws in list(self._ws_clients):
                    try:
                        await asyncio.wait_for(ws.send_text(payload_txt), timeout=1.5)
                    except Exception:
                        dead.append(ws)
                for d in dead:
                    self._ws_clients.discard(d)

    def _metric_val(self, metric_id: str) -> Any:
        m = self.registry.get_metric(metric_id)
        return m.value if m is not None else None

    def build_overview_summary(self) -> Dict[str, Any]:
        """Compose authoritative Overview metrics (unavailable values stay None, NEVER 0)."""
        return {
            "cpu_util_pct": self._metric_val("cpu.utilization.total"),
            "cpu_temp_c": self._metric_val("cpu.package.temperature"),
            "cpu_avg_freq_mhz": self._metric_val("cpu.frequency.average_mhz"),
            "cpu_peak_freq_mhz": self._metric_val("cpu.frequency.peak_mhz"),
            "cpu_package_power_w": self._metric_val("cpu.power.package_avg_w"),
            "nvidia_util_pct": self._metric_val("nvidia.utilization.gpu"),
            "nvidia_mem_bus_pct": self._metric_val("nvidia.utilization.memory_interface"),
            "nvidia_temp_c": self._metric_val("nvidia.temperature.gpu"),
            "nvidia_power_w": self._metric_val("nvidia.power.draw_w"),
            "nvidia_vram_used_bytes": self._metric_val("nvidia.memory.used_bytes"),
            "nvidia_vram_total_bytes": self._metric_val("nvidia.memory.total_bytes"),
            "nvidia_vram_used_pct": self._metric_val("nvidia.memory.used_percent"),
            "intel_igpu_freq_mhz": self._metric_val("intel_igpu.frequency.actual_mhz"),
            "intel_igpu_gt_active_pct": self._metric_val("intel_igpu.utilization.gt_active_derived_pct"),
            "intel_igpu_render_pct": self._metric_val("intel_igpu.engine.render.busy_pct"),
            "intel_igpu_shared_mem_bytes": self._metric_val("intel_igpu.memory.shared_resident_bytes"),
            "ram_used_bytes": self._metric_val("memory.used_bytes"),
            "ram_total_bytes": self._metric_val("memory.os_total_bytes"),
            "ram_used_pct": self._metric_val("memory.used_percent"),
            "swap_used_bytes": self._metric_val("memory.swap.used_bytes"),
            "swap_total_bytes": self._metric_val("memory.swap.total_bytes"),
            "swap_used_pct": self._metric_val("memory.swap.used_percent"),
            "ssd_composite_temp_c": self._metric_val("storage.nvme.temperature.composite"),
            "ssd_sensor2_temp_c": self._metric_val("storage.nvme.temperature.sensor_2"),
            "ssd_smart_passed": self._metric_val("storage.nvme.smart.health_passed"),
            "ssd_percent_used": self._metric_val("storage.nvme.smart.percentage_used"),
            "ssd_read_bps": self._metric_val("storage.nvme0n1.read_bps"),
            "ssd_write_bps": self._metric_val("storage.nvme0n1.write_bps"),
            "ssd_util_pct": self._metric_val("storage.nvme0n1.utilization_pct"),
            "battery_pct": self._metric_val("battery.bat0.percentage"),
            "battery_status": self._metric_val("battery.bat0.status"),
            "battery_temp_c": self._metric_val("battery.bat0.temperature"),
            "battery_health_pct": self._metric_val("battery.bat0.derived_health_pct"),
            "ac_online": self._metric_val("power.ac.ac.online"),
            "cpu_fan_rpm": self._metric_val("fan.fan1.rpm"),
            "gpu_fan_rpm": self._metric_val("fan.fan2.rpm"),
            "net_rx_bps": self._metric_val("network.physical.rx_bytes_per_sec"),
            "net_tx_bps": self._metric_val("network.physical.tx_bytes_per_sec"),
            "uptime_seconds": self._metric_val("system.uptime_seconds"),
        }

    def list_collector_health(self) -> List[CollectorHealthStatus]:
        return [c.health for c in self.collectors.values()]

    def update_collector_config(
        self, collector_name: str, poll_interval_ms: Optional[int] = None, enabled: Optional[bool] = None
    ) -> Optional[CollectorHealthStatus]:
        col = self.collectors.get(collector_name)
        if col is None:
            return None
        if poll_interval_ms is not None:
            col.set_poll_interval_ms(poll_interval_ms)
        if enabled is not None:
            col.enabled = enabled
        return col.health

    def build_live_frame(self) -> Dict[str, Any]:
        """Real-time WebSocket push frame containing overview, subsystem live views, alerts & health."""
        return {
            "type": "telemetry_frame",
            "timestamp_utc": utc_now_iso(),
            "epoch_ms": round(time.time() * 1000),
            "overview": self.build_overview_summary(),
            "subsystems": self.registry.get_all_subsystem_payloads(),
            "coverage": self.registry.coverage_summary(),
            "active_alerts": [a.model_dump() for a in self.alerts.list_alerts(active_only=True)],
            "collectors": [c.model_dump() for c in self.list_collector_health()],
        }
