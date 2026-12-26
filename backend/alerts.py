"""Event-based Alert Engine with threshold provenance, hysteresis, and debounce (Section 22)."""
from __future__ import annotations

import math
import uuid
from typing import Dict, List, Optional, Tuple

from .identity import utc_now_iso
from .models import (
    AlertEvent,
    AlertRule,
    AvailabilityStatus,
    CollectionStatus,
    ComponentCategory,
    HealthSeverity,
    MetricReading,
    ThresholdSource,
)
from .storage import TelemetryStorage


DEFAULT_INFORMATIONAL_RULES: List[AlertRule] = [
    AlertRule(
        rule_id="default.ram.usage_pct",
        name="System RAM Usage High",
        target_metric_or_sensor="memory.used_percent",
        category=ComponentCategory.MEMORY,
        operator="gt",
        warning_threshold=85.0,
        critical_threshold=95.0,
        hysteresis=3.0,
        debounce_samples=3,
        threshold_source=ThresholdSource.INFORMATIONAL_DEFAULT,
        unit="%",
        description="Informational OS memory pressure watch threshold (customizable).",
    ),
    AlertRule(
        rule_id="default.vram.usage_pct",
        name="NVIDIA VRAM Allocation High",
        target_metric_or_sensor="nvidia.memory.used_percent",
        category=ComponentCategory.NVIDIA_GPU,
        operator="gt",
        warning_threshold=88.0,
        critical_threshold=96.0,
        hysteresis=3.0,
        debounce_samples=3,
        threshold_source=ThresholdSource.INFORMATIONAL_DEFAULT,
        unit="%",
        description="Informational dedicated GDDR6 VRAM occupancy watch threshold.",
    ),
    AlertRule(
        rule_id="default.battery.temp",
        name="Battery Pack Temperature",
        target_metric_or_sensor="battery.bat0.temperature",
        category=ComponentCategory.BATTERY_POWER,
        operator="gt",
        warning_threshold=45.0,
        critical_threshold=55.0,
        hysteresis=2.0,
        debounce_samples=2,
        threshold_source=ThresholdSource.INFORMATIONAL_DEFAULT,
        unit="C",
        description="Informational Li-poly battery thermal safety watch threshold.",
    ),
    AlertRule(
        rule_id="default.storage.root_used_pct",
        name="Root Filesystem Capacity",
        target_metric_or_sensor="storage.fs.root.used_percent",
        category=ComponentCategory.STORAGE,
        operator="gt",
        warning_threshold=85.0,
        critical_threshold=95.0,
        hysteresis=1.0,
        debounce_samples=2,
        threshold_source=ThresholdSource.INFORMATIONAL_DEFAULT,
        unit="%",
        description="Informational root partition space watch threshold.",
    ),
]


class AlertEngine:
    """
    Evaluates live MetricReadings against:
    1. Explicit user-configured or informational AlertRules.
    2. Hardware/kernel/driver-reported thresholds attached directly to sensors
       (e.g., coretemp 100°C critical, NVMe 81.85°C warning / 84.85°C critical,
        NVML 102°C slowdown / 105°C max), preserving exact ThresholdSource provenance!

    Applies consecutive-sample debounce before firing and hysteresis before resolving.
    """

    def __init__(self, storage: Optional[TelemetryStorage] = None) -> None:
        self._storage = storage
        self._rules: Dict[str, AlertRule] = {r.rule_id: r for r in DEFAULT_INFORMATIONAL_RULES}
        # key = (rule_id, sensor_id)
        self._breach_counts: Dict[Tuple[str, str], int] = {}
        self._clear_counts: Dict[Tuple[str, str], int] = {}
        self._active_alerts: Dict[Tuple[str, str], AlertEvent] = {}
        self._history: List[AlertEvent] = []

    async def initialize(self) -> None:
        if self._storage is None:
            return
        saved_rules = await self._storage.load_saved_alert_rules()
        for r in saved_rules:
            self._rules[r.rule_id] = r

        recent = await self._storage.load_recent_alerts(limit=200)
        for row in recent:
            try:
                ev = AlertEvent(
                    alert_id=row["alert_id"],
                    rule_id=row["rule_id"],
                    sensor_id=row["sensor_id"],
                    metric_id=row["metric_id"],
                    component_id=row["component_id"],
                    category=ComponentCategory(row["category"]),
                    severity=HealthSeverity(row["severity"]),
                    title=row["title"],
                    message=row["message"],
                    trigger_value=row["trigger_value"],
                    threshold_value=row["threshold_value"],
                    threshold_source=ThresholdSource(row["threshold_source"]),
                    unit=row["unit"],
                    triggered_at_utc=row["triggered_at_utc"],
                    updated_at_utc=row["updated_at_utc"],
                    resolved_at_utc=row["resolved_at_utc"],
                    active=bool(row["active"]),
                    acknowledged=bool(row["acknowledged"]),
                    acknowledged_at_utc=row["acknowledged_at_utc"],
                )
                self._history.append(ev)
                if ev.active:
                    self._active_alerts[(ev.rule_id, ev.sensor_id)] = ev
            except Exception:
                continue

    def list_rules(self) -> List[AlertRule]:
        return list(self._rules.values())

    async def upsert_rule(self, rule: AlertRule) -> AlertRule:
        self._rules[rule.rule_id] = rule
        if self._storage:
            await self._storage.save_alert_rule(rule)
        return rule

    async def remove_rule(self, rule_id: str) -> bool:
        if rule_id not in self._rules:
            return False
        del self._rules[rule_id]
        if self._storage:
            await self._storage.delete_alert_rule(rule_id)
        return True

    async def acknowledge(self, alert_id: str) -> Optional[AlertEvent]:
        now = utc_now_iso()
        for ev in self._history:
            if ev.alert_id == alert_id:
                ev.acknowledged = True
                ev.acknowledged_at_utc = now
                ev.updated_at_utc = now
                if self._storage:
                    await self._storage.save_alert_event(ev)
                return ev
        return None

    def list_alerts(
        self,
        active_only: bool = False,
        severity: Optional[str] = None,
        category: Optional[str] = None,
    ) -> List[AlertEvent]:
        items = [a for a in self._history if (not active_only or a.active)]
        if severity:
            items = [a for a in items if a.severity.value == severity]
        if category:
            items = [a for a in items if a.category.value == category]
        return sorted(items, key=lambda x: (not x.active, x.triggered_at_utc), reverse=False)

    async def evaluate_readings(self, readings: List[MetricReading]) -> List[AlertEvent]:
        """Evaluate incoming readings; returns newly triggered or resolved events."""
        transitions: List[AlertEvent] = []

        # Index active rules by target
        rules_by_target: Dict[str, List[AlertRule]] = {}
        for rule in self._rules.values():
            if rule.enabled:
                rules_by_target.setdefault(rule.target_metric_or_sensor, []).append(rule)

        for r in readings:
            if not r.is_primary_in_group:
                continue

            # 1. Sensor runtime collection error alert (excluding expected static permission/unsupported states)
            err_key = ("system.sensor_failure", r.sensor_id)
            if (
                r.availability_status == AvailabilityStatus.AVAILABLE
                and r.collection_status
                in (
                    CollectionStatus.COLLECTION_ERROR,
                    CollectionStatus.TIMEOUT,
                    CollectionStatus.PARSE_ERROR,
                )
            ):
                cnt = self._breach_counts.get(err_key, 0) + 1
                self._breach_counts[err_key] = cnt
                if cnt >= 3 and err_key not in self._active_alerts:
                    now = utc_now_iso()
                    ev = AlertEvent(
                        alert_id=str(uuid.uuid4()),
                        rule_id="system.sensor_failure",
                        sensor_id=r.sensor_id,
                        metric_id=r.metric_id,
                        component_id=r.component_id,
                        category=r.category,
                        severity=HealthSeverity.WARNING,
                        title=f"Sensor Collection Failure: {r.display_label}",
                        message=f"{r.display_label} ({r.source}) failed 3 consecutive samples: {r.error_detail or r.collection_status.value}",
                        threshold_source=ThresholdSource.DRIVER_REPORTED,
                        unit=r.unit,
                        triggered_at_utc=now,
                        updated_at_utc=now,
                    )
                    self._active_alerts[err_key] = ev
                    self._history.insert(0, ev)
                    transitions.append(ev)
                    if self._storage:
                        await self._storage.save_alert_event(ev)
                continue
            elif err_key in self._active_alerts and r.collection_status == CollectionStatus.SUCCESS:
                ev = self._active_alerts.pop(err_key)
                self._breach_counts.pop(err_key, None)
                ev.active = False
                ev.resolved_at_utc = utc_now_iso()
                ev.updated_at_utc = ev.resolved_at_utc
                transitions.append(ev)
                if self._storage:
                    await self._storage.save_alert_event(ev)

            if (
                r.availability_status != AvailabilityStatus.AVAILABLE
                or r.collection_status != CollectionStatus.SUCCESS
                or not isinstance(r.value, (int, float))
                or isinstance(r.value, bool)
            ):
                continue

            val = float(r.value)
            if not math.isfinite(val):
                continue

            # Gather applicable rules: user/default rules + sensor's own hardware/kernel/driver thresholds
            candidate_rules: List[AlertRule] = []
            candidate_rules.extend(rules_by_target.get(r.metric_id, []))
            candidate_rules.extend(rules_by_target.get(r.sensor_id, []))

            if (
                (r.warning_threshold is not None or r.critical_threshold is not None)
                and r.threshold_source is not None
            ):
                hw_hyst = 2.0 if r.unit in ("C", "%") else 0.0
                candidate_rules.append(
                    AlertRule(
                        rule_id=f"hw_thresh::{r.sensor_id}",
                        name=f"{r.display_label} ({r.threshold_source.value.replace('_', ' ')})",
                        target_metric_or_sensor=r.sensor_id,
                        category=r.category,
                        operator="gt",
                        warning_threshold=r.warning_threshold,
                        critical_threshold=r.critical_threshold,
                        hysteresis=hw_hyst,
                        debounce_samples=2,
                        threshold_source=r.threshold_source,
                        unit=r.unit,
                    )
                )

            for rule in candidate_rules:
                t = await self._eval_single(rule, r, val)
                if t is not None:
                    transitions.append(t)

        # Keep in-memory history bounded
        if len(self._history) > 500:
            self._history = [a for a in self._history if a.active] + [
                a for a in self._history if not a.active
            ][:350]
        return transitions

    async def _eval_single(
        self, rule: AlertRule, r: MetricReading, val: float
    ) -> Optional[AlertEvent]:
        key = (rule.rule_id, r.sensor_id)
        breached_sev: Optional[HealthSeverity] = None
        breached_thresh: Optional[float] = None

        if rule.operator == "gt":
            if rule.critical_threshold is not None and val >= rule.critical_threshold:
                breached_sev = HealthSeverity.CRITICAL
                breached_thresh = rule.critical_threshold
            elif rule.warning_threshold is not None and val >= rule.warning_threshold:
                breached_sev = HealthSeverity.WARNING
                breached_thresh = rule.warning_threshold
        elif rule.operator == "lt":
            if rule.critical_threshold is not None and val <= rule.critical_threshold:
                breached_sev = HealthSeverity.CRITICAL
                breached_thresh = rule.critical_threshold
            elif rule.warning_threshold is not None and val <= rule.warning_threshold:
                breached_sev = HealthSeverity.WARNING
                breached_thresh = rule.warning_threshold

        existing = self._active_alerts.get(key)

        if breached_sev is not None and breached_thresh is not None:
            self._clear_counts.pop(key, None)
            cnt = self._breach_counts.get(key, 0) + 1
            self._breach_counts[key] = cnt

            if existing is None and cnt >= max(1, rule.debounce_samples):
                now = utc_now_iso()
                ev = AlertEvent(
                    alert_id=str(uuid.uuid4()),
                    rule_id=rule.rule_id,
                    sensor_id=r.sensor_id,
                    metric_id=r.metric_id,
                    component_id=r.component_id,
                    category=r.category,
                    severity=breached_sev,
                    title=f"{rule.name} [{breached_sev.value.upper()}]",
                    message=(
                        f"{r.display_label} reached {val:.2f} {r.unit} "
                        f"(threshold: {breached_thresh:.2f} {r.unit}, source: {rule.threshold_source.value})"
                    ),
                    trigger_value=round(val, 3),
                    threshold_value=breached_thresh,
                    threshold_source=rule.threshold_source,
                    unit=r.unit,
                    triggered_at_utc=now,
                    updated_at_utc=now,
                )
                self._active_alerts[key] = ev
                self._history.insert(0, ev)
                if self._storage:
                    await self._storage.save_alert_event(ev)
                return ev
            elif existing is not None:
                # Escalate severity if needed
                if (
                    existing.severity == HealthSeverity.WARNING
                    and breached_sev == HealthSeverity.CRITICAL
                ):
                    existing.severity = HealthSeverity.CRITICAL
                    existing.threshold_value = breached_thresh
                    existing.trigger_value = round(val, 3)
                    existing.title = f"{rule.name} [CRITICAL]"
                    existing.message = (
                        f"{r.display_label} escalated to {val:.2f} {r.unit} "
                        f"(critical threshold: {breached_thresh:.2f} {r.unit}, source: {rule.threshold_source.value})"
                    )
                    existing.updated_at_utc = utc_now_iso()
                    if self._storage:
                        await self._storage.save_alert_event(existing)
                    return existing
        else:
            self._breach_counts.pop(key, None)
            if existing is not None:
                # Apply hysteresis before clearing
                lowest_thresh = (
                    rule.warning_threshold
                    if rule.warning_threshold is not None
                    else rule.critical_threshold
                )
                cleared = True
                if lowest_thresh is not None:
                    if rule.operator == "gt" and val > (lowest_thresh - rule.hysteresis):
                        cleared = False
                    elif rule.operator == "lt" and val < (lowest_thresh + rule.hysteresis):
                        cleared = False

                if cleared:
                    ccnt = self._clear_counts.get(key, 0) + 1
                    self._clear_counts[key] = ccnt
                    if ccnt >= max(1, rule.debounce_samples):
                        self._active_alerts.pop(key, None)
                        self._clear_counts.pop(key, None)
                        now = utc_now_iso()
                        existing.active = False
                        existing.resolved_at_utc = now
                        existing.updated_at_utc = now
                        existing.message += f" — Resolved at {val:.2f} {r.unit}"
                        if self._storage:
                            await self._storage.save_alert_event(existing)
                        return existing
        return None
