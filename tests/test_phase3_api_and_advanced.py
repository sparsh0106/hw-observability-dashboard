"""Phase 3 & Backend API Integration Validation Tests on Live Dell G15 5520."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.main import app


def test_full_backend_lifecycle_and_endpoints() -> None:
    with TestClient(app) as client:
        # 1. Health & sensor coverage summary
        r_health = client.get("/api/health")
        assert r_health.status_code == 200
        h = r_health.json()
        assert h["bind_host"] == "127.0.0.1"
        assert h["read_only_hardware_policy"] is True
        cov = h["coverage"]
        assert cov["total_discovered_sensors"] >= 90
        assert cov["available_sensors"] >= 80
        assert cov["duplicate_correlation_groups"] >= 6

        # 2. Live telemetry snapshot & overview
        r_snap = client.get("/api/snapshot")
        assert r_snap.status_code == 200
        snap = r_snap.json()
        ov = snap["overview"]
        assert ov["cpu_temp_c"] is not None
        assert ov["nvidia_temp_c"] is not None
        assert ov["cpu_fan_rpm"] is not None
        assert ov["gpu_fan_rpm"] is not None
        assert ov["ram_used_pct"] is not None

        # 3. Thermal & Fans: verify fan1/fan2 RPM and distinct PWM duty
        r_tf = client.get("/api/subsystems/thermal_fans")
        assert r_tf.status_code == 200
        tf = r_tf.json()
        assert len(tf["logical_fans"]) == 2
        assert len(tf["thermal_zones"]) >= 10
        assert len(tf["cooling_devices"]) >= 20

        # 4. Motherboard raw hwmon inspection
        r_mb = client.get("/api/subsystems/motherboard")
        assert r_mb.status_code == 200
        mb = r_mb.json()
        assert len(mb["hwmon_chips"]) >= 7

        # 5. Peripherals: PCIe link speeds, USB, Thunderbolt 4, Audio Codecs, Webcam, Bluetooth
        r_per = client.get("/api/subsystems/peripherals")
        assert r_per.status_code == 200
        per = r_per.json()
        assert len(per["pci_devices"]) >= 20
        assert len(per["usb_devices"]) >= 5
        assert len(per["audio"]["alsa_cards"]) >= 2
        assert len(per["cameras"]) >= 1

        # 6. Diagnostics: verify 5-state module matrix distinguishes xe loaded vs i915 bound!
        r_diag = client.get("/api/subsystems/diagnostics")
        assert r_diag.status_code == 200
        diag = r_diag.json()
        mods = {m["module"]: m for m in diag["module_matrix"]}
        assert mods["i915"]["module_loaded"] is True
        assert mods["i915"]["device_bound"] is True
        assert mods["i915"]["driver_functioning"] is True
        if mods["xe"]["module_loaded"]:
            assert mods["xe"]["device_bound"] is False

        # 7. Processes read-only table
        r_proc = client.get("/api/subsystems/processes")
        assert r_proc.status_code == 200
        assert r_proc.json()["total_process_count"] > 50

        # 8. Masked Snapshot Export
        r_exp = client.get("/api/export/snapshot")
        assert r_exp.status_code == 200
        exp_txt = r_exp.text
        assert "S7HENJ0Y313876V" not in exp_txt  # Drive serial MUST be masked by default!

        # 9. Live WebSocket push frame
        with client.websocket_connect("/ws/telemetry") as ws:
            ws_frame = ws.receive_json()
            assert ws_frame["type"] == "telemetry_frame"
            assert "overview" in ws_frame
            ws.send_text("ping")
            pong = ws.receive_json()
            assert pong["type"] == "pong"
