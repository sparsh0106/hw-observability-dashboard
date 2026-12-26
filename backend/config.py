"""Configuration loader enforcing local-only security invariants."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Dict
import yaml
from pydantic import BaseModel, Field, field_validator


PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ServerConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8000
    ws_broadcast_interval_ms: int = 1000

    @field_validator("host")
    @classmethod
    def enforce_loopback_only(cls, v: str) -> str:
        allowed = {"127.0.0.1", "localhost", "::1"}
        if v not in allowed:
            raise ValueError(
                f"Security policy violation: dashboard must bind exclusively to loopback (got {v!r})"
            )
        return "127.0.0.1" if v == "localhost" else v


class RetentionConfig(BaseModel):
    raw_hours: int = 2
    agg_10s_hours: int = 24
    agg_1m_days: int = 30
    alerts_days: int = 90


class StorageConfig(BaseModel):
    db_path: str = "data/telemetry.sqlite3"
    batch_flush_interval_sec: float = 2.0
    max_batch_size: int = 500
    max_db_size_mb: int = 512
    retention: RetentionConfig = Field(default_factory=RetentionConfig)

    def resolved_db_path(self) -> Path:
        env_override = os.environ.get("HWOBS_DB_PATH")
        raw = Path(env_override) if env_override else Path(self.db_path)
        if not raw.is_absolute():
            raw = PROJECT_ROOT / raw
        raw.parent.mkdir(parents=True, exist_ok=True)
        return raw


class PrivacyConfig(BaseModel):
    mask_serials_in_exports_by_default: bool = True


class PrivilegedHelperConfig(BaseModel):
    enabled: bool = False
    socket_path: str = "/run/hw-observability-helper.sock"


DEFAULT_POLLING_MS: Dict[str, int] = {
    "cpu": 1000,
    "nvidia_gpu": 1000,
    "intel_igpu": 1500,
    "memory": 1000,
    "thermal_fans": 1500,
    "motherboard": 2000,
    "network": 1000,
    "storage_io": 1000,
    "storage_smart": 30000,
    "storage_fs": 20000,
    "battery_power": 3000,
    "processes": 2000,
    "peripherals": 30000,
    "diagnostics": 15000,
}


class AppConfig(BaseModel):
    server: ServerConfig = Field(default_factory=ServerConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    polling_intervals_ms: Dict[str, int] = Field(default_factory=lambda: dict(DEFAULT_POLLING_MS))
    privacy: PrivacyConfig = Field(default_factory=PrivacyConfig)
    privileged_helper: PrivilegedHelperConfig = Field(default_factory=PrivilegedHelperConfig)


def load_config(config_path: Path | None = None) -> AppConfig:
    path = config_path or Path(os.environ.get("HWOBS_CONFIG", PROJECT_ROOT / "config.yaml"))
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            raw = yaml.safe_load(f) or {}
        merged_intervals = dict(DEFAULT_POLLING_MS)
        merged_intervals.update(raw.get("polling_intervals_ms") or {})
        raw["polling_intervals_ms"] = merged_intervals
        return AppConfig.model_validate(raw)
    return AppConfig()
