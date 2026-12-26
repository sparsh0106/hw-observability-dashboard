"""CSV, JSON, and Masked Hardware Snapshot Exporters (Sections 10, 23, 24)."""
from __future__ import annotations

import csv
import io
import json
from typing import Any, Dict, List

from .identity import mask_sensitive_data, utc_now_iso


def format_timeseries_csv(query_result: Dict[str, Any]) -> str:
    """Export historical timeseries dictionary {series: {metric_id: [{ts, val, min, max}]}} as CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["metric_or_sensor_id", "timestamp_epoch_ms", "value", "min_value", "max_value", "resolution"])
    res = query_result.get("resolution", "raw")
    series = query_result.get("series") or {}
    for ident, points in series.items():
        for pt in points:
            writer.writerow([
                ident,
                pt.get("ts"),
                pt.get("val"),
                pt.get("min"),
                pt.get("max"),
                res,
            ])
    return buf.getvalue()


def build_snapshot_export(
    raw_snapshot: Dict[str, Any],
    mask_serials: bool = True,
) -> Dict[str, Any]:
    payload = {
        "exported_at_utc": utc_now_iso(),
        "privacy_serials_masked": mask_serials,
        **raw_snapshot,
    }
    return mask_sensitive_data(payload) if mask_serials else payload
