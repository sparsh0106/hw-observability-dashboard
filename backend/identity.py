"""Stable sensor identity, sysfs path canonicalization, sentinel filtering, and privacy masking."""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Any, Optional, Tuple


_PCI_ADDR_RE = re.compile(r"([0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7])")
_WMI_GUID_RE = re.compile(
    r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
)
_HWMON_INDEX_RE = re.compile(r"/hwmon/hwmon\d+|/hwmon\d+")
_THERMAL_INDEX_RE = re.compile(r"/thermal_zone\d+")
_NVME_CTRL_RE = re.compile(r"/nvme/nvme\d+")
_DRM_CARD_RE = re.compile(r"/drm/card\d+")
_SAFE_SLUG_RE = re.compile(r"[^a-zA-Z0-9_.:-]+")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def slugify(text: str) -> str:
    cleaned = _SAFE_SLUG_RE.sub("_", text.strip())
    return cleaned.strip("_") or "unnamed"


def canonicalize_hardware_anchor(sysfs_path: str) -> Tuple[str, bool]:
    """
    Resolve a sysfs path to a reboot-stable hardware anchor without volatile hwmonN/cardN indexes.
    Returns (anchor, is_provisional).
    """
    try:
        real = os.path.realpath(sysfs_path)
    except OSError:
        real = sysfs_path

    # 1. WMI GUID device (e.g., dell_smm, dell_ddv, alienware_wmi)
    wmi_matches = _WMI_GUID_RE.findall(real)
    if wmi_matches:
        return f"wmi:{wmi_matches[-1].upper()}", False

    # 2. PCI device address (take leaf PCI BDF)
    pci_matches = _PCI_ADDR_RE.findall(real)
    if pci_matches:
        leaf_bdf = pci_matches[-1].lower()
        # Preserve sub-function context (e.g. nvme, drm, net) without volatile index
        tail = real.split(pci_matches[-1])[-1]
        tail = _HWMON_INDEX_RE.sub("", tail)
        tail = _NVME_CTRL_RE.sub("/nvme", tail)
        tail = _DRM_CARD_RE.sub("/drm", tail)
        tail_slug = slugify(tail.strip("/")) if tail.strip("/") else "dev"
        return f"pci:{leaf_bdf}:{tail_slug}", False

    # 3. Platform / ACPI power_supply / ISA coretemp devices
    if "/power_supply/" in real:
        psy_name = real.split("/power_supply/")[1].split("/")[0]
        return f"psy:{slugify(psy_name)}", False

    if "/platform/" in real:
        plat_part = real.split("/platform/")[1]
        plat_dev = plat_part.split("/")[0]
        return f"platform:{slugify(plat_dev)}", False

    # 4. Virtual thermal zones -> anchor by zone type if readable
    if "/virtual/thermal/thermal_zone" in real:
        m = re.search(r"(/sys/devices/virtual/thermal/thermal_zone\d+)", real)
        if m:
            tz_dir = m.group(1)
            type_file = os.path.join(tz_dir, "type")
            if os.path.exists(type_file):
                try:
                    tz_type = open(type_file, "r", encoding="utf-8").read().strip()
                    if tz_type:
                        return f"thermal_type:{slugify(tz_type)}", False
                except OSError:
                    pass
        return f"virtual:{slugify(_HWMON_INDEX_RE.sub('', real))}", True

    stripped = _HWMON_INDEX_RE.sub("", real)
    stripped = _THERMAL_INDEX_RE.sub("/thermal_zone", stripped)
    return f"path:{slugify(stripped)}", True


def build_stable_sensor_id(
    interface: str,
    sysfs_or_dev_path: str,
    chip_or_driver: str,
    channel_key: str,
    explicit_hw_id: Optional[str] = None,
) -> Tuple[str, bool]:
    """
    Construct a reboot-stable unique sensor ID.
    Never embeds volatile `hwmon0`, `hwmon1`, etc.
    Returns (sensor_id, is_provisional).
    """
    if explicit_hw_id:
        anchor = slugify(explicit_hw_id)
        provisional = False
    else:
        anchor, provisional = canonicalize_hardware_anchor(sysfs_or_dev_path)

    chip_slug = slugify(chip_or_driver or "generic")
    chan_slug = slugify(channel_key)
    return f"{slugify(interface)}::{anchor}::{chip_slug}::{chan_slug}", provisional


def filter_valid_temp_threshold_celsius(
    val_c: Optional[float],
    min_sibling_c: Optional[float] = None,
    max_sibling_c: Optional[float] = None,
) -> Optional[float]:
    """
    Reject firmware/kernel sentinel temperature thresholds discovered on Dell G15 5520:
    - <= -200.0 C (e.g., ACPI -274.0 C THERMAL_TEMP_INVALID, NVMe -273.15 C 0 Kelvin)
    - >= 500.0 C  (e.g., NVMe 65261.85 C 0xFFFF Kelvin)
    - 0.0 C when both min and max are reported as 0.0 C (e.g., dell_ddv unpopulated limits)
    """
    if val_c is None:
        return None
    if val_c <= -200.0 or val_c >= 500.0:
        return None
    if val_c == 0.0 and (min_sibling_c == 0.0 and max_sibling_c == 0.0):
        return None
    return round(val_c, 2)


def mask_sensitive_string(val: Optional[str]) -> Optional[str]:
    """Mask serial numbers, UUIDs, and hardware MAC/BSSID identifiers for privacy-safe exports."""
    if not val:
        return val
    s = val.strip()
    # MAC / BSSID pattern xx:xx:xx:xx:xx:xx
    if re.fullmatch(r"([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", s):
        parts = s.split(":")
        return f"{parts[0]}:{parts[1]}:**:**:**:{parts[5]}"
    if s.startswith("GPU-") and len(s) > 12:
        return f"{s[:8]}-****-****-****-{s[-4:]}"
    if len(s) <= 4:
        return "****"
    if len(s) <= 8:
        return s[:2] + "*" * (len(s) - 3) + s[-1:]
    return s[:4] + "*" * (len(s) - 7) + s[-3:]


_SENSITIVE_KEY_PATTERNS = (
    "serial",
    "uuid",
    "subsysnqn",
    "mac_address",
    "perm_mac",
    "bssid",
    "product_uuid",
)

_EMBEDDED_GPU_UUID_RE = re.compile(r"GPU-[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_EMBEDDED_MAC_RE = re.compile(r"\b([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}\b")
_UDISKS_DRIVE_SERIAL_RE = re.compile(r"(/org/freedesktop/UDisks2/drives/[A-Za-z0-9_]+_)([A-Za-z0-9]{8,})")


def _collect_known_serials(obj: Any, acc: set[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            kl = str(k).lower()
            if isinstance(v, str) and len(v.strip()) >= 5 and "serial" in kl:
                acc.add(v.strip())
            else:
                _collect_known_serials(v, acc)
    elif isinstance(obj, list):
        for item in obj:
            _collect_known_serials(item, acc)


def _scrub_string(val: str, known_serials: set[str]) -> str:
    out = val
    for ser in known_serials:
        if ser in out:
            out = out.replace(ser, mask_sensitive_string(ser) or "****")
    out = _EMBEDDED_GPU_UUID_RE.sub(lambda m: mask_sensitive_string(m.group(0)) or "GPU-****", out)
    out = _EMBEDDED_MAC_RE.sub(lambda m: mask_sensitive_string(m.group(0)) or "**:**:**", out)
    out = _UDISKS_DRIVE_SERIAL_RE.sub(
        lambda m: m.group(1) + (mask_sensitive_string(m.group(2)) or "****"), out
    )
    return out


def mask_sensitive_data(obj: Any, _known_serials: Optional[set[str]] = None) -> Any:
    """Recursively mask serial numbers, NQNs, UUIDs, UDisks paths, and MACs in exported payloads."""
    if _known_serials is None:
        _known_serials = set()
        _collect_known_serials(obj, _known_serials)

    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            kl = str(k).lower()
            if isinstance(v, str):
                if any(p in kl for p in _SENSITIVE_KEY_PATTERNS):
                    if "nqn." in v and ":" in v:
                        prefix, tail = v.rsplit(":", 1)
                        out[k] = f"{prefix}:{mask_sensitive_string(tail)}"
                    else:
                        out[k] = mask_sensitive_string(v)
                else:
                    out[k] = _scrub_string(v, _known_serials)
            else:
                out[k] = mask_sensitive_data(v, _known_serials)
        return out
    if isinstance(obj, list):
        return [mask_sensitive_data(item, _known_serials) for item in obj]
    if isinstance(obj, str):
        return _scrub_string(obj, _known_serials)
    return obj
