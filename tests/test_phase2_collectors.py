"""Phase 2 Live Hardware Collector Validation Tests on Dell G15 5520."""
from __future__ import annotations

import asyncio
import pytest

from backend.registry import SensorRegistry
from backend.collectors.cpu import CpuCollector
from backend.collectors.nvidia_gpu import NvidiaGpuCollector
from backend.collectors.intel_igpu import IntelIgpuCollector
from backend.collectors.memory import MemoryCollector
from backend.collectors.storage import StorageCollector
from backend.collectors.battery_power import BatteryPowerCollector
from backend.collectors.network import NetworkCollector


@pytest.mark.asyncio
async def test_phase2_live_collectors_produce_verified_telemetry() -> None:
    reg = SensorRegistry()

    cpu = CpuCollector(reg)
    nvidia = NvidiaGpuCollector(reg)
    igpu = IntelIgpuCollector(reg)
    mem = MemoryCollector(reg)
    storage = StorageCollector(reg)
    battery = BatteryPowerCollector(reg)
    net = NetworkCollector(reg)

    for c in (cpu, nvidia, igpu, mem, storage, battery, net):
        await c.initialize()

    # First pass (initializes counter baselines)
    for c in (cpu, nvidia, igpu, mem, storage, battery, net):
        comps, readings = await c.collect()
        for comp in comps:
            reg.register_component(comp)
        reg.ingest_readings(readings)

    await asyncio.sleep(0.25)

    # Second pass (computes counter deltas!)
    for c in (cpu, nvidia, igpu, mem, storage, battery, net):
        comps, readings = await c.collect()
        for comp in comps:
            reg.register_component(comp)
        reg.ingest_readings(readings)

    # 1. Verify CPU hybrid topology (6 P-cores + 4 E-cores = 10 physical, 16 logical)
    cpu_payload = reg.get_subsystem_payload("cpu")
    assert cpu_payload["static"]["p_cores_count"] == 6
    assert cpu_payload["static"]["e_cores_count"] == 4
    assert cpu_payload["static"]["physical_cores_count"] == 10
    assert cpu_payload["static"]["logical_cpus_count"] == 16
    assert cpu_payload["utilization"]["total"] is not None
    assert 0.0 <= cpu_payload["utilization"]["total"] <= 100.0
    assert 20.0 <= cpu_payload["package_temperature_c"] <= 105.0

    # Verify inaccessible RAPL energy_uj is None (NEVER 0!)
    rapl_m = reg.get_metric("cpu.power.package_avg_w")
    assert rapl_m is not None
    if rapl_m.availability_status.value == "inaccessible":
        assert rapl_m.value is None

    # 2. Verify NVIDIA RTX 3060 persistent NVML
    nv_payload = reg.get_subsystem_payload("nvidia_gpu")
    assert "RTX 3060" in nv_payload["static"]["name"]
    assert nv_payload["live"]["vram_total_bytes"] == 6442450944  # 6.00 GiB exact
    assert 20.0 <= nv_payload["live"]["temperature_gpu_c"] <= 105.0
    # NVML fan_speed on laptop must be None & unsupported, NEVER 0
    fan_m = reg.get_metric("nvidia.fan.speed_pct")
    assert fan_m is not None
    assert fan_m.availability_status.value == "unsupported"
    assert fan_m.value is None

    # 3. Verify Intel iGPU bound to i915 while xe is detected as loaded-unbound
    igpu_payload = reg.get_subsystem_payload("intel_igpu")
    assert igpu_payload["static"]["bound_driver"] == "i915"
    assert igpu_payload["frequencies_mhz"]["actual"] is not None

    # 4. Verify Byte-Exact Memory Reconciliation
    mem_payload = reg.get_subsystem_payload("memory")
    rec = mem_payload["reconciliation"]
    assert rec["installed_physical_modules_bytes"] == 42949672960  # 40.000 GiB
    assert rec["linux_memtotal_bytes"] > 40_000_000_000  # 40.38 GB / 37.61 GiB
    assert mem_payload["percentages"]["ram_used_pct"] is not None

    # 5. Verify Samsung 990 PRO NVMe SMART & Temperatures
    st_payload = reg.get_subsystem_payload("storage")
    assert len(st_payload["nvme_devices"]) >= 1
    nvme0 = st_payload["nvme_devices"][0]
    assert "990 PRO" in nvme0["controller"]["model"]
    assert len(nvme0["temperatures"]) >= 3  # Composite, Sensor 1, Sensor 2
    assert nvme0["smart"]["power_cycles"] >= 792
    assert nvme0["smart"]["total_read_bytes"] > 121_000_000_000_000

    # 6. Verify Battery health & cycle_count=0 unverified handling
    bat_payload = reg.get_subsystem_payload("battery_power")
    assert len(bat_payload["batteries"]) >= 1
    b0 = bat_payload["batteries"][0]
    assert 10.0 <= b0["derived_health_pct"] <= 100.0
    assert b0["cycle_count_verified"] is False

    # 7. Verify Network interfaces (Wi-Fi AX201 + Killer E2600 + virtual)
    net_payload = reg.get_subsystem_payload("network")
    ifaces = {i["interface"]: i for i in net_payload["interfaces"]}
    assert "wlp0s20f3" in ifaces
    assert "enp59s0" in ifaces

    await nvidia.shutdown()
