"""FastAPI Backend Server strictly bound to 127.0.0.1:8000 (Sections 19, 23, 28)."""
from __future__ import annotations

import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .config import PROJECT_ROOT, load_config
from .export import build_snapshot_export, format_timeseries_csv
from .manager import TelemetryManager
from .models import AlertRule

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

app_config = load_config()
manager = TelemetryManager(app_config)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await manager.start()
    try:
        yield
    finally:
        await manager.stop()


app = FastAPI(
    title="Dell G15 5520 Linux Hardware Observability Platform",
    version="1.0.0",
    description="Local, read-only, provenance-verified Linux hardware telemetry and diagnostics engine.",
    lifespan=lifespan,
)


class CollectorConfigUpdate(BaseModel):
    poll_interval_ms: Optional[int] = None
    enabled: Optional[bool] = None


@app.get("/api/health")
async def api_health() -> Dict[str, Any]:
    storage_diag = await manager.storage.get_storage_diagnostics()
    return {
        "status": "ok",
        "started_at_utc": manager.started_at_utc,
        "bind_host": app_config.server.host,
        "bind_port": app_config.server.port,
        "read_only_hardware_policy": True,
        "collectors": [c.model_dump() for c in manager.list_collector_health()],
        "storage": storage_diag,
        "coverage": manager.registry.coverage_summary(),
    }


@app.get("/api/snapshot")
async def api_snapshot() -> Dict[str, Any]:
    return manager.build_live_frame()


@app.get("/api/subsystems/{name}")
async def api_subsystem(name: str) -> Dict[str, Any]:
    payload = manager.registry.get_subsystem_payload(name)
    if not payload:
        raise HTTPException(status_code=404, detail=f"Subsystem '{name}' not found or not yet sampled.")
    return payload


@app.get("/api/sensors")
async def api_sensors(
    category: Optional[str] = None,
    availability: Optional[str] = None,
    collection_status: Optional[str] = None,
    severity: Optional[str] = None,
    component_id: Optional[str] = None,
    search: Optional[str] = None,
) -> Dict[str, Any]:
    sensors = manager.registry.list_sensors(
        category=category,
        availability=availability,
        collection_status=collection_status,
        severity=severity,
        component_id=component_id,
        search=search,
    )
    return {
        "coverage": manager.registry.coverage_summary(),
        "count": len(sensors),
        "sensors": [s.model_dump() for s in sensors],
    }


@app.get("/api/sensors/{sensor_id:path}")
async def api_sensor_detail(sensor_id: str) -> Dict[str, Any]:
    s = manager.registry.get_sensor(sensor_id)
    if s is None:
        raise HTTPException(status_code=404, detail=f"Sensor '{sensor_id}' not found.")
    return s.model_dump()


@app.get("/api/components")
async def api_components() -> Dict[str, Any]:
    comps = manager.registry.list_components()
    return {
        "count": len(comps),
        "components": [c.model_dump() for c in comps],
    }


@app.get("/api/history/timeseries")
async def api_history_timeseries(
    metrics: str = Query(..., description="Comma-separated metric_id or sensor_id list"),
    range_sec: Optional[int] = Query(300, description="Lookback seconds when start/end omitted"),
    start_epoch: Optional[float] = None,
    end_epoch: Optional[float] = None,
    max_points: int = Query(1000, ge=20, le=5000),
) -> Dict[str, Any]:
    now_ep = time.time()
    end_ep = end_epoch if end_epoch is not None else now_ep
    start_ep = start_epoch if start_epoch is not None else (end_ep - max(10, range_sec or 300))
    idents = [m.strip() for m in metrics.split(",") if m.strip()]
    result = await manager.storage.query_timeseries(
        identifiers=idents,
        start_epoch=start_ep,
        end_epoch=end_ep,
        max_points=max_points,
    )
    diag = await manager.storage.get_storage_diagnostics()
    return {
        "start_epoch": start_ep,
        "end_epoch": end_ep,
        "stored_span_seconds": diag.get("stored_span_seconds", 0),
        "earliest_ts_epoch": diag.get("earliest_ts_epoch"),
        **result,
    }


@app.get("/api/history/smart")
async def api_history_smart(device_id: str = "0000:02:00.0", limit: int = 50) -> Dict[str, Any]:
    rows = await manager.storage.get_smart_history(device_id=device_id, limit=limit)
    return {"device_id": device_id, "snapshots": rows}


@app.get("/api/alerts")
async def api_alerts(
    active_only: bool = False,
    severity: Optional[str] = None,
    category: Optional[str] = None,
) -> Dict[str, Any]:
    events = manager.alerts.list_alerts(
        active_only=active_only, severity=severity, category=category
    )
    return {
        "active_count": sum(1 for e in events if e.active),
        "total_count": len(events),
        "alerts": [e.model_dump() for e in events],
        "rules": [r.model_dump() for r in manager.alerts.list_rules()],
    }


@app.post("/api/alerts/{alert_id}/acknowledge")
async def api_ack_alert(alert_id: str) -> Dict[str, Any]:
    ev = await manager.alerts.acknowledge(alert_id)
    if ev is None:
        raise HTTPException(status_code=404, detail="Alert not found.")
    return ev.model_dump()


@app.post("/api/alerts/rules")
async def api_upsert_rule(rule: AlertRule) -> Dict[str, Any]:
    saved = await manager.alerts.upsert_rule(rule)
    return saved.model_dump()


@app.delete("/api/alerts/rules/{rule_id}")
async def api_delete_rule(rule_id: str) -> Dict[str, Any]:
    ok = await manager.alerts.remove_rule(rule_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Rule not found.")
    return {"deleted": rule_id}


@app.patch("/api/collectors/{collector_name}")
async def api_update_collector(
    collector_name: str, body: CollectorConfigUpdate
) -> Dict[str, Any]:
    updated = manager.update_collector_config(
        collector_name, poll_interval_ms=body.poll_interval_ms, enabled=body.enabled
    )
    if updated is None:
        raise HTTPException(status_code=404, detail=f"Collector '{collector_name}' not found.")
    return updated.model_dump()


@app.post("/api/collectors/{collector_name}/trigger")
async def api_trigger_collector(collector_name: str) -> Dict[str, Any]:
    col = manager.collectors.get(collector_name)
    if col is None:
        raise HTTPException(status_code=404, detail=f"Collector '{collector_name}' not found.")
    readings = await col.run_once(manager._on_collector_readings)
    return {"collector": collector_name, "emitted_count": len(readings), "health": col.health.model_dump()}


@app.get("/api/export/csv")
async def api_export_csv(
    metrics: str = Query(..., description="Comma-separated metric_id or sensor_id list"),
    range_sec: int = Query(3600, ge=10, le=86400 * 30),
) -> PlainTextResponse:
    now_ep = time.time()
    idents = [m.strip() for m in metrics.split(",") if m.strip()]
    res = await manager.storage.query_timeseries(
        identifiers=idents,
        start_epoch=now_ep - range_sec,
        end_epoch=now_ep,
        max_points=5000,
    )
    csv_txt = format_timeseries_csv(res)
    return PlainTextResponse(
        content=csv_txt,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="telemetry_export.csv"'},
    )


@app.get("/api/export/json")
async def api_export_json(
    metrics: str = Query(...),
    range_sec: int = Query(3600, ge=10, le=86400 * 30),
) -> Dict[str, Any]:
    now_ep = time.time()
    idents = [m.strip() for m in metrics.split(",") if m.strip()]
    return await manager.storage.query_timeseries(
        identifiers=idents,
        start_epoch=now_ep - range_sec,
        end_epoch=now_ep,
        max_points=5000,
    )


@app.get("/api/export/snapshot")
async def api_export_snapshot(
    mask_serials: Optional[bool] = None,
) -> Dict[str, Any]:
    should_mask = (
        app_config.privacy.mask_serials_in_exports_by_default
        if mask_serials is None
        else mask_serials
    )
    raw = {
        "frame": manager.build_live_frame(),
        "components": [c.model_dump() for c in manager.registry.list_components()],
        "sensors": [s.model_dump() for s in manager.registry.list_sensors()],
    }
    return build_snapshot_export(raw, mask_serials=should_mask)


@app.websocket("/ws/telemetry")
async def ws_telemetry_endpoint(ws: WebSocket) -> None:
    await manager.register_ws(ws)
    try:
        while True:
            # Keep connection alive and handle optional client ping messages
            msg = await ws.receive_text()
            if msg == "ping":
                await ws.send_text('{"type":"pong"}')
    except WebSocketDisconnect:
        manager.unregister_ws(ws)
    except Exception:
        manager.unregister_ws(ws)


# Static React Frontend Serving (when built in frontend/dist)
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
if (FRONTEND_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="assets")


@app.get("/{full_path:path}", include_in_schema=False)
async def serve_spa(full_path: str):
    if full_path.startswith("api/") or full_path.startswith("ws/"):
        raise HTTPException(status_code=404, detail="API endpoint not found.")
    candidate = (FRONTEND_DIST / full_path).resolve()
    if FRONTEND_DIST.exists() and str(candidate).startswith(str(FRONTEND_DIST.resolve())) and candidate.is_file():
        return FileResponse(str(candidate))
    index_html = FRONTEND_DIST / "index.html"
    if index_html.is_file():
        return FileResponse(str(index_html))
    return PlainTextResponse(
        "Dell G15 5520 Hardware Observability Backend is running on 127.0.0.1:8000. Frontend bundle not yet built.",
        status_code=200,
    )
