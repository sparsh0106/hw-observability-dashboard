"""Thermal Zones, Hwmon Temperatures, Dell EC Fans, PWM & Cooling Devices Collector (Section 11)."""
from __future__ import annotations

import glob
import os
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
    HealthSeverity,
    MeasurementKind,
    MetricReading,
    QualityStatus,
    ThresholdSource,
)
from ..registry import SensorRegistry
from .base import BaseCollector, read_sysfs_int, read_sysfs_str


# Verified cross-interface duplicate correlation rules discovered in Phase 0 on Dell G15 5520
DELL_EC_TEMP_CORRELATION: Dict[str, Tuple[str, str, bool]] = {
    # key "chip:chan" -> (duplicate_group_id, correlation_note, is_primary)
    "dell_ddv:temp1": ("dup:dell.ec.cpu_temp", "Dell EC CPU sensor (matches dell_smm/temp1, alienware_wmi/temp1, ACPI TCPU)", True),
    "alienware_wmi:temp1": ("dup:dell.ec.cpu_temp", "Duplicate exposure of Dell EC CPU sensor via alienware_wmi", False),
    "dell_smm:temp1": ("dup:dell.ec.cpu_temp", "Duplicate exposure of Dell EC CPU sensor via dell_smm", False),
    "thermal:TCPU": ("dup:dell.ec.cpu_temp", "Duplicate exposure of Dell EC CPU sensor via ACPI thermal_zone (TCPU)", False),

    "dell_ddv:temp2": ("dup:dell.ec.tcvr", "Dell EC board thermal channel 2 (correlates with ACPI zone TCVR)", True),
    "dell_smm:temp2": ("dup:dell.ec.tcvr", "Duplicate exposure of Dell EC channel 2 via dell_smm", False),
    "thermal:TCVR": ("dup:dell.ec.tcvr", "ACPI thermal zone TCVR (same EC register as dell_ddv/dell_smm temp2)", False),

    "dell_ddv:temp3": ("dup:dell.ec.tgvr", "Dell EC board thermal channel 3 (correlates with ACPI zone TGVR)", True),
    "dell_smm:temp3": ("dup:dell.ec.tgvr", "Duplicate exposure of Dell EC channel 3 via dell_smm", False),
    "thermal:TGVR": ("dup:dell.ec.tgvr", "ACPI thermal zone TGVR (same EC register as dell_ddv/dell_smm temp3)", False),

    "dell_ddv:temp4": ("dup:dell.ec.ambt", "Dell EC ambient thermal channel 4 (correlates with ACPI zone AMBT)", True),
    "dell_smm:temp4": ("dup:dell.ec.ambt", "Duplicate exposure of Dell EC channel 4 via dell_smm", False),
    "thermal:AMBT": ("dup:dell.ec.ambt", "ACPI thermal zone AMBT (same EC register as dell_ddv/dell_smm temp4)", False),

    "dell_ddv:temp5": ("dup:dell.ec.vram", "Dell EC thermal channel 5 (correlates with ACPI zone VRAM proximity)", True),
    "dell_smm:temp5": ("dup:dell.ec.vram", "Duplicate exposure of Dell EC channel 5 via dell_smm", False),
    "thermal:VRAM": ("dup:dell.ec.vram", "ACPI thermal zone VRAM (same EC register as dell_ddv/dell_smm temp5)", False),

    "dell_ddv:temp6": ("dup:battery.bat0.temp", "Coarse 1C EC mirror of BAT0 pack temperature", False),
    "dell_smm:temp6": ("dup:battery.bat0.temp", "Coarse 1C EC mirror of BAT0 pack temperature", False),
    "thermal:BAT0": ("dup:battery.bat0.temp", "ACPI thermal zone BAT0 mirror of battery pack temperature", False),
    "BAT0:temp1": ("dup:battery.bat0.temp", "ACPI BAT0 hwmon mirror of power_supply/BAT0/temp", False),

    "dell_ddv:temp7": ("dup:dell.ec.gpu_temp", "Dell EC Video/GPU thermal channel (matches alienware_wmi/temp2, dell_smm/temp7, ACPI TVGA)", True),
    "alienware_wmi:temp2": ("dup:dell.ec.gpu_temp", "Duplicate exposure of Dell EC GPU thermal channel via alienware_wmi", False),
    "dell_smm:temp7": ("dup:dell.ec.gpu_temp", "Duplicate exposure of Dell EC GPU thermal channel via dell_smm", False),
    "thermal:TVGA": ("dup:dell.ec.gpu_temp", "ACPI thermal zone TVGA (same EC register as dell_ddv/dell_smm temp7)", False),

    "thermal:x86_pkg_temp": ("dup:cpu.package.temp", "Secondary thermal_zone exposure of Intel CPU Package DTS (primary: coretemp Package id 0)", False),
    "iwlwifi_1:temp1": ("dup:wifi.iwlwifi.temp", "Intel AX201 Wi-Fi 6 die temperature (primary hwmon)", True),
    "thermal:iwlwifi_1": ("dup:wifi.iwlwifi.temp", "ACPI/virtual thermal_zone parent of hwmon iwlwifi_1", False),
}


class ThermalFansCollector(BaseCollector):
    """
    Strictly read-only thermal, fan tachometer, PWM duty, and cooling device collector.
    NEVER writes to pwm*, pwm*_enable, fan*, or cooling_device*/cur_state.
    """

    name = "thermal_fans"
    default_timeout_sec = 5.0

    def __init__(self, registry: SensorRegistry, poll_interval_ms: int = 1500) -> None:
        super().__init__(poll_interval_ms=poll_interval_ms)
        self._registry = registry

    async def collect(self) -> Tuple[List[ComponentDescriptor], List[MetricReading]]:
        now_iso = utc_now_iso()
        comps: List[ComponentDescriptor] = []
        readings: List[MetricReading] = []

        thermal_sensors_list: List[Dict[str, Any]] = []
        thermal_zones_list: List[Dict[str, Any]] = []
        fans_by_slot: Dict[str, Dict[str, Any]] = {}
        raw_fan_channels: List[Dict[str, Any]] = []
        cooling_devices_list: List[Dict[str, Any]] = []

        comp_thermal = ComponentDescriptor(
            component_id="thermal-subsystem-0",
            category=ComponentCategory.THERMAL,
            name="Platform Thermal Sensors & ACPI Zones",
            vendor="Dell Inc. / Intel",
            model="Dell G15 5520 EC & ACPI Thermal Subsystem",
            device_path="/sys/class/thermal",
            discovered_at_utc=now_iso,
            updated_at_utc=now_iso,
        )
        comp_fans = ComponentDescriptor(
            component_id="cooling-fans-0",
            category=ComponentCategory.FAN_COOLING,
            name="Dell G15 5520 Dual Cooling Fans & Thermal Actuators",
            vendor="Dell Inc.",
            model="EC SMM / WMI Dual Fan Assembly (Read-Only Monitoring)",
            driver="dell_smm_hwmon / alienware_wmi / dell_wmi_ddv",
            device_path="/sys/class/hwmon",
            discovered_at_utc=now_iso,
            updated_at_utc=now_iso,
            metadata={"read_only_enforced": True},
        )
        comps.extend([comp_thermal, comp_fans])

        # ------------------------------------------------------------------
        # 1. Hwmon Thermal Channels (excluding coretemp & nvme handled by primary collectors,
        #    while including them in unified thermal payload summary!)
        # ------------------------------------------------------------------
        for hw in sorted(glob.glob("/sys/class/hwmon/hwmon*")):
            chip, _ = read_sysfs_str(f"{hw}/name")
            if not chip:
                continue

            # Temperature channels
            if chip not in ("coretemp", "nvme"):
                for inp in sorted(glob.glob(f"{hw}/temp*_input")):
                    prefix = inp[:-6]
                    chan = os.path.basename(prefix)  # temp1, temp2...
                    lbl, lbl_err = read_sysfs_str(f"{prefix}_label")
                    raw_lbl = lbl if (lbl and not lbl_err) else chan

                    raw_mc, err = read_sysfs_int(inp)
                    min_mc, _ = read_sysfs_int(f"{prefix}_min")
                    max_mc, _ = read_sysfs_int(f"{prefix}_max")
                    crit_mc, _ = read_sysfs_int(f"{prefix}_crit")

                    val_c = round(raw_mc / 1000.0, 2) if (raw_mc is not None and not err) else None
                    min_raw_c = min_mc / 1000.0 if min_mc is not None else None
                    max_raw_c = max_mc / 1000.0 if max_mc is not None else None
                    warn_c = filter_valid_temp_threshold_celsius(max_raw_c, min_raw_c, max_raw_c)
                    crit_c = filter_valid_temp_threshold_celsius(
                        crit_mc / 1000.0 if crit_mc is not None else None
                    )

                    corr_key = f"{chip}:{chan}"
                    dup_grp, corr_note, is_prim = DELL_EC_TEMP_CORRELATION.get(
                        corr_key, (None, None, True)
                    )

                    # Honest naming: preserve raw label & chip without inventing unverified board positions!
                    if lbl and not lbl_err:
                        disp_lbl = f"{chip} {chan} ({lbl}) Temperature"
                    else:
                        disp_lbl = f"{chip} {chan} (unlabeled raw channel) Temperature"

                    sid, prov = build_stable_sensor_id("hwmon", hw, chip, chan)
                    metric_id = f"thermal.{chip}.{chan}"

                    readings.append(
                        MetricReading(
                            metric_id=metric_id,
                            sensor_id=sid,
                            component_id="thermal-subsystem-0",
                            category=ComponentCategory.THERMAL,
                            raw_label=raw_lbl,
                            display_label=disp_lbl,
                            chip_name=chip,
                            raw_value=raw_mc,
                            value=val_c,
                            unit="C",
                            measurement_kind=MeasurementKind.DIRECT,
                            availability_status=AvailabilityStatus.AVAILABLE,
                            collection_status=(
                                CollectionStatus.SUCCESS if err is None else CollectionStatus.COLLECTION_ERROR
                            ),
                            quality=QualityStatus.VALIDATED,
                            timestamp_utc=now_iso,
                            source=chip,
                            source_path=os.path.realpath(inp),
                            driver=chip,
                            collector_name=self.name,
                            poll_interval_ms=self.poll_interval_ms,
                            warning_threshold=warn_c,
                            critical_threshold=crit_c,
                            threshold_source=ThresholdSource.HARDWARE_DEFINED if (warn_c or crit_c) else None,
                            duplicate_group_id=dup_grp,
                            is_primary_in_group=is_prim,
                            is_provisional_id=prov,
                            error_detail=err,
                            notes=corr_note,
                        )
                    )
                    thermal_sensors_list.append(
                        {
                            "sensor_id": sid,
                            "chip": chip,
                            "channel": chan,
                            "raw_label": raw_lbl,
                            "display_label": disp_lbl,
                            "temperature_c": val_c,
                            "warning_threshold_c": warn_c,
                            "critical_threshold_c": crit_c,
                            "duplicate_group_id": dup_grp,
                            "is_primary": is_prim,
                            "correlation_note": corr_note,
                            "path": os.path.realpath(inp),
                        }
                    )

            # ------------------------------------------------------------------
            # 2. Fan Tachometer & PWM Channels (dell_smm, alienware_wmi, dell_ddv)
            # ------------------------------------------------------------------
            for finp in sorted(glob.glob(f"{hw}/fan*_input")):
                fprefix = finp[:-6]
                fchan = os.path.basename(fprefix)  # fan1, fan2
                idx_str = fchan[3:]
                flbl, flbl_err = read_sysfs_str(f"{fprefix}_label")
                rpm_val, rpm_err = read_sysfs_int(finp)
                fmin, _ = read_sysfs_int(f"{fprefix}_min")
                fmax, _ = read_sysfs_int(f"{fprefix}_max")
                ftarget, _ = read_sysfs_int(f"{fprefix}_target")
                fboost, _ = read_sysfs_int(f"{fprefix}_boost")

                # Check matching read-only pwm<N> channel on same hwmon chip
                pwm_path = f"{hw}/pwm{idx_str}"
                pwm_raw, pwm_err = (
                    read_sysfs_int(pwm_path) if os.path.exists(pwm_path) else (None, None)
                )
                pwm_en, _ = (
                    read_sysfs_int(f"{pwm_path}_enable")
                    if os.path.exists(f"{pwm_path}_enable")
                    else (None, None)
                )

                dup_fan_grp = f"dup:dell.ec.{fchan}"
                # Make alienware_wmi primary for fan RPM because it exposes verified label ('CPU Fan' / 'GPU Fan') without ENODATA error,
                # while dell_smm is primary for raw PWM & target RPM!
                is_prim_rpm = chip == "alienware_wmi"

                raw_lbl = flbl if (flbl and not flbl_err) else f"{fchan} ({flbl_err or 'unlabeled'})"
                friendly_fan = (
                    flbl
                    if (flbl and not flbl_err)
                    else ("CPU Fan (EC Slot 1)" if fchan == "fan1" else "GPU/Video Fan (EC Slot 2)")
                )

                sid_rpm, prov = build_stable_sensor_id("hwmon", hw, chip, f"{fchan}_input")
                metric_rpm = (
                    f"fan.{fchan}.rpm" if is_prim_rpm else f"fan.{chip}.{fchan}.rpm"
                )

                readings.append(
                    MetricReading(
                        metric_id=metric_rpm,
                        sensor_id=sid_rpm,
                        component_id="cooling-fans-0",
                        category=ComponentCategory.FAN_COOLING,
                        raw_label=raw_lbl,
                        display_label=f"{friendly_fan} Speed [{chip}]",
                        chip_name=chip,
                        raw_value=rpm_val,
                        value=rpm_val if rpm_err is None else None,
                        unit="RPM",
                        measurement_kind=MeasurementKind.DIRECT,
                        availability_status=AvailabilityStatus.AVAILABLE,
                        collection_status=(
                            CollectionStatus.SUCCESS if rpm_err is None else CollectionStatus.COLLECTION_ERROR
                        ),
                        quality=QualityStatus.VALIDATED,
                        timestamp_utc=now_iso,
                        source=chip,
                        source_path=os.path.realpath(finp),
                        driver=chip,
                        collector_name=self.name,
                        poll_interval_ms=self.poll_interval_ms,
                        duplicate_group_id=dup_fan_grp,
                        is_primary_in_group=is_prim_rpm,
                        is_provisional_id=prov,
                        error_detail=rpm_err,
                        notes=(
                            f"Hardware-reported max={fmax} RPM, min={fmin} RPM."
                            if fmax is not None
                            else None
                        ),
                    )
                )

                if ftarget is not None:
                    sid_tgt, _ = build_stable_sensor_id("hwmon", hw, chip, f"{fchan}_target")
                    readings.append(
                        MetricReading(
                            metric_id=f"fan.{fchan}.target_rpm",
                            sensor_id=sid_tgt,
                            component_id="cooling-fans-0",
                            category=ComponentCategory.FAN_COOLING,
                            raw_label=f"{fchan}_target",
                            display_label=f"{friendly_fan} EC Target Speed [{chip}]",
                            chip_name=chip,
                            raw_value=ftarget,
                            value=ftarget,
                            unit="RPM",
                            measurement_kind=MeasurementKind.DIRECT,
                            quality=QualityStatus.VALIDATED,
                            timestamp_utc=now_iso,
                            source=chip,
                            source_path=os.path.realpath(f"{fprefix}_target"),
                            driver=chip,
                            collector_name=self.name,
                            poll_interval_ms=self.poll_interval_ms,
                        )
                    )

                # Derived tachometer percentage ONLY when hardware fmax > 0 is provided, kept strictly distinct from PWM!
                derived_tach_pct: Optional[float] = None
                if rpm_val is not None and fmax is not None and fmax > 0:
                    derived_tach_pct = round((rpm_val / fmax) * 100.0, 1)
                    if is_prim_rpm:
                        sid_pct, _ = build_stable_sensor_id("hwmon", hw, chip, f"{fchan}_derived_rpm_pct")
                        readings.append(
                            MetricReading(
                                metric_id=f"fan.{fchan}.derived_speed_pct",
                                sensor_id=sid_pct,
                                component_id="cooling-fans-0",
                                category=ComponentCategory.FAN_COOLING,
                                raw_label=f"{fchan}_input / {fchan}_max * 100",
                                display_label=f"{friendly_fan} Normalized Tachometer Speed (vs {fmax} RPM max)",
                                chip_name=chip,
                                raw_value=rpm_val,
                                value=derived_tach_pct,
                                unit="%",
                                measurement_kind=MeasurementKind.DERIVED,
                                quality=QualityStatus.DERIVED,
                                timestamp_utc=now_iso,
                                source=chip,
                                source_path=os.path.realpath(finp),
                                driver=chip,
                                collector_name=self.name,
                                poll_interval_ms=self.poll_interval_ms,
                                notes=f"Derived from actual tachometer RPM / {chip}-reported fan_max ({fmax} RPM). Distinct from PWM duty cycle.",
                            )
                        )

                # Raw PWM reading (0..255) & PWM duty percentage (strictly separate from tachometer RPM %!)
                pwm_duty_pct: Optional[float] = None
                if pwm_raw is not None and pwm_err is None:
                    pwm_duty_pct = round((pwm_raw / 255.0) * 100.0, 1)
                    sid_pwm, _ = build_stable_sensor_id("hwmon", hw, chip, f"pwm{idx_str}")
                    readings.append(
                        MetricReading(
                            metric_id=f"fan.pwm{idx_str}.raw",
                            sensor_id=sid_pwm,
                            component_id="cooling-fans-0",
                            category=ComponentCategory.FAN_COOLING,
                            raw_label=f"pwm{idx_str}",
                            display_label=f"{friendly_fan} Raw PWM Register (0-255, Read-Only)",
                            chip_name=chip,
                            raw_value=pwm_raw,
                            value=pwm_raw,
                            unit="PWM(0-255)",
                            measurement_kind=MeasurementKind.DIRECT,
                            quality=QualityStatus.VALIDATED,
                            timestamp_utc=now_iso,
                            source=chip,
                            source_path=os.path.realpath(pwm_path),
                            driver=chip,
                            collector_name=self.name,
                            poll_interval_ms=self.poll_interval_ms,
                        )
                    )
                    sid_pwmpct, _ = build_stable_sensor_id("hwmon", hw, chip, f"pwm{idx_str}_duty_pct")
                    readings.append(
                        MetricReading(
                            metric_id=f"fan.pwm{idx_str}.duty_pct",
                            sensor_id=sid_pwmpct,
                            component_id="cooling-fans-0",
                            category=ComponentCategory.FAN_COOLING,
                            raw_label=f"pwm{idx_str}/255*100",
                            display_label=f"{friendly_fan} PWM Duty Cycle (NOT Fan RPM %)",
                            chip_name=chip,
                            raw_value=pwm_raw,
                            value=pwm_duty_pct,
                            unit="%",
                            measurement_kind=MeasurementKind.DERIVED,
                            quality=QualityStatus.DERIVED,
                            timestamp_utc=now_iso,
                            source=chip,
                            source_path=os.path.realpath(pwm_path),
                            driver=chip,
                            collector_name=self.name,
                            poll_interval_ms=self.poll_interval_ms,
                            notes="PWM command duty cycle (pwm/255). Non-linear with physical RPM; never equated with fan speed percentage.",
                        )
                    )

                raw_entry = {
                    "chip": chip,
                    "channel": fchan,
                    "label": flbl if not flbl_err else None,
                    "label_error": flbl_err,
                    "rpm": rpm_val,
                    "min_rpm": fmin,
                    "max_rpm": fmax,
                    "target_rpm": ftarget,
                    "boost": fboost,
                    "pwm_raw_0_255": pwm_raw,
                    "pwm_duty_pct": pwm_duty_pct,
                    "pwm_enable_mode": pwm_en,
                    "derived_tach_pct": derived_tach_pct,
                    "path": os.path.realpath(finp),
                }
                raw_fan_channels.append(raw_entry)

                # Merge into logical fan slot summary (fan1 = CPU Fan, fan2 = GPU/Video Fan)
                slot = fans_by_slot.setdefault(
                    fchan,
                    {
                        "slot": fchan,
                        "label": "CPU Fan" if fchan == "fan1" else "GPU / Video Fan",
                        "rpm": rpm_val,
                        "target_rpm": None,
                        "pwm_raw_0_255": None,
                        "pwm_duty_pct": None,
                        "pwm_enable_mode": None,
                        "reported_limits_by_driver": {},
                        "sources": [],
                    },
                )
                if flbl and not flbl_err and chip == "alienware_wmi":
                    slot["label"] = flbl
                if rpm_val is not None:
                    slot["rpm"] = rpm_val
                if ftarget is not None:
                    slot["target_rpm"] = ftarget
                if pwm_raw is not None:
                    slot["pwm_raw_0_255"] = pwm_raw
                    slot["pwm_duty_pct"] = pwm_duty_pct
                    slot["pwm_enable_mode"] = pwm_en
                if fmax is not None:
                    slot["reported_limits_by_driver"][chip] = {
                        "min_rpm": fmin,
                        "max_rpm": fmax,
                        "derived_tach_pct": derived_tach_pct,
                    }
                slot["sources"].append(chip)

        # ------------------------------------------------------------------
        # 3. ACPI / Platform Thermal Zones (/sys/class/thermal/thermal_zone*)
        # ------------------------------------------------------------------
        for tz in sorted(
            glob.glob("/sys/class/thermal/thermal_zone*"),
            key=lambda p: int(os.path.basename(p).replace("thermal_zone", "")),
        ):
            tz_name = os.path.basename(tz)
            tz_type, _ = read_sysfs_str(f"{tz}/type")
            tz_mode, _ = read_sysfs_str(f"{tz}/mode")
            raw_mc, err = read_sysfs_int(f"{tz}/temp")
            val_c = round(raw_mc / 1000.0, 2) if (raw_mc is not None and not err) else None

            valid_trips: List[Dict[str, Any]] = []
            invalid_sentinel_trips_filtered = 0
            warn_trip_c: Optional[float] = None
            crit_trip_c: Optional[float] = None

            for tp_file in sorted(glob.glob(f"{tz}/trip_point_*_temp")):
                idx = os.path.basename(tp_file).split("_")[2]
                ttype, _ = read_sysfs_str(f"{tz}/trip_point_{idx}_type")
                tmc, _ = read_sysfs_int(tp_file)
                tc = filter_valid_temp_threshold_celsius(tmc / 1000.0 if tmc is not None else None)
                if tc is None:
                    invalid_sentinel_trips_filtered += 1
                    continue
                valid_trips.append({"index": int(idx), "type": ttype or "unknown", "temp_c": tc})
                if ttype in ("critical", "hot"):
                    crit_trip_c = min(crit_trip_c, tc) if crit_trip_c is not None else tc
                elif ttype in ("passive", "active"):
                    warn_trip_c = min(warn_trip_c, tc) if warn_trip_c is not None else tc

            corr_key = f"thermal:{tz_type}"
            dup_grp, corr_note, is_prim = DELL_EC_TEMP_CORRELATION.get(
                corr_key, (None, None, True)
            )

            type_slug = (tz_type or tz_name).replace(" ", "_")
            sid, prov = build_stable_sensor_id(
                "thermal_zone", tz, "acpi_thermal", type_slug, explicit_hw_id=f"tz_type:{type_slug}"
            )

            readings.append(
                MetricReading(
                    metric_id=f"thermal.zone.{type_slug.lower()}",
                    sensor_id=sid,
                    component_id="thermal-subsystem-0",
                    category=ComponentCategory.THERMAL,
                    raw_label=f"{tz_name} ({tz_type})",
                    display_label=f"Thermal Zone {tz_type or tz_name}",
                    chip_name="acpi_thermal",
                    raw_value=raw_mc,
                    value=val_c,
                    unit="C",
                    measurement_kind=MeasurementKind.DIRECT,
                    availability_status=AvailabilityStatus.AVAILABLE,
                    collection_status=(
                        CollectionStatus.SUCCESS if err is None else CollectionStatus.COLLECTION_ERROR
                    ),
                    quality=QualityStatus.VALIDATED,
                    timestamp_utc=now_iso,
                    source="thermal_sysfs",
                    source_path=f"{tz}/temp",
                    collector_name=self.name,
                    poll_interval_ms=self.poll_interval_ms,
                    warning_threshold=warn_trip_c,
                    critical_threshold=crit_trip_c,
                    threshold_source=(
                        ThresholdSource.KERNEL_REPORTED if (warn_trip_c or crit_trip_c) else None
                    ),
                    duplicate_group_id=dup_grp,
                    is_primary_in_group=is_prim,
                    is_provisional_id=prov,
                    notes=corr_note,
                )
            )

            thermal_zones_list.append(
                {
                    "zone": tz_name,
                    "type": tz_type,
                    "mode": tz_mode,
                    "temperature_c": val_c,
                    "valid_trip_points": valid_trips,
                    "sentinel_trips_filtered": invalid_sentinel_trips_filtered,
                    "warning_trip_c": warn_trip_c,
                    "critical_trip_c": crit_trip_c,
                    "duplicate_group_id": dup_grp,
                    "is_primary": is_prim,
                    "correlation_note": corr_note,
                }
            )

        # ------------------------------------------------------------------
        # 4. Cooling Devices (/sys/class/thermal/cooling_device*)
        # ------------------------------------------------------------------
        for cd in sorted(
            glob.glob("/sys/class/thermal/cooling_device*"),
            key=lambda p: int(os.path.basename(p).replace("cooling_device", "")),
        ):
            cd_name = os.path.basename(cd)
            cd_type, _ = read_sysfs_str(f"{cd}/type")
            cur_st, _ = read_sysfs_int(f"{cd}/cur_state")
            max_st, _ = read_sysfs_int(f"{cd}/max_state")
            cooling_devices_list.append(
                {
                    "device": cd_name,
                    "type": cd_type,
                    "cur_state": cur_st,
                    "max_state": max_st,
                    "active": (cur_st is not None and cur_st > 0),
                }
            )

        self._registry.set_subsystem_payload(
            "thermal_fans",
            {
                "timestamp_utc": now_iso,
                "read_only_guarantee": "Strictly read-only monitoring. Fan PWM writes, fan curves, and EC register writes are prohibited.",
                "logical_fans": list(fans_by_slot.values()),
                "raw_fan_channels": raw_fan_channels,
                "hwmon_thermal_sensors": thermal_sensors_list,
                "thermal_zones": thermal_zones_list,
                "cooling_devices": cooling_devices_list,
            },
        )

        return comps, readings
