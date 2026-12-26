"""Battery, AC Adapter, USB-C PD & Power Domains Collector (Section 12)."""
from __future__ import annotations

import glob
import os
from typing import Any, Dict, List, Optional, Tuple

from ..identity import build_stable_sensor_id, utc_now_iso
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


class BatteryPowerCollector(BaseCollector):
    name = "battery_power"
    default_timeout_sec = 4.0

    def __init__(self, registry: SensorRegistry, poll_interval_ms: int = 3000) -> None:
        super().__init__(poll_interval_ms=poll_interval_ms)
        self._registry = registry

    async def collect(self) -> Tuple[List[ComponentDescriptor], List[MetricReading]]:
        now_iso = utc_now_iso()
        comps: List[ComponentDescriptor] = []
        readings: List[MetricReading] = []

        ac_adapters: List[Dict[str, Any]] = []
        batteries: List[Dict[str, Any]] = []
        usb_pd_sources: List[Dict[str, Any]] = []
        any_ac_online: Optional[bool] = None

        for psy in sorted(glob.glob("/sys/class/power_supply/*")):
            pname = os.path.basename(psy)
            ptype, _ = read_sysfs_str(f"{psy}/type")
            if not ptype:
                continue

            if ptype == "Mains":
                online_v, _ = read_sysfs_int(f"{psy}/online")
                is_online = (online_v == 1) if online_v is not None else None
                if is_online is not None:
                    any_ac_online = bool(any_ac_online or is_online)

                comp_id = f"power-mains-{pname.lower()}"
                comps.append(
                    ComponentDescriptor(
                        component_id=comp_id,
                        category=ComponentCategory.BATTERY_POWER,
                        name=f"AC Mains Adapter ({pname})",
                        device_path=os.path.realpath(psy),
                        discovered_at_utc=now_iso,
                        updated_at_utc=now_iso,
                        metadata={"type": ptype, "online": is_online},
                    )
                )
                sid, _ = build_stable_sensor_id("power_supply", psy, pname, "online")
                readings.append(
                    MetricReading(
                        metric_id=f"power.ac.{pname.lower()}.online",
                        sensor_id=sid,
                        component_id=comp_id,
                        category=ComponentCategory.BATTERY_POWER,
                        raw_label=f"{pname}/online",
                        display_label=f"AC Mains ({pname}) Connected",
                        raw_value=online_v,
                        value=is_online,
                        unit="bool",
                        measurement_kind=MeasurementKind.DIRECT,
                        quality=QualityStatus.VALIDATED,
                        timestamp_utc=now_iso,
                        source="power_supply",
                        source_path=f"{psy}/online",
                        collector_name=self.name,
                        poll_interval_ms=self.poll_interval_ms,
                    )
                )
                ac_adapters.append({"name": pname, "online": is_online, "path": os.path.realpath(psy)})

            elif ptype == "USB":
                online_v, _ = read_sysfs_int(f"{psy}/online")
                status_s, _ = read_sysfs_str(f"{psy}/status")
                v_now_uv, _ = read_sysfs_int(f"{psy}/voltage_now")
                i_now_ua, _ = read_sysfs_int(f"{psy}/current_now")
                usb_type, _ = read_sysfs_str(f"{psy}/usb_type")
                comp_id = f"power-usbpd-{pname.lower()}"
                comps.append(
                    ComponentDescriptor(
                        component_id=comp_id,
                        category=ComponentCategory.BATTERY_POWER,
                        name=f"USB Type-C PD Port ({pname})",
                        device_path=os.path.realpath(psy),
                        discovered_at_utc=now_iso,
                        updated_at_utc=now_iso,
                        metadata={"usb_type": usb_type, "online": online_v == 1},
                    )
                )
                usb_pd_sources.append(
                    {
                        "name": pname,
                        "online": online_v == 1,
                        "status": status_s,
                        "voltage_v": round(v_now_uv / 1e6, 3) if v_now_uv is not None else None,
                        "current_a": round(i_now_ua / 1e6, 3) if i_now_ua is not None else None,
                        "usb_type": usb_type,
                    }
                )

            elif ptype == "Battery":
                slug = pname.lower()
                comp_id = f"battery-{slug}"
                status_s, _ = read_sysfs_str(f"{psy}/status")
                health_s, _ = read_sysfs_str(f"{psy}/health")
                tech_s, _ = read_sysfs_str(f"{psy}/technology")
                mfg_s, _ = read_sysfs_str(f"{psy}/manufacturer")
                model_s, _ = read_sysfs_str(f"{psy}/model_name")
                serial_s, _ = read_sysfs_str(f"{psy}/serial_number")
                yr, _ = read_sysfs_int(f"{psy}/manufacture_year")
                mo, _ = read_sysfs_int(f"{psy}/manufacture_month")
                dy, _ = read_sysfs_int(f"{psy}/manufacture_day")
                mfg_date = f"{yr:04d}-{mo:02d}-{dy:02d}" if (yr and mo and dy) else None

                cap_pct, _ = read_sysfs_int(f"{psy}/capacity")
                cap_lvl, _ = read_sysfs_str(f"{psy}/capacity_level")
                cycles, _ = read_sysfs_int(f"{psy}/cycle_count")
                v_now_uv, _ = read_sysfs_int(f"{psy}/voltage_now")
                v_des_uv, _ = read_sysfs_int(f"{psy}/voltage_min_design")
                i_now_ua, _ = read_sysfs_int(f"{psy}/current_now")
                p_now_uw, _ = read_sysfs_int(f"{psy}/power_now")

                chg_now_uah, _ = read_sysfs_int(f"{psy}/charge_now")
                chg_full_uah, _ = read_sysfs_int(f"{psy}/charge_full")
                chg_des_uah, _ = read_sysfs_int(f"{psy}/charge_full_design")

                en_now_uwh, _ = read_sysfs_int(f"{psy}/energy_now")
                en_full_uwh, _ = read_sysfs_int(f"{psy}/energy_full")
                en_des_uwh, _ = read_sysfs_int(f"{psy}/energy_full_design")

                temp_tenths, _ = read_sysfs_int(f"{psy}/temp")
                temp_c = round(temp_tenths / 10.0, 2) if temp_tenths is not None else None

                v_now_v = round(v_now_uv / 1e6, 3) if v_now_uv is not None else None
                v_des_v = round(v_des_uv / 1e6, 3) if v_des_uv is not None else None
                i_now_a = round(i_now_ua / 1e6, 4) if i_now_ua is not None else None

                # Power rate: direct power_now if kernel exposes µW, else derived V * I
                direct_power_w = round(p_now_uw / 1e6, 2) if p_now_uw is not None else None
                derived_power_w = (
                    round(v_now_v * i_now_a, 3)
                    if (direct_power_w is None and v_now_v is not None and i_now_a is not None)
                    else None
                )

                # Derived Battery Capacity Health Formula (Section 12!)
                # Battery Health = (Full Charge Capacity / Design Capacity) * 100
                derived_health_pct: Optional[float] = None
                health_basis: Optional[str] = None
                if en_full_uwh and en_des_uwh and en_des_uwh > 0:
                    derived_health_pct = round((en_full_uwh / en_des_uwh) * 100.0, 2)
                    health_basis = "energy_full / energy_full_design"
                elif chg_full_uah and chg_des_uah and chg_des_uah > 0:
                    derived_health_pct = round((chg_full_uah / chg_des_uah) * 100.0, 2)
                    health_basis = "charge_full / charge_full_design"

                # Estimated Wh capacity when BMS reports charge (µAh) + design voltage (µV)
                est_design_wh = (
                    round((en_des_uwh / 1e6), 2)
                    if en_des_uwh
                    else (
                        round((chg_des_uah / 1e6) * v_des_v, 2)
                        if (chg_des_uah and v_des_v)
                        else None
                    )
                )
                est_full_wh = (
                    round((en_full_uwh / 1e6), 2)
                    if en_full_uwh
                    else (
                        round((chg_full_uah / 1e6) * v_des_v, 2)
                        if (chg_full_uah and v_des_v)
                        else None
                    )
                )
                est_now_wh = (
                    round((en_now_uwh / 1e6), 2)
                    if en_now_uwh
                    else (
                        round((chg_now_uah / 1e6) * (v_des_v or v_now_v or 11.4), 2)
                        if chg_now_uah
                        else None
                    )
                )

                # Estimate time remaining ONLY when actively charging or discharging with real current (> 50 mA)
                time_remaining_hours: Optional[float] = None
                if status_s == "Discharging" and i_now_ua and i_now_ua > 50_000 and chg_now_uah:
                    time_remaining_hours = round(chg_now_uah / i_now_ua, 2)
                elif (
                    status_s == "Charging"
                    and i_now_ua
                    and i_now_ua > 50_000
                    and chg_full_uah
                    and chg_now_uah is not None
                    and chg_full_uah > chg_now_uah
                ):
                    time_remaining_hours = round((chg_full_uah - chg_now_uah) / i_now_ua, 2)

                # Detect Dell/BYD BMS cycle_count=0 unverified quirk
                cycles_unverified = (
                    cycles == 0
                    and derived_health_pct is not None
                    and derived_health_pct < 90.0
                )

                comps.append(
                    ComponentDescriptor(
                        component_id=comp_id,
                        category=ComponentCategory.BATTERY_POWER,
                        name=f"{mfg_s or ''} {model_s or pname} Battery".strip(),
                        vendor=mfg_s,
                        model=model_s,
                        device_path=os.path.realpath(psy),
                        hardware_ids={"serial": serial_s or "", "manufacture_date": mfg_date or ""},
                        discovered_at_utc=now_iso,
                        updated_at_utc=now_iso,
                        metadata={
                            "technology": tech_s,
                            "manufacture_date": mfg_date,
                            "voltage_min_design_v": v_des_v,
                            "estimated_design_wh": est_design_wh,
                            "estimated_full_wh": est_full_wh,
                        },
                    )
                )

                def emit_bat(
                    m_suffix: str,
                    chan: str,
                    r_lbl: str,
                    d_lbl: str,
                    val: Any,
                    unit: str,
                    raw_val: Any = None,
                    kind: MeasurementKind = MeasurementKind.DIRECT,
                    qual: QualityStatus = QualityStatus.VALIDATED,
                    dup_grp: Optional[str] = None,
                    notes: Optional[str] = None,
                ) -> None:
                    sid, _ = build_stable_sensor_id("power_supply", psy, pname, chan)
                    readings.append(
                        MetricReading(
                            metric_id=f"battery.{slug}.{m_suffix}",
                            sensor_id=sid,
                            component_id=comp_id,
                            category=ComponentCategory.BATTERY_POWER,
                            raw_label=r_lbl,
                            display_label=d_lbl,
                            chip_name=model_s or pname,
                            raw_value=raw_val if raw_val is not None else val,
                            value=val,
                            unit=unit,
                            measurement_kind=kind,
                            quality=qual,
                            timestamp_utc=now_iso,
                            source="power_supply",
                            source_path=f"{psy}/{chan}",
                            collector_name=self.name,
                            poll_interval_ms=self.poll_interval_ms,
                            duplicate_group_id=dup_grp,
                            is_primary_in_group=True,
                            notes=notes,
                        )
                    )

                emit_bat("percentage", "capacity", "POWER_SUPPLY_CAPACITY", f"Battery ({pname}) Charge Percentage", cap_pct, "%")
                emit_bat("status", "status", "POWER_SUPPLY_STATUS", f"Battery ({pname}) Charging State", status_s, "state")
                emit_bat("voltage_v", "voltage_now", "POWER_SUPPLY_VOLTAGE_NOW", f"Battery ({pname}) Terminal Voltage", v_now_v, "V", raw_val=v_now_uv)
                emit_bat("current_a", "current_now", "POWER_SUPPLY_CURRENT_NOW", f"Battery ({pname}) Current", i_now_a, "A", raw_val=i_now_ua)
                if direct_power_w is not None:
                    emit_bat("power_rate_w", "power_now", "POWER_SUPPLY_POWER_NOW", f"Battery ({pname}) Charge/Discharge Rate", direct_power_w, "W", raw_val=p_now_uw)
                elif derived_power_w is not None:
                    emit_bat("power_rate_w", "derived_v_times_i", "voltage_now * current_now", f"Battery ({pname}) Derived Power Rate (V * I)", derived_power_w, "W", kind=MeasurementKind.DERIVED, qual=QualityStatus.DERIVED)

                if chg_now_uah is not None:
                    emit_bat("charge_now_ah", "charge_now", "POWER_SUPPLY_CHARGE_NOW", f"Battery ({pname}) Remaining Charge", round(chg_now_uah / 1e6, 3), "Ah", raw_val=chg_now_uah)
                if chg_full_uah is not None:
                    emit_bat("charge_full_ah", "charge_full", "POWER_SUPPLY_CHARGE_FULL", f"Battery ({pname}) Last Full Charge Capacity", round(chg_full_uah / 1e6, 3), "Ah", raw_val=chg_full_uah)
                if chg_des_uah is not None:
                    emit_bat("charge_design_ah", "charge_full_design", "POWER_SUPPLY_CHARGE_FULL_DESIGN", f"Battery ({pname}) Factory Design Capacity", round(chg_des_uah / 1e6, 3), "Ah", raw_val=chg_des_uah, kind=MeasurementKind.STATIC)

                if temp_c is not None:
                    emit_bat("temperature", "temp", "POWER_SUPPLY_TEMP", f"Battery ({pname}) Pack Temperature", temp_c, "C", raw_val=temp_tenths, dup_grp="dup:battery.bat0.temp")

                if derived_health_pct is not None:
                    emit_bat(
                        "derived_health_pct",
                        "derived_battery_health",
                        health_basis or "full / design * 100",
                        f"Battery ({pname}) Derived Capacity Health Estimate",
                        derived_health_pct,
                        "%",
                        kind=MeasurementKind.DERIVED,
                        qual=QualityStatus.ESTIMATED,
                        notes=f"Derived estimate: ({health_basis}) * 100.",
                    )

                emit_bat(
                    "cycle_count",
                    "cycle_count",
                    "POWER_SUPPLY_CYCLE_COUNT",
                    f"Battery ({pname}) Firmware Reported Cycle Count",
                    None if cycles_unverified else cycles,
                    "cycles",
                    raw_val=cycles,
                    kind=MeasurementKind.CUMULATIVE,
                    qual=QualityStatus.UNVERIFIED if cycles_unverified else QualityStatus.VALIDATED,
                    notes=(
                        f"Dell/BYD BMS reports raw cycle_count=0 despite {mfg_date} manufacture date and {derived_health_pct}% full-charge capacity; treated as unreported by firmware rather than claiming 0 cycles."
                        if cycles_unverified
                        else None
                    ),
                )

                batteries.append(
                    {
                        "name": pname,
                        "manufacturer": mfg_s,
                        "model_name": model_s,
                        "serial_number": serial_s,
                        "technology": tech_s,
                        "manufacture_date": mfg_date,
                        "status": status_s,
                        "kernel_health_label": health_s,
                        "capacity_pct": cap_pct,
                        "capacity_level": cap_lvl,
                        "voltage_now_v": v_now_v,
                        "voltage_min_design_v": v_des_v,
                        "current_now_a": i_now_a,
                        "power_rate_w": direct_power_w if direct_power_w is not None else derived_power_w,
                        "power_rate_kind": "direct" if direct_power_w is not None else "derived",
                        "charge_now_ah": round(chg_now_uah / 1e6, 3) if chg_now_uah is not None else None,
                        "charge_full_ah": round(chg_full_uah / 1e6, 3) if chg_full_uah is not None else None,
                        "charge_design_ah": round(chg_des_uah / 1e6, 3) if chg_des_uah is not None else None,
                        "estimated_now_wh": est_now_wh,
                        "estimated_full_wh": est_full_wh,
                        "estimated_design_wh": est_design_wh,
                        "temperature_c": temp_c,
                        "derived_health_pct": derived_health_pct,
                        "derived_health_formula": f"({chg_full_uah} uAh / {chg_des_uah} uAh) * 100" if chg_full_uah and chg_des_uah else None,
                        "raw_cycle_count": cycles,
                        "cycle_count_verified": not cycles_unverified,
                        "time_remaining_hours": time_remaining_hours,
                    }
                )

        # Cross-reference subsystem power domains WITHOUT fabricating whole-system total power!
        cpu_pkg_m = self._registry.get_metric("cpu.power.package_avg_w")
        psys_m = self._registry.get_metric("cpu.rapl.intel_rapl_1.avg_power_w")
        gpu_pwr_m = self._registry.get_metric("nvidia.power.draw_w")

        # Authoritative whole-system power only exists if RAPL psys is accessible OR laptop is running solely on battery discharge
        whole_system_w: Optional[float] = None
        whole_system_source: Optional[str] = None
        if psys_m and isinstance(psys_m.value, (int, float)):
            whole_system_w = float(psys_m.value)
            whole_system_source = "Intel RAPL psys platform domain"
        elif any_ac_online is False and batteries and batteries[0].get("status") == "Discharging":
            whole_system_w = batteries[0].get("power_rate_w")
            whole_system_source = "BAT0 discharge rate (AC disconnected)"

        self._registry.set_subsystem_payload(
            "battery_power",
            {
                "timestamp_utc": now_iso,
                "ac_online": any_ac_online,
                "ac_adapters": ac_adapters,
                "batteries": batteries,
                "usb_pd_sources": usb_pd_sources,
                "power_domains": {
                    "cpu_package_rapl_w": cpu_pkg_m.value if cpu_pkg_m else None,
                    "cpu_package_status": cpu_pkg_m.availability_status.value if cpu_pkg_m else "unknown",
                    "nvidia_gpu_board_w": gpu_pwr_m.value if gpu_pwr_m else None,
                    "battery_rate_w": batteries[0].get("power_rate_w") if batteries else None,
                    "authoritative_whole_system_w": whole_system_w,
                    "authoritative_whole_system_source": whole_system_source,
                    "whole_system_note": (
                        "Whole-system power is intentionally NOT estimated by summing CPU + GPU power "
                        "(which omits display backlight, VRM losses, DDR5, NVMe, Wi-Fi, fans, and chipset). "
                        "Total system power is displayed only when an authoritative whole-system measurement "
                        "(battery discharge on DC or accessible RAPL psys) is available."
                    ),
                },
            },
        )

        return comps, readings
