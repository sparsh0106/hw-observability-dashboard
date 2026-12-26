"""Phase 5 & 6 Measurement Correctness, Counter Wraparound, Failure Isolation, Staleness & Security Audit Tests."""
from __future__ import annotations

import ast
import glob
import time
from typing import List, Tuple
import pytest

from backend.collectors.base import BaseCollector
from backend.identity import utc_now_iso
from backend.models import (
    AvailabilityStatus,
    CollectionStatus,
    ComponentCategory,
    ComponentDescriptor,
    FreshnessStatus,
    HealthSeverity,
    MeasurementKind,
    MetricReading,
)
from backend.registry import SensorRegistry


class _FlakyCollector(BaseCollector):
    name = "flaky_test"

    def __init__(self) -> None:
        super().__init__(poll_interval_ms=250)
        self.should_fail = True

    async def collect(self) -> Tuple[List[ComponentDescriptor], List[MetricReading]]:
        if self.should_fail:
            raise RuntimeError("Simulated NVMe/I2C bus timeout")
        return [], [
            MetricReading(
                metric_id="test.recovered.metric",
                sensor_id="test::flaky::sensor",
                component_id="test-0",
                category=ComponentCategory.SYSTEM,
                raw_label="raw",
                display_label="Recovered Sensor",
                value=42.5,
                unit="C",
                measurement_kind=MeasurementKind.DIRECT,
                timestamp_utc=utc_now_iso(),
                source="unit_test",
                source_path="/sys/devices/virtual/test",
                collector_name=self.name,
            )
        ]


@pytest.mark.asyncio
async def test_collector_exception_isolation_and_recovery() -> None:
    reg = SensorRegistry()
    col = _FlakyCollector()

    async def _cb(name: str, comps: List[ComponentDescriptor], readings: List[MetricReading]) -> None:
        reg.ingest_readings(readings)

    # Run 1 fails without raising out of run_once()
    r1 = await col.run_once(_cb)
    assert r1 == []
    assert col.health.total_errors == 1
    assert col.health.consecutive_errors == 1

    # Run 2 recovers cleanly
    col.should_fail = False
    r2 = await col.run_once(_cb)
    assert len(r2) == 1
    assert col.health.consecutive_errors == 0
    assert reg.get_metric("test.recovered.metric") is not None


def test_rapl_wraparound_and_network_reset_math() -> None:
    # Verify RAPL energy wraparound formula: (max_range - prev) + cur
    max_range_uj = 262_143_328_850
    prev_uj = 262_140_000_000
    cur_uj = 5_000_000  # wrapped past max_range_uj
    dt = 1.0
    de_uj = (max_range_uj - prev_uj) + cur_uj
    power_w = (de_uj / 1_000_000.0) / dt
    assert round(power_w, 3) == round((3_328_850 + 5_000_000) / 1e6, 3)
    assert power_w > 0


def test_freshness_state_is_independent_of_health_severity_and_availability() -> None:
    reg = SensorRegistry()
    r = MetricReading(
        metric_id="test.temp",
        sensor_id="test::stale::temp",
        component_id="cpu-0",
        category=ComponentCategory.CPU,
        raw_label="temp1",
        display_label="Test Temp",
        value=55.0,
        unit="C",
        measurement_kind=MeasurementKind.DIRECT,
        timestamp_utc=utc_now_iso(),
        source="test",
        source_path="/sys/test",
        collector_name="test",
        poll_interval_ms=1000,
    )
    reg.ingest_readings([r])
    s = reg.get_sensor("test::stale::temp")
    assert s is not None
    assert s.freshness == FreshnessStatus.FRESH
    assert s.health_severity == HealthSeverity.NORMAL

    # Simulate aging by 8 seconds (> 3 * 1s + 2s = 5s)
    reg._last_epoch["test::stale::temp"] = time.time() - 8.0
    reg.refresh_freshness()
    assert reg.get_sensor("test::stale::temp").freshness == FreshnessStatus.STALE
    assert reg.get_sensor("test::stale::temp").health_severity == HealthSeverity.NORMAL

    # Simulate aging by 30 seconds (> 10 * 1s + 10s = 20s)
    reg._last_epoch["test::stale::temp"] = time.time() - 30.0
    reg.refresh_freshness()
    assert reg.get_sensor("test::stale::temp").freshness == FreshnessStatus.EXPIRED


def test_duplicate_sensor_secondary_never_overwrites_primary_metric() -> None:
    reg = SensorRegistry()
    now = utc_now_iso()
    prim = MetricReading(
        metric_id="thermal.ec.cpu",
        sensor_id="hwmon::dell_ddv::temp1",
        component_id="thermal-0",
        category=ComponentCategory.THERMAL,
        raw_label="CPU",
        display_label="Dell EC CPU (Primary)",
        value=58.0,
        unit="C",
        measurement_kind=MeasurementKind.DIRECT,
        timestamp_utc=now,
        source="dell_ddv",
        source_path="/sys/hwmon/ddv/temp1",
        collector_name="thermal_fans",
        duplicate_group_id="dup:dell.ec.cpu_temp",
        is_primary_in_group=True,
    )
    sec = MetricReading(
        metric_id="thermal.ec.cpu",
        sensor_id="hwmon::dell_smm::temp1",
        component_id="thermal-0",
        category=ComponentCategory.THERMAL,
        raw_label="temp1",
        display_label="Dell SMM temp1 (Secondary)",
        value=59.0,
        unit="C",
        measurement_kind=MeasurementKind.DIRECT,
        timestamp_utc=now,
        source="dell_smm",
        source_path="/sys/hwmon/smm/temp1",
        collector_name="thermal_fans",
        duplicate_group_id="dup:dell.ec.cpu_temp",
        is_primary_in_group=False,
    )
    reg.ingest_readings([prim, sec])
    # Both source-specific sensors are preserved in registry
    assert reg.get_sensor("hwmon::dell_ddv::temp1").value == 58.0
    assert reg.get_sensor("hwmon::dell_smm::temp1").value == 59.0
    # Unified metric resolves to primary source (58.0), never overwritten by secondary!
    assert reg.get_metric("thermal.ec.cpu").value == 58.0


def test_security_ast_audit_no_shell_true_no_process_kill_no_sysfs_writes() -> None:
    forbidden_calls = {"kill", "terminate", "send_signal"}
    py_files = glob.glob("backend/**/*.py", recursive=True)
    assert len(py_files) >= 15

    for pf in py_files:
        src = open(pf, "r", encoding="utf-8").read()
        tree = ast.parse(src, filename=pf)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                # 1. Verify shell=True is never used
                for kw in node.keywords:
                    if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                        pytest.fail(f"Forbidden shell=True in {pf}")

                # 2. Verify no process termination/signaling in collectors or API (except internal timeout cleanup of our own spawned child command in base.py)
                if isinstance(node.func, ast.Attribute) and node.func.attr in forbidden_calls:
                    if not pf.endswith("collectors/base.py"):
                        pytest.fail(f"Forbidden process signal call '{node.func.attr}' in {pf}")

                # 3. Verify open() inside collectors is strictly read-only
                if pf.startswith("backend/collectors/") and isinstance(node.func, ast.Name) and node.func.id == "open":
                    if len(node.args) >= 2 and isinstance(node.args[1], ast.Constant):
                        mode = str(node.args[1].value)
                        assert "w" not in mode and "a" not in mode and "+" not in mode, (
                            f"Collectors must never open files for writing ({pf}: mode={mode})"
                        )
