"""Normalized telemetry data model and state dimensions (Sections 4 & 5)."""
from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Optional, Union
from pydantic import BaseModel, Field


class AvailabilityStatus(str, Enum):
    AVAILABLE = "available"
    UNSUPPORTED = "unsupported"
    NOT_EXPOSED = "not_exposed"
    INACCESSIBLE = "inaccessible"
    NOT_PRESENT = "not_present"
    UNKNOWN = "unknown"


class CollectionStatus(str, Enum):
    SUCCESS = "success"
    PERMISSION_DENIED = "permission_denied"
    TIMEOUT = "timeout"
    UNSUPPORTED_OPERATION = "unsupported_operation"
    PARSE_ERROR = "parse_error"
    COLLECTION_ERROR = "collection_error"


class FreshnessStatus(str, Enum):
    FRESH = "fresh"
    STALE = "stale"
    EXPIRED = "expired"


class HealthSeverity(str, Enum):
    NORMAL = "normal"
    INFORMATIONAL = "informational"
    WARNING = "warning"
    CRITICAL = "critical"
    UNKNOWN = "unknown"


class QualityStatus(str, Enum):
    VALIDATED = "validated"
    UNVERIFIED = "unverified"
    ESTIMATED = "estimated"
    DERIVED = "derived"
    PROVISIONAL = "provisional"


class MeasurementKind(str, Enum):
    DIRECT = "direct"
    DERIVED = "derived"
    ESTIMATED = "estimated"
    CUMULATIVE = "cumulative"
    STATIC = "static"
    EVENT = "event"


class ThresholdSource(str, Enum):
    HARDWARE_DEFINED = "hardware_defined"
    KERNEL_REPORTED = "kernel_reported"
    DRIVER_REPORTED = "driver_reported"
    USER_DEFINED = "user_defined"
    INFORMATIONAL_DEFAULT = "informational_default"


class ComponentCategory(str, Enum):
    CPU = "cpu"
    NVIDIA_GPU = "nvidia_gpu"
    INTEL_IGPU = "intel_igpu"
    MEMORY = "memory"
    STORAGE = "storage"
    THERMAL = "thermal"
    FAN_COOLING = "fan_cooling"
    BATTERY_POWER = "battery_power"
    MOTHERBOARD = "motherboard"
    NETWORK = "network"
    PCIE_USB = "pcie_usb"
    PERIPHERAL = "peripheral"
    PROCESS = "process"
    SYSTEM = "system"
    APPLICATION = "application"


ScalarValue = Union[float, int, str, bool, None]


class ComponentDescriptor(BaseModel):
    component_id: str
    category: ComponentCategory
    name: str
    vendor: Optional[str] = None
    model: Optional[str] = None
    driver: Optional[str] = None
    bus_address: Optional[str] = None
    device_path: Optional[str] = None
    hardware_ids: Dict[str, str] = Field(default_factory=dict)
    present: bool = True
    discovered_at_utc: str
    updated_at_utc: str
    metadata: Dict[str, Any] = Field(default_factory=dict)


class SensorDescriptor(BaseModel):
    sensor_id: str
    metric_id: str
    component_id: str
    category: ComponentCategory
    raw_label: str
    display_label: str
    chip_name: Optional[str] = None
    hardware_id: Optional[str] = None
    resolved_path: str
    unit: str
    measurement_kind: MeasurementKind
    source: str
    driver: Optional[str] = None
    collector_name: str
    permission_required: Optional[str] = None
    remediation_hint: Optional[str] = None
    poll_interval_ms: int = 1000
    warning_threshold: Optional[float] = None
    critical_threshold: Optional[float] = None
    threshold_source: Optional[ThresholdSource] = None
    duplicate_group_id: Optional[str] = None
    is_primary_in_group: bool = True
    is_provisional_id: bool = False

    # 5 orthogonal state dimensions
    availability_status: AvailabilityStatus = AvailabilityStatus.AVAILABLE
    collection_status: CollectionStatus = CollectionStatus.SUCCESS
    freshness: FreshnessStatus = FreshnessStatus.FRESH
    health_severity: HealthSeverity = HealthSeverity.NORMAL
    quality: QualityStatus = QualityStatus.VALIDATED

    # Latest telemetry & session statistics
    raw_value: ScalarValue = None
    value: ScalarValue = None
    timestamp_utc: Optional[str] = None
    last_success_utc: Optional[str] = None
    error_detail: Optional[str] = None
    session_min: Optional[float] = None
    session_max: Optional[float] = None
    session_avg: Optional[float] = None
    session_samples: int = 0
    notes: Optional[str] = None


class MetricReading(BaseModel):
    metric_id: str
    sensor_id: str
    component_id: str
    category: ComponentCategory
    raw_label: str
    display_label: str
    chip_name: Optional[str] = None
    hardware_id: Optional[str] = None
    raw_value: ScalarValue = None
    value: ScalarValue = None
    unit: str
    measurement_kind: MeasurementKind
    timestamp_utc: str
    source: str
    source_path: str
    driver: Optional[str] = None
    collector_name: str
    availability_status: AvailabilityStatus = AvailabilityStatus.AVAILABLE
    collection_status: CollectionStatus = CollectionStatus.SUCCESS
    freshness: FreshnessStatus = FreshnessStatus.FRESH
    health_severity: HealthSeverity = HealthSeverity.NORMAL
    quality: QualityStatus = QualityStatus.VALIDATED
    poll_interval_ms: int = 1000
    warning_threshold: Optional[float] = None
    critical_threshold: Optional[float] = None
    threshold_source: Optional[ThresholdSource] = None
    permission_required: Optional[str] = None
    remediation_hint: Optional[str] = None
    duplicate_group_id: Optional[str] = None
    is_primary_in_group: bool = True
    is_provisional_id: bool = False
    error_detail: Optional[str] = None
    notes: Optional[str] = None


class CollectorHealthStatus(BaseModel):
    collector_name: str
    enabled: bool = True
    running: bool = False
    poll_interval_ms: int
    last_run_started_utc: Optional[str] = None
    last_success_utc: Optional[str] = None
    last_error_utc: Optional[str] = None
    last_error_message: Optional[str] = None
    last_duration_ms: float = 0.0
    avg_duration_ms: float = 0.0
    max_duration_ms: float = 0.0
    total_runs: int = 0
    total_errors: int = 0
    consecutive_errors: int = 0
    metrics_emitted: int = 0


class AlertRule(BaseModel):
    rule_id: str
    name: str
    target_metric_or_sensor: str
    category: ComponentCategory
    operator: str = "gt"  # gt, lt, eq
    warning_threshold: Optional[float] = None
    critical_threshold: Optional[float] = None
    hysteresis: float = 2.0
    debounce_samples: int = 2
    threshold_source: ThresholdSource = ThresholdSource.USER_DEFINED
    enabled: bool = True
    unit: str = ""
    description: Optional[str] = None


class AlertEvent(BaseModel):
    alert_id: str
    rule_id: str
    sensor_id: str
    metric_id: str
    component_id: str
    category: ComponentCategory
    severity: HealthSeverity
    title: str
    message: str
    trigger_value: Optional[float] = None
    threshold_value: Optional[float] = None
    threshold_source: ThresholdSource
    unit: str = ""
    triggered_at_utc: str
    updated_at_utc: str
    resolved_at_utc: Optional[str] = None
    active: bool = True
    acknowledged: bool = False
    acknowledged_at_utc: Optional[str] = None
