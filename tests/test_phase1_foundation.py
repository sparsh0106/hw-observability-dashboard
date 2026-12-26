"""Phase 1 unit & live-sysfs tests for Telemetry Foundation."""
from __future__ import annotations

import pytest
from pathlib import Path

from backend.config import ServerConfig, StorageConfig
from backend.identity import (
    build_stable_sensor_id,
    filter_valid_temp_threshold_celsius,
    mask_sensitive_data,
    utc_now_iso,
)
from backend.models import (
    AvailabilityStatus,
    CollectionStatus,
    ComponentCategory,
    ComponentDescriptor,
    MeasurementKind,
    MetricReading,
    QualityStatus,
    ThresholdSource,
)
from backend.registry import SensorRegistry
from backend.storage import TelemetryStorage
from backend.alerts import AlertEngine


def test_loopback_only_security_invariant() -> None:
    cfg = ServerConfig(host="127.0.0.1", port=8000)
    assert cfg.host == "127.0.0.1"
    with pytest.raises(ValueError):
        ServerConfig(host="0.0.0.0", port=8000)


def test_stable_sensor_identity_strips_volatile_hwmon_index() -> None:
    # Live sysfs paths on Dell G15 5520
    sid_nvme, prov1 = build_stable_sensor_id(
        "hwmon", "/sys/class/hwmon/hwmon2", "nvme", "Composite"
    )
    assert "hwmon2" not in sid_nvme
    assert "pci:" in sid_nvme
    assert not prov1

    # Simulated reboot where nvme moved to hwmon9 on same PCI BDF
    sid_nvme_reboot, _ = build_stable_sensor_id(
        "hwmon",
        "/sys/devices/pci0000:00/0000:00:06.0/0000:02:00.0/nvme/nvme0/hwmon9",
        "nvme",
        "Composite",
    )
    assert sid_nvme == sid_nvme_reboot


def test_sentinel_temperature_threshold_filtering() -> None:
    assert filter_valid_temp_threshold_celsius(-274.0) is None
    assert filter_valid_temp_threshold_celsius(-273.15) is None
    assert filter_valid_temp_threshold_celsius(65261.85) is None
    assert filter_valid_temp_threshold_celsius(0.0, min_sibling_c=0.0, max_sibling_c=0.0) is None
    assert filter_valid_temp_threshold_celsius(81.85) == 81.85
    assert filter_valid_temp_threshold_celsius(100.0) == 100.0


def test_missing_metric_never_becomes_zero_and_coverage_counts() -> None:
    reg = SensorRegistry()
    now = utc_now_iso()
    r_ok = MetricReading(
        metric_id="cpu.package.temperature",
        sensor_id="hwmon::platform:coretemp.0::coretemp::Package_id_0",
        component_id="cpu-0",
        category=ComponentCategory.CPU,
        raw_label="Package id 0",
        display_label="CPU Package Temperature",
        raw_value=58000,
        value=58.0,
        unit="C",
        measurement_kind=MeasurementKind.DIRECT,
        timestamp_utc=now,
        source="coretemp",
        source_path="/sys/class/hwmon/hwmon7/temp1_input",
        collector_name="cpu",
    )
    r_unavail = MetricReading(
        metric_id="nvidia.fan.speed",
        sensor_id="nvml::GPU-test::fan_speed",
        component_id="gpu-nvidia-0",
        category=ComponentCategory.NVIDIA_GPU,
        raw_label="nvmlDeviceGetFanSpeed",
        display_label="NVIDIA GPU On-Board Fan Speed",
        raw_value=None,
        value=None,
        unit="%",
        measurement_kind=MeasurementKind.DIRECT,
        timestamp_utc=now,
        source="pynvml",
        source_path="nvml:0:fan_speed",
        collector_name="nvidia_gpu",
        availability_status=AvailabilityStatus.UNSUPPORTED,
        collection_status=CollectionStatus.UNSUPPORTED_OPERATION,
        quality=QualityStatus.VALIDATED,
        error_detail="NVMLError_NotSupported: Laptop fan controlled by Dell EC",
    )
    reg.ingest_readings([r_ok, r_unavail])
    unavail_desc = reg.get_sensor("nvml::GPU-test::fan_speed")
    assert unavail_desc is not None
    assert unavail_desc.value is None  # NEVER 0!
    summary = reg.coverage_summary()
    assert summary["available_sensors"] == 1
    assert summary["unsupported_sensors"] == 1


def test_privacy_serial_masking() -> None:
    payload = {
        "serial": "S7HENJ0Y313876V",
        "uuid": "GPU-50bcbf39-dd9f-3a39-20d0-fcdab1c07236",
        "mac_address": "54:6c:eb:e4:e9:1d",
        "model": "Samsung SSD 990 PRO 2TB",
    }
    masked = mask_sensitive_data(payload)
    assert masked["serial"] != "S7HENJ0Y313876V"
    assert "*" in masked["serial"]
    assert "*" in masked["uuid"]
    assert "*" in masked["mac_address"]
    assert masked["model"] == "Samsung SSD 990 PRO 2TB"


@pytest.mark.asyncio
async def test_sqlite_storage_and_alert_debounce_hysteresis(tmp_path: Path) -> None:
    scfg = StorageConfig(db_path=str(tmp_path / "test.sqlite3"))
    storage = TelemetryStorage(scfg)
    await storage.initialize()
    alerts = AlertEngine(storage)
    await alerts.initialize()

    now = utc_now_iso()
    comp = ComponentDescriptor(
        component_id="cpu-0",
        category=ComponentCategory.CPU,
        name="Intel Core i7-12650H",
        discovered_at_utc=now,
        updated_at_utc=now,
    )

    def make_temp(val: float) -> MetricReading:
        return MetricReading(
            metric_id="cpu.package.temperature",
            sensor_id="hwmon::platform:coretemp.0::coretemp::Package_id_0",
            component_id="cpu-0",
            category=ComponentCategory.CPU,
            raw_label="Package id 0",
            display_label="CPU Package Temperature",
            value=val,
            unit="C",
            measurement_kind=MeasurementKind.DIRECT,
            timestamp_utc=utc_now_iso(),
            source="coretemp",
            source_path="/sys/devices/platform/coretemp.0",
            collector_name="cpu",
            warning_threshold=95.0,
            critical_threshold=100.0,
            threshold_source=ThresholdSource.HARDWARE_DEFINED,
        )

    # Sample 1 at 96C -> debounce=2 so should NOT fire yet
    ev1 = await alerts.evaluate_readings([make_temp(96.0)])
    assert len(ev1) == 0

    # Sample 2 at 97C -> fires WARNING!
    ev2 = await alerts.evaluate_readings([make_temp(97.0)])
    assert len(ev2) == 1
    assert ev2[0].active is True

    # Sample 3 at 94C -> within hysteresis (95 - 2 = 93), so remains active!
    ev3 = await alerts.evaluate_readings([make_temp(94.0)])
    assert len(ev3) == 0
    assert len(alerts.list_alerts(active_only=True)) == 1

    # Two samples at 90C (< 93C) -> resolves cleanly!
    await alerts.evaluate_readings([make_temp(90.0)])
    ev5 = await alerts.evaluate_readings([make_temp(90.0)])
    assert len(ev5) == 1
    assert ev5[0].active is False

    storage.enqueue_batch([comp], [make_temp(62.0)])
    await storage.flush(force_all_buckets=True)
    diag = await storage.get_storage_diagnostics()
    assert diag["row_counts"]["telemetry_raw"] == 1
    assert diag["row_counts"]["components"] == 1
    await storage.shutdown()
