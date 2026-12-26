"""Asynchronous SQLite WAL historical telemetry storage engine (Section 21)."""
from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import aiosqlite

from .config import StorageConfig
from .models import (
    AlertEvent,
    AlertRule,
    AvailabilityStatus,
    CollectionStatus,
    ComponentDescriptor,
    MeasurementKind,
    MetricReading,
)

logger = logging.getLogger("hwobs.storage")


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA synchronous=NORMAL;
PRAGMA foreign_keys=ON;
PRAGMA temp_store=MEMORY;

CREATE TABLE IF NOT EXISTS components (
    component_id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    name TEXT NOT NULL,
    vendor TEXT,
    model TEXT,
    driver TEXT,
    bus_address TEXT,
    device_path TEXT,
    present INTEGER NOT NULL DEFAULT 1,
    discovered_at_utc TEXT NOT NULL,
    updated_at_utc TEXT NOT NULL,
    metadata_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sensors (
    sensor_id TEXT PRIMARY KEY,
    metric_id TEXT NOT NULL,
    component_id TEXT NOT NULL,
    category TEXT NOT NULL,
    raw_label TEXT NOT NULL,
    display_label TEXT NOT NULL,
    chip_name TEXT,
    resolved_path TEXT NOT NULL,
    unit TEXT NOT NULL,
    measurement_kind TEXT NOT NULL,
    source TEXT NOT NULL,
    driver TEXT,
    collector_name TEXT NOT NULL,
    poll_interval_ms INTEGER NOT NULL,
    warning_threshold REAL,
    critical_threshold REAL,
    threshold_source TEXT,
    duplicate_group_id TEXT,
    is_primary_in_group INTEGER NOT NULL DEFAULT 1,
    availability_status TEXT NOT NULL,
    collection_status TEXT NOT NULL,
    last_success_utc TEXT,
    error_detail TEXT
);

CREATE TABLE IF NOT EXISTS telemetry_raw (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_epoch REAL NOT NULL,
    sensor_id TEXT NOT NULL,
    metric_id TEXT NOT NULL,
    value_num REAL,
    value_text TEXT,
    quality TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_raw_metric_ts ON telemetry_raw(metric_id, ts_epoch);
CREATE INDEX IF NOT EXISTS idx_raw_sensor_ts ON telemetry_raw(sensor_id, ts_epoch);
CREATE INDEX IF NOT EXISTS idx_raw_ts ON telemetry_raw(ts_epoch);

CREATE TABLE IF NOT EXISTS telemetry_agg_10s (
    bucket_epoch INTEGER NOT NULL,
    sensor_id TEXT NOT NULL,
    metric_id TEXT NOT NULL,
    min_val REAL NOT NULL,
    max_val REAL NOT NULL,
    avg_val REAL NOT NULL,
    sample_count INTEGER NOT NULL,
    PRIMARY KEY (bucket_epoch, sensor_id)
);

CREATE INDEX IF NOT EXISTS idx_agg10s_metric_ts ON telemetry_agg_10s(metric_id, bucket_epoch);

CREATE TABLE IF NOT EXISTS telemetry_agg_1m (
    bucket_epoch INTEGER NOT NULL,
    sensor_id TEXT NOT NULL,
    metric_id TEXT NOT NULL,
    min_val REAL NOT NULL,
    max_val REAL NOT NULL,
    avg_val REAL NOT NULL,
    sample_count INTEGER NOT NULL,
    PRIMARY KEY (bucket_epoch, sensor_id)
);

CREATE INDEX IF NOT EXISTS idx_agg1m_metric_ts ON telemetry_agg_1m(metric_id, bucket_epoch);

CREATE TABLE IF NOT EXISTS smart_counter_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_epoch REAL NOT NULL,
    device_id TEXT NOT NULL,
    source TEXT NOT NULL,
    counters_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_smart_dev_ts ON smart_counter_history(device_id, ts_epoch);

CREATE TABLE IF NOT EXISTS alert_events (
    alert_id TEXT PRIMARY KEY,
    rule_id TEXT NOT NULL,
    sensor_id TEXT NOT NULL,
    metric_id TEXT NOT NULL,
    component_id TEXT NOT NULL,
    category TEXT NOT NULL,
    severity TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    trigger_value REAL,
    threshold_value REAL,
    threshold_source TEXT NOT NULL,
    unit TEXT NOT NULL,
    triggered_at_utc TEXT NOT NULL,
    updated_at_utc TEXT NOT NULL,
    resolved_at_utc TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    acknowledged INTEGER NOT NULL DEFAULT 0,
    acknowledged_at_utc TEXT
);

CREATE INDEX IF NOT EXISTS idx_alerts_active ON alert_events(active, triggered_at_utc DESC);

CREATE TABLE IF NOT EXISTS alert_rules (
    rule_id TEXT PRIMARY KEY,
    rule_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS hardware_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_epoch REAL NOT NULL,
    label TEXT NOT NULL,
    summary_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collector_errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_epoch REAL NOT NULL,
    collector_name TEXT NOT NULL,
    error_message TEXT NOT NULL
);
"""


class _BucketAcc:
    __slots__ = ("bucket_epoch", "sensor_id", "metric_id", "min_v", "max_v", "sum_v", "count")

    def __init__(self, bucket_epoch: int, sensor_id: str, metric_id: str, val: float) -> None:
        self.bucket_epoch = bucket_epoch
        self.sensor_id = sensor_id
        self.metric_id = metric_id
        self.min_v = val
        self.max_v = val
        self.sum_v = val
        self.count = 1

    def add(self, val: float) -> None:
        if val < self.min_v:
            self.min_v = val
        if val > self.max_v:
            self.max_v = val
        self.sum_v += val
        self.count += 1


class TelemetryStorage:
    """Batched async SQLite WAL writer and historical query engine."""

    def __init__(self, config: StorageConfig) -> None:
        self.config = config
        self.db_path: Path = config.resolved_db_path()
        self._db: Optional[aiosqlite.Connection] = None
        self._write_lock = asyncio.Lock()
        self._pending_components: Dict[str, ComponentDescriptor] = {}
        self._pending_sensors: Dict[str, MetricReading] = {}
        self._pending_raw: List[Tuple[float, str, str, Optional[float], Optional[str], str]] = []
        self._acc_10s: Dict[str, _BucketAcc] = {}
        self._acc_1m: Dict[str, _BucketAcc] = {}
        self._flush_task: Optional[asyncio.Task[None]] = None
        self._stop_event = asyncio.Event()
        self._last_prune_ts = 0.0
        self.total_rows_written = 0
        self.last_flush_duration_ms = 0.0

    async def initialize(self) -> None:
        self._db = await aiosqlite.connect(str(self.db_path), timeout=10.0)
        self._db.row_factory = aiosqlite.Row
        await self._db.executescript(SCHEMA_SQL)
        await self._db.commit()
        self._stop_event.clear()
        self._flush_task = asyncio.create_task(self._flush_loop(), name="sqlite-batch-flusher")

    async def shutdown(self) -> None:
        self._stop_event.set()
        if self._flush_task is not None:
            self._flush_task.cancel()
            try:
                await self._flush_task
            except asyncio.CancelledError:
                pass
            self._flush_task = None
        await self.flush(force_all_buckets=True)
        if self._db is not None:
            try:
                await self._db.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                await self._db.commit()
            except Exception:
                pass
            await self._db.close()
            self._db = None

    def enqueue_batch(
        self,
        components: List[ComponentDescriptor],
        readings: List[MetricReading],
    ) -> None:
        now_ep = time.time()
        b10 = int(now_ep // 10) * 10
        b60 = int(now_ep // 60) * 60

        for c in components:
            self._pending_components[c.component_id] = c

        for r in readings:
            self._pending_sensors[r.sensor_id] = r
            if (
                r.availability_status != AvailabilityStatus.AVAILABLE
                or r.collection_status != CollectionStatus.SUCCESS
                or r.value is None
            ):
                continue

            # Skip high-frequency storage of purely static specifications after registration
            if r.measurement_kind == MeasurementKind.STATIC:
                continue

            num_val: Optional[float] = None
            txt_val: Optional[str] = None
            if isinstance(r.value, (int, float)) and not isinstance(r.value, bool):
                fv = float(r.value)
                if math.isfinite(fv):
                    num_val = fv
            else:
                txt_val = str(r.value)

            if len(self._pending_raw) < 10_000:
                self._pending_raw.append(
                    (now_ep, r.sensor_id, r.metric_id, num_val, txt_val, r.quality.value)
                )

            if num_val is not None:
                acc10 = self._acc_10s.get(r.sensor_id)
                if acc10 is not None and acc10.bucket_epoch == b10:
                    acc10.add(num_val)
                elif acc10 is None:
                    self._acc_10s[r.sensor_id] = _BucketAcc(b10, r.sensor_id, r.metric_id, num_val)
                else:
                    # Previous bucket remains until flush; queue completed tuple via temp key
                    self._acc_10s[f"{r.sensor_id}@{acc10.bucket_epoch}"] = acc10
                    self._acc_10s[r.sensor_id] = _BucketAcc(b10, r.sensor_id, r.metric_id, num_val)

                acc60 = self._acc_1m.get(r.sensor_id)
                if acc60 is not None and acc60.bucket_epoch == b60:
                    acc60.add(num_val)
                elif acc60 is None:
                    self._acc_1m[r.sensor_id] = _BucketAcc(b60, r.sensor_id, r.metric_id, num_val)
                else:
                    self._acc_1m[f"{r.sensor_id}@{acc60.bucket_epoch}"] = acc60
                    self._acc_1m[r.sensor_id] = _BucketAcc(b60, r.sensor_id, r.metric_id, num_val)

    async def flush(self, force_all_buckets: bool = False) -> None:
        if self._db is None:
            return
        async with self._write_lock:
            t0 = time.perf_counter()
            now_ep = time.time()
            cur_b10 = int(now_ep // 10) * 10
            cur_b60 = int(now_ep // 60) * 60

            comps = list(self._pending_components.values())
            self._pending_components.clear()

            sensors = list(self._pending_sensors.values())
            self._pending_sensors.clear()

            raw_rows = list(self._pending_raw)
            self._pending_raw.clear()

            ready_10s: List[_BucketAcc] = []
            for k in list(self._acc_10s.keys()):
                acc = self._acc_10s[k]
                if force_all_buckets or acc.bucket_epoch < cur_b10:
                    ready_10s.append(acc)
                    del self._acc_10s[k]

            ready_1m: List[_BucketAcc] = []
            for k in list(self._acc_1m.keys()):
                acc = self._acc_1m[k]
                if force_all_buckets or acc.bucket_epoch < cur_b60:
                    ready_1m.append(acc)
                    del self._acc_1m[k]

            if not (comps or sensors or raw_rows or ready_10s or ready_1m):
                return

            try:
                if comps:
                    await self._db.executemany(
                        """
                        INSERT INTO components (
                            component_id, category, name, vendor, model, driver,
                            bus_address, device_path, present, discovered_at_utc,
                            updated_at_utc, metadata_json
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(component_id) DO UPDATE SET
                            name=excluded.name,
                            vendor=excluded.vendor,
                            model=excluded.model,
                            driver=excluded.driver,
                            bus_address=excluded.bus_address,
                            device_path=excluded.device_path,
                            present=excluded.present,
                            updated_at_utc=excluded.updated_at_utc,
                            metadata_json=excluded.metadata_json
                        """,
                        [
                            (
                                c.component_id,
                                c.category.value,
                                c.name,
                                c.vendor,
                                c.model,
                                c.driver,
                                c.bus_address,
                                c.device_path,
                                1 if c.present else 0,
                                c.discovered_at_utc,
                                c.updated_at_utc,
                                json.dumps(c.metadata, default=str),
                            )
                            for c in comps
                        ],
                    )

                if sensors:
                    await self._db.executemany(
                        """
                        INSERT INTO sensors (
                            sensor_id, metric_id, component_id, category, raw_label,
                            display_label, chip_name, resolved_path, unit, measurement_kind,
                            source, driver, collector_name, poll_interval_ms,
                            warning_threshold, critical_threshold, threshold_source,
                            duplicate_group_id, is_primary_in_group,
                            availability_status, collection_status, last_success_utc, error_detail
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(sensor_id) DO UPDATE SET
                            metric_id=excluded.metric_id,
                            display_label=excluded.display_label,
                            poll_interval_ms=excluded.poll_interval_ms,
                            warning_threshold=COALESCE(excluded.warning_threshold, sensors.warning_threshold),
                            critical_threshold=COALESCE(excluded.critical_threshold, sensors.critical_threshold),
                            threshold_source=COALESCE(excluded.threshold_source, sensors.threshold_source),
                            availability_status=excluded.availability_status,
                            collection_status=excluded.collection_status,
                            last_success_utc=COALESCE(excluded.last_success_utc, sensors.last_success_utc),
                            error_detail=excluded.error_detail
                        """,
                        [
                            (
                                s.sensor_id,
                                s.metric_id,
                                s.component_id,
                                s.category.value,
                                s.raw_label,
                                s.display_label,
                                s.chip_name,
                                s.source_path,
                                s.unit,
                                s.measurement_kind.value,
                                s.source,
                                s.driver,
                                s.collector_name,
                                s.poll_interval_ms,
                                s.warning_threshold,
                                s.critical_threshold,
                                s.threshold_source.value if s.threshold_source else None,
                                s.duplicate_group_id,
                                1 if s.is_primary_in_group else 0,
                                s.availability_status.value,
                                s.collection_status.value,
                                (
                                    s.timestamp_utc
                                    if s.collection_status == CollectionStatus.SUCCESS
                                    else None
                                ),
                                s.error_detail,
                            )
                            for s in sensors
                        ],
                    )

                if raw_rows:
                    await self._db.executemany(
                        """
                        INSERT INTO telemetry_raw (ts_epoch, sensor_id, metric_id, value_num, value_text, quality)
                        VALUES (?, ?, ?, ?, ?, ?)
                        """,
                        raw_rows,
                    )
                    self.total_rows_written += len(raw_rows)

                if ready_10s:
                    await self._db.executemany(
                        """
                        INSERT INTO telemetry_agg_10s (
                            bucket_epoch, sensor_id, metric_id, min_val, max_val, avg_val, sample_count
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(bucket_epoch, sensor_id) DO UPDATE SET
                            min_val=MIN(telemetry_agg_10s.min_val, excluded.min_val),
                            max_val=MAX(telemetry_agg_10s.max_val, excluded.max_val),
                            avg_val=(telemetry_agg_10s.avg_val * telemetry_agg_10s.sample_count + excluded.avg_val * excluded.sample_count)
                                    / (telemetry_agg_10s.sample_count + excluded.sample_count),
                            sample_count=telemetry_agg_10s.sample_count + excluded.sample_count
                        """,
                        [
                            (
                                a.bucket_epoch,
                                a.sensor_id,
                                a.metric_id,
                                a.min_v,
                                a.max_v,
                                a.sum_v / max(1, a.count),
                                a.count,
                            )
                            for a in ready_10s
                        ],
                    )

                if ready_1m:
                    await self._db.executemany(
                        """
                        INSERT INTO telemetry_agg_1m (
                            bucket_epoch, sensor_id, metric_id, min_val, max_val, avg_val, sample_count
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(bucket_epoch, sensor_id) DO UPDATE SET
                            min_val=MIN(telemetry_agg_1m.min_val, excluded.min_val),
                            max_val=MAX(telemetry_agg_1m.max_val, excluded.max_val),
                            avg_val=(telemetry_agg_1m.avg_val * telemetry_agg_1m.sample_count + excluded.avg_val * excluded.sample_count)
                                    / (telemetry_agg_1m.sample_count + excluded.sample_count),
                            sample_count=telemetry_agg_1m.sample_count + excluded.sample_count
                        """,
                        [
                            (
                                a.bucket_epoch,
                                a.sensor_id,
                                a.metric_id,
                                a.min_v,
                                a.max_v,
                                a.sum_v / max(1, a.count),
                                a.count,
                            )
                            for a in ready_1m
                        ],
                    )

                await self._db.commit()
                self.last_flush_duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            except Exception as exc:
                logger.error("SQLite batch flush error: %s", exc)

            if now_ep - self._last_prune_ts >= 60.0:
                self._last_prune_ts = now_ep
                await self._prune_unlocked(now_ep)

    async def _prune_unlocked(self, now_ep: float) -> None:
        if self._db is None:
            return
        try:
            ret = self.config.retention
            raw_cut = now_ep - ret.raw_hours * 3600.0
            agg10_cut = int(now_ep - ret.agg_10s_hours * 3600.0)
            agg1m_cut = int(now_ep - ret.agg_1m_days * 86400.0)

            await self._db.execute("DELETE FROM telemetry_raw WHERE ts_epoch < ?", (raw_cut,))
            await self._db.execute(
                "DELETE FROM telemetry_agg_10s WHERE bucket_epoch < ?", (agg10_cut,)
            )
            await self._db.execute(
                "DELETE FROM telemetry_agg_1m WHERE bucket_epoch < ?", (agg1m_cut,)
            )
            await self._db.commit()

            # Enforce max_db_size_mb
            size_bytes = self.get_db_size_bytes()
            max_bytes = self.config.max_db_size_mb * 1024 * 1024
            if size_bytes > max_bytes:
                # Trim oldest 25% of raw samples and checkpoint WAL
                await self._db.execute(
                    """
                    DELETE FROM telemetry_raw WHERE id IN (
                        SELECT id FROM telemetry_raw ORDER BY ts_epoch ASC LIMIT 25000
                    )
                    """
                )
                await self._db.commit()
                await self._db.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        except Exception as exc:
            logger.warning("SQLite retention prune error: %s", exc)

    async def _flush_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(
                    self._stop_event.wait(), timeout=self.config.batch_flush_interval_sec
                )
            except asyncio.TimeoutError:
                await self.flush()

    def get_db_size_bytes(self) -> int:
        total = 0
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(self.db_path) + suffix)
            if p.exists():
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
        return total

    async def record_smart_snapshot(
        self, device_id: str, source: str, counters: Dict[str, Any]
    ) -> None:
        if self._db is None:
            return
        async with self._write_lock:
            await self._db.execute(
                """
                INSERT INTO smart_counter_history (ts_epoch, device_id, source, counters_json)
                VALUES (?, ?, ?, ?)
                """,
                (time.time(), device_id, source, json.dumps(counters, default=str)),
            )
            await self._db.commit()

    async def get_smart_history(
        self, device_id: str, limit: int = 50
    ) -> List[Dict[str, Any]]:
        if self._db is None:
            return []
        cursor = await self._db.execute(
            """
            SELECT ts_epoch, device_id, source, counters_json
            FROM smart_counter_history
            WHERE device_id = ?
            ORDER BY ts_epoch DESC
            LIMIT ?
            """,
            (device_id, limit),
        )
        rows = await cursor.fetchall()
        return [
            {
                "ts_epoch": r["ts_epoch"],
                "device_id": r["device_id"],
                "source": r["source"],
                "counters": json.loads(r["counters_json"]),
            }
            for r in rows
        ]

    async def save_alert_event(self, ev: AlertEvent) -> None:
        if self._db is None:
            return
        async with self._write_lock:
            await self._db.execute(
                """
                INSERT INTO alert_events (
                    alert_id, rule_id, sensor_id, metric_id, component_id, category,
                    severity, title, message, trigger_value, threshold_value,
                    threshold_source, unit, triggered_at_utc, updated_at_utc,
                    resolved_at_utc, active, acknowledged, acknowledged_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(alert_id) DO UPDATE SET
                    severity=excluded.severity,
                    message=excluded.message,
                    trigger_value=excluded.trigger_value,
                    updated_at_utc=excluded.updated_at_utc,
                    resolved_at_utc=excluded.resolved_at_utc,
                    active=excluded.active,
                    acknowledged=excluded.acknowledged,
                    acknowledged_at_utc=excluded.acknowledged_at_utc
                """,
                (
                    ev.alert_id,
                    ev.rule_id,
                    ev.sensor_id,
                    ev.metric_id,
                    ev.component_id,
                    ev.category.value,
                    ev.severity.value,
                    ev.title,
                    ev.message,
                    ev.trigger_value,
                    ev.threshold_value,
                    ev.threshold_source.value,
                    ev.unit,
                    ev.triggered_at_utc,
                    ev.updated_at_utc,
                    ev.resolved_at_utc,
                    1 if ev.active else 0,
                    1 if ev.acknowledged else 0,
                    ev.acknowledged_at_utc,
                ),
            )
            await self._db.commit()

    async def load_recent_alerts(self, limit: int = 200) -> List[Dict[str, Any]]:
        if self._db is None:
            return []
        cursor = await self._db.execute(
            """
            SELECT * FROM alert_events
            ORDER BY active DESC, triggered_at_utc DESC
            LIMIT ?
            """,
            (limit,),
        )
        rows = await cursor.fetchall()
        return [dict(r) for r in rows]

    async def save_alert_rule(self, rule: AlertRule) -> None:
        if self._db is None:
            return
        async with self._write_lock:
            await self._db.execute(
                """
                INSERT INTO alert_rules (rule_id, rule_json) VALUES (?, ?)
                ON CONFLICT(rule_id) DO UPDATE SET rule_json=excluded.rule_json
                """,
                (rule.rule_id, rule.model_dump_json()),
            )
            await self._db.commit()

    async def delete_alert_rule(self, rule_id: str) -> None:
        if self._db is None:
            return
        async with self._write_lock:
            await self._db.execute("DELETE FROM alert_rules WHERE rule_id = ?", (rule_id,))
            await self._db.commit()

    async def load_saved_alert_rules(self) -> List[AlertRule]:
        if self._db is None:
            return []
        cursor = await self._db.execute("SELECT rule_json FROM alert_rules")
        rows = await cursor.fetchall()
        out: List[AlertRule] = []
        for r in rows:
            try:
                out.append(AlertRule.model_validate_json(r["rule_json"]))
            except Exception:
                continue
        return out

    async def query_timeseries(
        self,
        identifiers: List[str],
        start_epoch: float,
        end_epoch: float,
        max_points: int = 1200,
    ) -> Dict[str, Any]:
        """
        Query multi-series historical telemetry automatically selecting optimal resolution tier
        (raw high-res <= 2h, 10s aggregates <= 24h, 1m aggregates > 24h).
        Identifiers may be metric_id or sensor_id.
        """
        if self._db is None or not identifiers:
            return {"resolution": "none", "series": {}}

        span = max(1.0, end_epoch - start_epoch)
        placeholders = ",".join("?" for _ in identifiers)
        series_out: Dict[str, List[Dict[str, Any]]] = {ident: [] for ident in identifiers}

        if span <= 3600.0 * 2.0:
            tier = "raw"
            sql = f"""
                SELECT ts_epoch, sensor_id, metric_id, value_num
                FROM telemetry_raw
                WHERE ts_epoch >= ? AND ts_epoch <= ?
                  AND value_num IS NOT NULL
                  AND (metric_id IN ({placeholders}) OR sensor_id IN ({placeholders}))
                ORDER BY ts_epoch ASC
            """
            params = [start_epoch, end_epoch, *identifiers, *identifiers]
            cursor = await self._db.execute(sql, params)
            rows = await cursor.fetchall()
            for r in rows:
                pt = {
                    "ts": round(r["ts_epoch"] * 1000),
                    "val": r["value_num"],
                    "min": r["value_num"],
                    "max": r["value_num"],
                }
                if r["metric_id"] in series_out:
                    series_out[r["metric_id"]].append(pt)
                if r["sensor_id"] in series_out and r["sensor_id"] != r["metric_id"]:
                    series_out[r["sensor_id"]].append(pt)
        elif span <= 3600.0 * 24.0:
            tier = "agg_10s"
            sql = f"""
                SELECT bucket_epoch, sensor_id, metric_id, min_val, max_val, avg_val, sample_count
                FROM telemetry_agg_10s
                WHERE bucket_epoch >= ? AND bucket_epoch <= ?
                  AND (metric_id IN ({placeholders}) OR sensor_id IN ({placeholders}))
                ORDER BY bucket_epoch ASC
            """
            params = [int(start_epoch), int(end_epoch), *identifiers, *identifiers]
            cursor = await self._db.execute(sql, params)
            rows = await cursor.fetchall()
            for r in rows:
                pt = {
                    "ts": r["bucket_epoch"] * 1000,
                    "val": round(r["avg_val"], 3),
                    "min": round(r["min_val"], 3),
                    "max": round(r["max_val"], 3),
                    "n": r["sample_count"],
                }
                if r["metric_id"] in series_out:
                    series_out[r["metric_id"]].append(pt)
                if r["sensor_id"] in series_out and r["sensor_id"] != r["metric_id"]:
                    series_out[r["sensor_id"]].append(pt)
        else:
            tier = "agg_1m"
            sql = f"""
                SELECT bucket_epoch, sensor_id, metric_id, min_val, max_val, avg_val, sample_count
                FROM telemetry_agg_1m
                WHERE bucket_epoch >= ? AND bucket_epoch <= ?
                  AND (metric_id IN ({placeholders}) OR sensor_id IN ({placeholders}))
                ORDER BY bucket_epoch ASC
            """
            params = [int(start_epoch), int(end_epoch), *identifiers, *identifiers]
            cursor = await self._db.execute(sql, params)
            rows = await cursor.fetchall()
            for r in rows:
                pt = {
                    "ts": r["bucket_epoch"] * 1000,
                    "val": round(r["avg_val"], 3),
                    "min": round(r["min_val"], 3),
                    "max": round(r["max_val"], 3),
                    "n": r["sample_count"],
                }
                if r["metric_id"] in series_out:
                    series_out[r["metric_id"]].append(pt)
                if r["sensor_id"] in series_out and r["sensor_id"] != r["metric_id"]:
                    series_out[r["sensor_id"]].append(pt)

        # Downsample gracefully if points exceed max_points
        for k, pts in series_out.items():
            if len(pts) > max_points and max_points > 10:
                stride = max(1, len(pts) // max_points)
                series_out[k] = pts[::stride]

        return {"resolution": tier, "series": series_out}

    async def get_storage_diagnostics(self) -> Dict[str, Any]:
        if self._db is None:
            return {"initialized": False}
        counts: Dict[str, int] = {}
        for tbl in ("telemetry_raw", "telemetry_agg_10s", "telemetry_agg_1m", "sensors", "components", "alert_events", "smart_counter_history"):
            cur = await self._db.execute(f"SELECT COUNT(*) AS c FROM {tbl}")
            row = await cur.fetchone()
            counts[tbl] = int(row["c"]) if row else 0

        earliest: Optional[float] = None
        latest: Optional[float] = None
        for tbl, col in (("telemetry_agg_1m", "bucket_epoch"), ("telemetry_agg_10s", "bucket_epoch"), ("telemetry_raw", "ts_epoch")):
            cur = await self._db.execute(f"SELECT MIN({col}) AS mn, MAX({col}) AS mx FROM {tbl}")
            row = await cur.fetchone()
            if row and row["mn"] is not None:
                earliest = min(earliest, float(row["mn"])) if earliest is not None else float(row["mn"])
                latest = max(latest, float(row["mx"])) if latest is not None else float(row["mx"])

        now_ep = time.time()
        avail_span_sec = (now_ep - earliest) if earliest is not None else 0.0

        return {
            "initialized": True,
            "db_path": str(self.db_path),
            "db_size_bytes": self.get_db_size_bytes(),
            "max_db_size_bytes": self.config.max_db_size_mb * 1024 * 1024,
            "retention": self.config.retention.model_dump(),
            "row_counts": counts,
            "earliest_ts_epoch": earliest,
            "latest_ts_epoch": latest,
            "stored_span_seconds": round(avail_span_sec, 1),
            "total_rows_written_session": self.total_rows_written,
            "last_flush_duration_ms": self.last_flush_duration_ms,
        }
