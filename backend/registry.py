"""In-memory live Sensor Registry and Component Inventory with staleness & coverage tracking."""
from __future__ import annotations

import math
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from .identity import utc_now_iso
from .models import (
    AvailabilityStatus,
    CollectionStatus,
    ComponentCategory,
    ComponentDescriptor,
    FreshnessStatus,
    HealthSeverity,
    MetricReading,
    SensorDescriptor,
)


def _parse_iso_epoch(ts: Optional[str]) -> Optional[float]:
    if not ts:
        return None
    try:
        if ts.endswith("Z"):
            ts = ts[:-1] + "+00:00"
        return datetime.fromisoformat(ts).timestamp()
    except ValueError:
        return None


class SensorRegistry:
    """
    Central authoritative registry for all discovered hardware components and sensors.
    Tracks session min/max/avg, computes freshness dynamically, preserves duplicate sensor
    groups without double-counting, and never substitutes 0 for unavailable metrics.
    """

    def __init__(self) -> None:
        self._components: Dict[str, ComponentDescriptor] = {}
        self._sensors: Dict[str, SensorDescriptor] = {}
        self._latest_by_metric: Dict[str, MetricReading] = {}
        self._last_epoch: Dict[str, float] = {}
        self._subsystem_Payloads: Dict[str, Dict[str, Any]] = {}

    def register_component(self, comp: ComponentDescriptor) -> None:
        existing = self._components.get(comp.component_id)
        if existing:
            comp.discovered_at_utc = existing.discovered_at_utc
        self._components[comp.component_id] = comp

    def mark_component_absent(self, component_id: str) -> None:
        comp = self._components.get(component_id)
        if comp:
            comp.present = False
            comp.updated_at_utc = utc_now_iso()

    def set_subsystem_payload(self, subsystem: str, payload: Dict[str, Any]) -> None:
        """Store rich structured subsystem view (e.g., CPU topology tree, NVMe partitions, processes)."""
        self._subsystem_Payloads[subsystem] = payload

    def get_subsystem_payload(self, subsystem: str) -> Dict[str, Any]:
        return self._subsystem_Payloads.get(subsystem, {})

    def get_all_subsystem_payloads(self) -> Dict[str, Dict[str, Any]]:
        return dict(self._subsystem_Payloads)

    def ingest_readings(self, readings: List[MetricReading]) -> List[MetricReading]:
        now_ep = time.time()
        accepted: List[MetricReading] = []

        for r in readings:
            # Evaluate automatic health severity against thresholds if numeric value is available
            severity = r.health_severity
            num_val: Optional[float] = None
            if isinstance(r.value, (int, float)) and not isinstance(r.value, bool):
                if math.isfinite(float(r.value)):
                    num_val = float(r.value)

            if num_val is not None and r.availability_status == AvailabilityStatus.AVAILABLE:
                if r.critical_threshold is not None and num_val >= r.critical_threshold:
                    severity = HealthSeverity.CRITICAL
                elif r.warning_threshold is not None and num_val >= r.warning_threshold:
                    if severity != HealthSeverity.CRITICAL:
                        severity = HealthSeverity.WARNING
            r.health_severity = severity

            desc = self._sensors.get(r.sensor_id)
            if desc is None:
                desc = SensorDescriptor(
                    sensor_id=r.sensor_id,
                    metric_id=r.metric_id,
                    component_id=r.component_id,
                    category=r.category,
                    raw_label=r.raw_label,
                    display_label=r.display_label,
                    chip_name=r.chip_name,
                    hardware_id=r.hardware_id,
                    resolved_path=r.source_path,
                    unit=r.unit,
                    measurement_kind=r.measurement_kind,
                    source=r.source,
                    driver=r.driver,
                    collector_name=r.collector_name,
                    permission_required=r.permission_required,
                    remediation_hint=r.remediation_hint,
                    poll_interval_ms=r.poll_interval_ms,
                    warning_threshold=r.warning_threshold,
                    critical_threshold=r.critical_threshold,
                    threshold_source=r.threshold_source,
                    duplicate_group_id=r.duplicate_group_id,
                    is_primary_in_group=r.is_primary_in_group,
                    is_provisional_id=r.is_provisional_id,
                    availability_status=r.availability_status,
                    collection_status=r.collection_status,
                    freshness=FreshnessStatus.FRESH,
                    health_severity=r.health_severity,
                    quality=r.quality,
                    raw_value=r.raw_value,
                    value=r.value,
                    timestamp_utc=r.timestamp_utc,
                    last_success_utc=(
                        r.timestamp_utc if r.collection_status == CollectionStatus.SUCCESS else None
                    ),
                    error_detail=r.error_detail,
                    notes=r.notes,
                )
                self._sensors[r.sensor_id] = desc
            else:
                desc.metric_id = r.metric_id
                desc.display_label = r.display_label
                desc.poll_interval_ms = r.poll_interval_ms
                desc.availability_status = r.availability_status
                desc.collection_status = r.collection_status
                desc.health_severity = r.health_severity
                desc.quality = r.quality
                desc.timestamp_utc = r.timestamp_utc
                desc.error_detail = r.error_detail
                desc.permission_required = r.permission_required
                desc.remediation_hint = r.remediation_hint
                if r.warning_threshold is not None:
                    desc.warning_threshold = r.warning_threshold
                if r.critical_threshold is not None:
                    desc.critical_threshold = r.critical_threshold
                if r.threshold_source is not None:
                    desc.threshold_source = r.threshold_source
                if r.notes is not None:
                    desc.notes = r.notes

                if r.collection_status == CollectionStatus.SUCCESS:
                    desc.raw_value = r.raw_value
                    desc.value = r.value
                    desc.last_success_utc = r.timestamp_utc
                    desc.freshness = FreshnessStatus.FRESH
                else:
                    # Do NOT overwrite last known info with 0; preserve last_success_utc & set value None if never succeeded
                    if desc.last_success_utc is None:
                        desc.value = None
                        desc.raw_value = None

            # Session statistics for valid numeric samples
            if (
                num_val is not None
                and r.collection_status == CollectionStatus.SUCCESS
                and r.availability_status == AvailabilityStatus.AVAILABLE
            ):
                if desc.session_samples == 0:
                    desc.session_min = num_val
                    desc.session_max = num_val
                    desc.session_avg = num_val
                    desc.session_samples = 1
                else:
                    n = desc.session_samples
                    desc.session_min = min(desc.session_min if desc.session_min is not None else num_val, num_val)
                    desc.session_max = max(desc.session_max if desc.session_max is not None else num_val, num_val)
                    prev_avg = desc.session_avg if desc.session_avg is not None else num_val
                    desc.session_avg = prev_avg + (num_val - prev_avg) / (n + 1)
                    desc.session_samples = n + 1

            if r.collection_status == CollectionStatus.SUCCESS:
                self._last_epoch[r.sensor_id] = now_ep

            if r.is_primary_in_group or r.metric_id not in self._latest_by_metric:
                self._latest_by_metric[r.metric_id] = r

            accepted.append(r)

        return accepted

    def refresh_freshness(self) -> None:
        now_ep = time.time()
        for sid, desc in self._sensors.items():
            if desc.availability_status in (
                AvailabilityStatus.UNSUPPORTED,
                AvailabilityStatus.NOT_EXPOSED,
                AvailabilityStatus.NOT_PRESENT,
                AvailabilityStatus.INACCESSIBLE,
            ):
                desc.freshness = FreshnessStatus.EXPIRED if desc.last_success_utc is None else desc.freshness
                continue

            last_ep = self._last_epoch.get(sid)
            if last_ep is None:
                last_ep = _parse_iso_epoch(desc.last_success_utc)
            if last_ep is None:
                desc.freshness = FreshnessStatus.EXPIRED
                continue

            age_ms = (now_ep - last_ep) * 1000.0
            interval = max(desc.poll_interval_ms, 1000)
            if age_ms <= interval * 3.0 + 2000:
                desc.freshness = FreshnessStatus.FRESH
            elif age_ms <= interval * 10.0 + 10000:
                desc.freshness = FreshnessStatus.STALE
            else:
                desc.freshness = FreshnessStatus.EXPIRED

    def list_components(self) -> List[ComponentDescriptor]:
        return list(self._components.values())

    def list_sensors(
        self,
        category: Optional[str] = None,
        availability: Optional[str] = None,
        collection_status: Optional[str] = None,
        severity: Optional[str] = None,
        component_id: Optional[str] = None,
        search: Optional[str] = None,
    ) -> List[SensorDescriptor]:
        self.refresh_freshness()
        items = list(self._sensors.values())
        if category:
            items = [s for s in items if s.category.value == category]
        if availability:
            items = [s for s in items if s.availability_status.value == availability]
        if collection_status:
            items = [s for s in items if s.collection_status.value == collection_status]
        if severity:
            items = [s for s in items if s.health_severity.value == severity]
        if component_id:
            items = [s for s in items if s.component_id == component_id]
        if search:
            q = search.lower()
            items = [
                s
                for s in items
                if q in s.display_label.lower()
                or q in s.raw_label.lower()
                or q in s.sensor_id.lower()
                or q in s.metric_id.lower()
                or q in (s.chip_name or "").lower()
                or q in s.source.lower()
                or q in s.resolved_path.lower()
            ]
        return items

    def get_sensor(self, sensor_id: str) -> Optional[SensorDescriptor]:
        self.refresh_freshness()
        return self._sensors.get(sensor_id)

    def get_metric(self, metric_id: str) -> Optional[MetricReading]:
        return self._latest_by_metric.get(metric_id)

    def coverage_summary(self) -> Dict[str, Any]:
        """Compute exact sensor coverage & diagnostic counts required by Section 25."""
        self.refresh_freshness()
        sensors = list(self._sensors.values())
        duplicate_groups = {
            s.duplicate_group_id for s in sensors if s.duplicate_group_id is not None
        }
        return {
            "total_discovered_sensors": len(sensors),
            "total_components": len(self._components),
            "available_sensors": sum(
                1 for s in sensors if s.availability_status == AvailabilityStatus.AVAILABLE
            ),
            "successfully_monitored_sensors": sum(
                1
                for s in sensors
                if s.availability_status == AvailabilityStatus.AVAILABLE
                and s.collection_status == CollectionStatus.SUCCESS
            ),
            "unsupported_sensors": sum(
                1 for s in sensors if s.availability_status == AvailabilityStatus.UNSUPPORTED
            ),
            "unexposed_sensors": sum(
                1 for s in sensors if s.availability_status == AvailabilityStatus.NOT_EXPOSED
            ),
            "permission_restricted_sensors": sum(
                1
                for s in sensors
                if s.availability_status == AvailabilityStatus.INACCESSIBLE
                or s.collection_status == CollectionStatus.PERMISSION_DENIED
            ),
            "failing_sensors": sum(
                1
                for s in sensors
                if s.collection_status
                in (
                    CollectionStatus.COLLECTION_ERROR,
                    CollectionStatus.PARSE_ERROR,
                    CollectionStatus.TIMEOUT,
                )
            ),
            "stale_sensors": sum(
                1
                for s in sensors
                if s.availability_status == AvailabilityStatus.AVAILABLE
                and s.freshness in (FreshnessStatus.STALE, FreshnessStatus.EXPIRED)
            ),
            "duplicate_correlation_groups": len(duplicate_groups),
            "duplicate_secondary_exposures": sum(
                1 for s in sensors if not s.is_primary_in_group
            ),
            "by_category": {
                cat.value: sum(1 for s in sensors if s.category == cat)
                for cat in ComponentCategory
                if any(s.category == cat for s in sensors)
            },
        }
