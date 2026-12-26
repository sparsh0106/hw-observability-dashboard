"""Independent asynchronous Collector base class and safe read-only subprocess/sysfs helpers."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from abc import ABC, abstractmethod
from typing import Callable, Coroutine, List, Optional, Sequence, Tuple

from ..identity import utc_now_iso
from ..models import CollectorHealthStatus, ComponentDescriptor, MetricReading

logger = logging.getLogger("hwobs.collector")


def read_sysfs_str(path: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Safely read a sysfs/procfs text attribute.
    Returns (value_or_none, error_kind_or_none).
    Never raises.
    """
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read().strip(), None
    except PermissionError:
        return None, "permission_denied"
    except FileNotFoundError:
        return None, "not_found"
    except OSError as e:
        # e.g., ENODATA / EIO / ENODEV on dell_smm fan1_label
        return None, f"os_error:{e.errno}"


def read_sysfs_int(path: str) -> Tuple[Optional[int], Optional[str]]:
    raw, err = read_sysfs_str(path)
    if err or raw is None or raw == "":
        return None, err or "empty"
    try:
        return int(raw, 0), None
    except ValueError:
        return None, "parse_error"


def read_sysfs_float(path: str) -> Tuple[Optional[float], Optional[str]]:
    raw, err = read_sysfs_str(path)
    if err or raw is None or raw == "":
        return None, err or "empty"
    try:
        return float(raw), None
    except ValueError:
        return None, "parse_error"


async def run_readonly_command(
    argv: Sequence[str],
    timeout_sec: float = 4.0,
    max_output_bytes: int = 2 * 1024 * 1024,
) -> Tuple[int, str, str, Optional[str]]:
    """
    Execute an explicit read-only command argv list without shell=True,
    enforcing execution timeout and output size bounds.
    Returns (returncode, stdout, stderr, error_tag).
    """
    if not argv:
        return -1, "", "", "empty_argv"
    try:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env={**os.environ, "LC_ALL": "C"},
        )
        try:
            out_b, err_b = await asyncio.wait_for(proc.communicate(), timeout=timeout_sec)
        except asyncio.TimeoutError:
            try:
                proc.kill()
                await proc.wait()
            except ProcessLookupError:
                pass
            return -1, "", "", "timeout"

        out_s = out_b[:max_output_bytes].decode("utf-8", errors="replace")
        err_s = err_b[:max_output_bytes].decode("utf-8", errors="replace")
        return proc.returncode or 0, out_s, err_s, None
    except FileNotFoundError:
        return -1, "", "", "command_not_found"
    except PermissionError:
        return -1, "", "", "permission_denied"
    except Exception as e:
        return -1, "", "", f"exec_error:{e.__class__.__name__}"


OnReadingsCallback = Callable[
    [str, List[ComponentDescriptor], List[MetricReading]], Coroutine[None, None, None]
]


class BaseCollector(ABC):
    """
    Independent subsystem telemetry collector.
    Guarantees:
    - Non-overlapping execution (asyncio.Lock).
    - Bounded execution timeout.
    - Full exception isolation (failure here never disrupts other collectors).
    - Controlled exponential backoff on consecutive errors.
    - Live configurable polling interval.
    """

    name: str = "base"
    default_timeout_sec: float = 8.0

    def __init__(self, poll_interval_ms: int = 1000) -> None:
        self.poll_interval_ms = max(250, poll_interval_ms)
        self.enabled = True
        self._lock = asyncio.Lock()
        self._task: Optional[asyncio.Task[None]] = None
        self._stop_event = asyncio.Event()
        self._health = CollectorHealthStatus(
            collector_name=self.name,
            enabled=True,
            running=False,
            poll_interval_ms=self.poll_interval_ms,
        )

    @property
    def health(self) -> CollectorHealthStatus:
        self._health.poll_interval_ms = self.poll_interval_ms
        self._health.enabled = self.enabled
        return self._health

    def set_poll_interval_ms(self, interval_ms: int) -> None:
        self.poll_interval_ms = max(250, min(interval_ms, 3_600_000))
        self._health.poll_interval_ms = self.poll_interval_ms

    async def initialize(self) -> None:
        """Optional one-time initialization (e.g., persistent NVML handle, static CPU discovery)."""
        return None

    async def shutdown(self) -> None:
        """Cleanly release persistent handles."""
        return None

    @abstractmethod
    async def collect(self) -> Tuple[List[ComponentDescriptor], List[MetricReading]]:
        """Perform a single non-blocking telemetry sample."""
        raise NotImplementedError

    async def run_once(self, callback: Optional[OnReadingsCallback] = None) -> List[MetricReading]:
        if self._lock.locked():
            # Prevent overlapping collection tasks
            return []

        async with self._lock:
            t0 = time.perf_counter()
            self._health.last_run_started_utc = utc_now_iso()
            try:
                comps, readings = await asyncio.wait_for(
                    self.collect(), timeout=self.default_timeout_sec
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                n = self._health.total_runs
                self._health.total_runs = n + 1
                self._health.last_duration_ms = round(elapsed_ms, 2)
                self._health.avg_duration_ms = round(
                    (self._health.avg_duration_ms * n + elapsed_ms) / (n + 1), 2
                )
                self._health.max_duration_ms = round(
                    max(self._health.max_duration_ms, elapsed_ms), 2
                )
                self._health.last_success_utc = utc_now_iso()
                self._health.consecutive_errors = 0
                self._health.metrics_emitted = len(readings)

                if callback:
                    await callback(self.name, comps, readings)
                return readings
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self._health.total_runs += 1
                self._health.total_errors += 1
                self._health.consecutive_errors += 1
                self._health.last_duration_ms = round(elapsed_ms, 2)
                self._health.last_error_utc = utc_now_iso()
                self._health.last_error_message = f"{exc.__class__.__name__}: {exc}"
                logger.warning("Collector %s error: %s", self.name, exc, exc_info=False)
                return []

    def start(self, callback: OnReadingsCallback) -> None:
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop(callback), name=f"collector:{self.name}")

    async def stop(self) -> None:
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        self._health.running = False
        try:
            await self.shutdown()
        except Exception as exc:
            logger.debug("Collector %s shutdown error: %s", self.name, exc)

    async def _loop(self, callback: OnReadingsCallback) -> None:
        self._health.running = True
        try:
            await self.initialize()
        except Exception as exc:
            self._health.total_errors += 1
            self._health.last_error_utc = utc_now_iso()
            self._health.last_error_message = f"init_failed:{exc.__class__.__name__}: {exc}"
            logger.error("Collector %s init error: %s", self.name, exc)

        while not self._stop_event.is_set():
            loop_start = time.perf_counter()
            if self.enabled:
                await self.run_once(callback)

            # Controlled backoff if collector is repeatedly failing
            backoff_mult = min(8, 2 ** max(0, self._health.consecutive_errors - 2))
            target_sec = (self.poll_interval_ms / 1000.0) * backoff_mult
            spent = time.perf_counter() - loop_start
            sleep_sec = max(0.05, target_sec - spent)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=sleep_sec)
            except asyncio.TimeoutError:
                continue
