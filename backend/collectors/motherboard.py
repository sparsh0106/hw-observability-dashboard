"""Motherboard Voltage, Current & Raw Hwmon Channel Inspector Collector (Section 13)."""
from __future__ import annotations

import glob
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from ..identity import (
    build_stable_sensor_id,
    filter_valid_temp_threshold_celsius,
    utc_now_iso,
)
from ..models import (
    AvailabilityStatus,
    CollectionStatus,
    ComponentCategory,
    ComponentDescriptor,
    MeasurementKind,
    MetricReading,
    QualityStatus,
)
from ..registry import SensorRegistry
from .base import BaseCollector, read_sysfs_int, read_sysfs_str


_CHAN_INPUT_RE = re.compile(r"^(in|curr|power|energy|temp|fan)\d+_input$|^pwm\d+$")


class MotherboardCollector(BaseCollector):
    """
    Enumerates all accessible Linux hwmon voltage, current, power, energy, temperature,
    fan, and PWM channels in a raw engineering inspection matrix.
    Preserves raw names (in0, curr1, temp2...) without inventing CPU Vcore/VRM/Chipset labels.
    """

    name = "motherboard"
    default_timeout_sec = 5.0

    def __init__(self, registry: SensorRegistry, poll_interval_ms: int = 2000) -> None:
        super().__init__(poll_interval_ms=poll_interval_ms)
        self._registry = registry

    async def collect(self) -> Tuple[List[ComponentDescriptor], List[MetricReading]]:
        now_iso = utc_now_iso()
        comp_id = "motherboard-hwmon-0"
        readings: List[MetricReading] = []
        chips_inventory: List[Dict[str, Any]] = []

        comp = ComponentDescriptor(
            component_id=comp_id,
            category=ComponentCategory.MOTHERBOARD,
            name="Dell 0D42DN Mainboard & Raw Hwmon Sensor Bus",
            vendor="Dell Inc.",
            model="0D42DN (Rev A01) — Intel Alder Lake PCH-P / EC WMI / ACPI",
            device_path="/sys/class/hwmon",
            discovered_at_utc=now_iso,
            updated_at_utc=now_iso,
        )

        for hw in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
            hw_base = os.path.basename(hw)
            real_hw = os.path.realpath(hw)
            chip, _ = read_sysfs_str(f"{hw}/name")
            chip = chip or hw_base

            drv_link = f"{hw}/device/driver"
            driver = (
                os.path.basename(os.path.realpath(drv_link))
                if os.path.exists(drv_link)
                else chip
            )
            dev_assoc = os.path.realpath(f"{hw}/device") if os.path.exists(f"{hw}/device") else real_hw

            channels: List[Dict[str, Any]] = []
            for fpath in sorted(glob.glob(f"{hw}/*")):
                fname = os.path.basename(fpath)
                if not os.path.isfile(fpath) or not _CHAN_INPUT_RE.match(fname):
                    continue

                if fname.startswith("pwm"):
                    base_chan = fname
                    ctype = "pwm"
                else:
                    base_chan = fname[:-6]  # strip _input
                    ctype = re.match(r"^([a-z]+)", base_chan).group(1)  # type: ignore

                lbl, lbl_err = read_sysfs_str(f"{hw}/{base_chan}_label")
                raw_val, val_err = read_sysfs_int(fpath)

                min_raw, _ = read_sysfs_int(f"{hw}/{base_chan}_min")
                max_raw, _ = read_sysfs_int(f"{hw}/{base_chan}_max")
                crit_raw, _ = read_sysfs_int(f"{hw}/{base_chan}_crit")

                norm_val: Optional[float] = None
                norm_min: Optional[float] = None
                norm_max: Optional[float] = None
                norm_crit: Optional[float] = None
                unit = ""
                mkind = MeasurementKind.DIRECT

                if ctype == "in":
                    # Linux hwmon voltage is millivolts -> Volts
                    unit = "V"
                    if raw_val is not None:
                        norm_val = round(raw_val / 1000.0, 4)
                    if min_raw is not None:
                        norm_min = round(min_raw / 1000.0, 4)
                    if max_raw is not None:
                        norm_max = round(max_raw / 1000.0, 4)
                    if crit_raw is not None:
                        norm_crit = round(crit_raw / 1000.0, 4)
                elif ctype == "curr":
                    # Linux hwmon current is milliamps -> Amps
                    unit = "A"
                    if raw_val is not None:
                        norm_val = round(raw_val / 1000.0, 4)
                    if max_raw is not None:
                        norm_max = round(max_raw / 1000.0, 4)
                elif ctype == "power":
                    # microwatts -> Watts
                    unit = "W"
                    if raw_val is not None:
                        norm_val = round(raw_val / 1_000_000.0, 3)
                elif ctype == "energy":
                    # microjoules -> Joules
                    unit = "J"
                    mkind = MeasurementKind.CUMULATIVE
                    if raw_val is not None:
                        norm_val = round(raw_val / 1_000_000.0, 3)
                elif ctype == "temp":
                    unit = "C"
                    if raw_val is not None:
                        norm_val = round(raw_val / 1000.0, 2)
                    mn_c = min_raw / 1000.0 if min_raw is not None else None
                    mx_c = max_raw / 1000.0 if max_raw is not None else None
                    norm_min = filter_valid_temp_threshold_celsius(mn_c, mn_c, mx_c)
                    norm_max = filter_valid_temp_threshold_celsius(mx_c, mn_c, mx_c)
                    norm_crit = filter_valid_temp_threshold_celsius(
                        crit_raw / 1000.0 if crit_raw is not None else None
                    )
                elif ctype == "fan":
                    unit = "RPM"
                    norm_val = float(raw_val) if raw_val is not None else None
                    norm_min = float(min_raw) if min_raw is not None else None
                    norm_max = float(max_raw) if max_raw is not None else None
                elif ctype == "pwm":
                    unit = "PWM(0-255)"
                    norm_val = float(raw_val) if raw_val is not None else None

                # Emit direct MetricReadings for voltage, current, power, energy channels
                # (temperature & fan channels are already registered by primary collectors to avoid duplicate sensor IDs,
                #  while ALL channels appear in the Raw Hwmon Inspection table!)
                if ctype in ("in", "curr", "power", "energy"):
                    sid, prov = build_stable_sensor_id("hwmon_raw", hw, chip, base_chan)
                    verified_lbl = lbl if (lbl and not lbl_err) else f"{base_chan} (unlabeled)"
                    disp = f"{chip} {verified_lbl} ({ctype.upper()})"

                    readings.append(
                        MetricReading(
                            metric_id=f"motherboard.{chip.lower()}.{base_chan}",
                            sensor_id=sid,
                            component_id=comp_id,
                            category=ComponentCategory.MOTHERBOARD,
                            raw_label=lbl if (lbl and not lbl_err) else base_chan,
                            display_label=disp,
                            chip_name=chip,
                            raw_value=raw_val,
                            value=norm_val if val_err is None else None,
                            unit=unit,
                            measurement_kind=mkind,
                            availability_status=AvailabilityStatus.AVAILABLE,
                            collection_status=(
                                CollectionStatus.SUCCESS
                                if val_err is None
                                else CollectionStatus.COLLECTION_ERROR
                            ),
                            quality=(
                                QualityStatus.VALIDATED
                                if (lbl and not lbl_err)
                                else QualityStatus.UNVERIFIED
                            ),
                            timestamp_utc=now_iso,
                            source=chip,
                            source_path=os.path.realpath(fpath),
                            driver=driver,
                            collector_name=self.name,
                            poll_interval_ms=self.poll_interval_ms,
                            is_provisional_id=prov,
                            error_detail=val_err,
                            notes="Raw hwmon channel preserved without unverified board rail guessing.",
                        )
                    )

                channels.append(
                    {
                        "raw_channel": base_chan,
                        "type": ctype,
                        "label": lbl if (lbl and not lbl_err) else None,
                        "label_status": "verified" if (lbl and not lbl_err) else (lbl_err or "unlabeled"),
                        "raw_value": raw_val,
                        "normalized_value": norm_val,
                        "unit": unit,
                        "min": norm_min,
                        "max": norm_max,
                        "crit": norm_crit,
                        "raw_min": min_raw,
                        "raw_max": max_raw,
                        "raw_crit": crit_raw,
                        "source_path": os.path.realpath(fpath),
                        "error": val_err,
                    }
                )

            chips_inventory.append(
                {
                    "volatile_hwmon_id": hw_base,
                    "chip_name": chip,
                    "driver": driver,
                    "resolved_device_path": dev_assoc,
                    "channel_count": len(channels),
                    "channels": channels,
                }
            )

        self._registry.set_subsystem_payload(
            "motherboard",
            {
                "timestamp_utc": now_iso,
                "provenance_policy": (
                    "Generic channels (in0, curr1, temp2..6) are never assigned to CPU Vcore, VRM, or chipset "
                    "unless explicitly verified by hardware chip & label."
                ),
                "hwmon_chips": chips_inventory,
            },
        )

        return [comp], readings
