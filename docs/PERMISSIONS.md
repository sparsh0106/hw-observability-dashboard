# Least-Privilege Security & Permissions Architecture

## 1. Security Model

This platform is an **observability** tool, never a hardware-control tool:
- Runs entirely as an unprivileged user (`uid=1000`, `sparsh`).
- Binds exclusively to `127.0.0.1:8000` (enforced by Pydantic `ServerConfig.enforce_loopback_only`, rejecting `0.0.0.0` or external interfaces).
- Never requests unrestricted passwordless `sudo`.
- Never executes shell strings (`shell=True` is prohibited; all external inspections use explicit `argv` lists with bounded timeouts and output byte caps).
- Masks drive serials (`S7HE********876V`), battery serials, GPU UUIDs, UDisks serial object paths, and MAC/BSSID addresses in snapshot exports by default.

## 2. Unprivileged Capabilities Already Active on This Machine

Because user `sparsh` belongs to groups `adm`, `video`, `input`, and `plugdev`, **over 92% of hardware sensors work completely unprivileged**:
- All CPU utilization, hybrid topology (`cpu_core`/`cpu_atom`), `cpufreq`, `coretemp` DTS temperatures, thermal throttle counters, and RAPL PL1/PL2/PL4 power limit registers.
- Full persistent `pynvml` telemetry for the NVIDIA GeForce RTX 3060 Laptop GPU.
- Intel UHD iGPU (`i915`) GT clocks, RC6 residency, throttle flags, and `/proc/<pid>/fdinfo` engine busyness & shared system memory for user processes.
- Live Samsung 990 PRO 2TB NVMe SMART attributes via `org.freedesktop.UDisks2.NVMe.Controller` system D-Bus + `hwmon(nvme)` 1s temperatures + `/proc/diskstats` + `lsblk`.
- All Dell EC cooling fan tachometers, target RPMs, raw PWM duty registers, and thermal channels (`dell_smm`, `dell_ddv`, `alienware_wmi`, ACPI thermal zones).
- Battery (`BAT0`), AC adapter, USB-C PD (`ucsi`), Network (`iw` Wi-Fi 6 RF + sysfs counters), PCIe live link speeds/widths, USB, Thunderbolt 4, ALSA codecs, PipeWire endpoints, and `journalctl -k` kernel hardware logs (via `adm` group).

## 3. Specific Linux Kernel Permission Boundaries & Narrow Remediations

When running unprivileged, the dashboard detects and clearly flags four Linux kernel security gates in **Sensor Discovery** and **Collector & Application Health**:

### A. Intel RAPL Energy Counters (`/sys/class/powercap/intel-rapl*/energy_uj`)
- **Why Restricted:** Since Linux 5.10 (CVE-2020-8694 PLATYPUS side-channel mitigation), `energy_uj` defaults to `0400 root:root`.
- **Affected Sensors:** `cpu.power.package_avg_w` and `core`/`uncore`/`psys` derived RAPL power.
- **Optional Read-Only Udev Rule (No root backend required!):**
  Create `/etc/udev/rules.d/99-rapl-adm-readonly.rules`:
  ```udev
  SUBSYSTEM=="powercap", KERNEL=="intel-rapl*", RUN+="/bin/chgrp -R adm /sys/class/powercap/%k", RUN+="/bin/chmod -R g+r /sys/class/powercap/%k"
  ```
  Or for the current boot session only:
  ```bash
  sudo chgrp adm /sys/devices/virtual/powercap/intel-rapl*/*/energy_uj /sys/devices/virtual/powercap/intel-rapl*/*/*/energy_uj
  sudo chmod 0440 /sys/devices/virtual/powercap/intel-rapl*/*/energy_uj /sys/devices/virtual/powercap/intel-rapl*/*/*/energy_uj
  ```
  The CPU collector automatically detects read access on the very next 1-second tick without restarting!

### B. Direct `smartctl` Raw NVMe Admin Device Access (`/dev/nvme0n1`)
- **Why Restricted:** `/dev/nvme0n1` is `0660 root:disk` and NVMe admin ioctl passthrough requires `CAP_SYS_RAWIO`.
- **Unprivileged Coverage:** Live NVMe SMART attributes are **already collected unprivileged** via `UDisks2` D-Bus! Direct `smartctl` is only needed if you want `host_read_commands`, `host_write_commands`, or the full historical self-test table via `scripts/privileged_helper.py --action smartctl_nvme0n1`.

### C. Live Raw SMBIOS Firmware Table (`/sys/firmware/dmi/tables/DMI`)
- **Why Restricted:** Raw DMI tables are `0400 root:root`.
- **Unprivileged Coverage:** BIOS/Board/EC versions are read live from `/sys/class/dmi/id/*`, and physical RAM reservations are reconciled live from `sysfs` memory blocks + kernel `e820` boot logs + `/proc/meminfo`. Static DIMM A/B part numbers can be re-verified at any time via `sudo ./scripts/privileged_helper.py --action dmidecode_memory`.

### D. Hardware PMU Counters (`kernel.perf_event_paranoid = 4`)
- **Why Restricted:** Ubuntu sets `kernel.perf_event_paranoid = 4`, restricting unprivileged `perf_event_open` (`intel_gpu_top` global PMU and `uncore_imc` DDR5 memory bandwidth counters).
- **Unprivileged Coverage:** Intel iGPU engine busyness is monitored unprivileged via `/proc/<pid>/fdinfo` + `rc6_residency_ms`. IMC memory bandwidth is honestly reported as `inaccessible` (`permission_denied`) rather than fabricating an estimate.
