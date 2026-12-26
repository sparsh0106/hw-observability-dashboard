# Phase 0: Live Hardware Discovery & Telemetry Coverage Report

**Target System:** Dell Inc. Dell G15 5520 (Board `0D42DN` Rev `A01`, SKU `0B56`)
**BIOS / EC Firmware:** BIOS `1.44.0` (`08/26/2026`), EC Firmware `1.32`, SMBIOS `3.4`
**Operating System:** Ubuntu 26.04.1 LTS (Resolute Raccoon)
**Kernel:** `7.0.0-56-generic` (`x86_64`, `PREEMPT_DYNAMIC`)
**Inspection User Context:** `uid=1000(sparsh)` — Groups: `sparsh`, `adm(4)`, `dialout(20)`, `cdrom(24)`, `sudo(27)`, `dip(30)`, `video(44)`, `plugdev(46)`, `input(107)`, `lpadmin(122)`, `lxd(135)`, `sambashare(136)`
**Reference Inventory Inspected:** `/home/sparsh/explain.txt` (`hwinfo --all`, 9,914 lines)

---

## 1. Executive Coverage Summary

| Subsystem | Primary Live Interfaces | Unprivileged Access | Verified Hardware & Key Findings |
|---|---|---|---|
| **CPU (i7-12650H)** | `/proc/stat`, `/sys/devices/system/cpu/*`, `/sys/devices/cpu_core`, `/sys/devices/cpu_atom`, `hwmon(coretemp)`, `thermal_throttle` | **Full** (except RAPL `energy_uj` `0400`) | 6 P-cores (`cpu0..11`, `core_id` `0,4,8,12,16,20`, up to 4.6–4.7 GHz) + 4 E-cores (`cpu12..15`, `core_id` `28..31`, up to 3.5 GHz). Package + all 10 physical core DTS temperatures readable. RAPL power limits (`PL1/PL2/PL4`) readable; `energy_uj` requires read permission (`0400 root:root`). |
| **NVIDIA dGPU (RTX 3060 Laptop)** | Persistent `pynvml` (`595.112.07`, `nvidia-595-open`), `nvidia-smi` fallback | **Full** | GA106M (`10de:2560`, Subsys `1028:0b56`, 6.00 GiB VRAM, 8.00 GiB BAR1). Compute/MemBus/Enc/Dec util, GPU temp (`102°C` slowdown / `105°C` max), Power (`115W` enforced, `140W` max), Cumulative Energy (`mJ`), Clocks, P-State, Throttle Bitmask, PCIe Gen/Width & TX/RX throughput, Process VRAM. NVML `fan_speed`, `ecc_mode`, `mem_temp` verified `NotSupported` (GPU fan is Dell EC-controlled!). |
| **Intel iGPU (UHD Graphics)** | `/sys/class/drm/card2/gt/gt0/*`, `/proc/<pid>/fdinfo/*` (`drm-driver: i915`) | **Full** (user DRM clients + GT sysfs) | Alder Lake-P GT1 (`8086:46a3`), actively bound to `i915` (`xe` is loaded in `/proc/modules` but **unbound**). GT clocks (`100–1400 MHz`), RC6 residency (`ms`), 9 throttle reason flags, and per-client `rcs0`/`bcs0`/`vcs0`/`vecs0` ns counters + shared/stolen system memory via `fdinfo`. `intel_gpu_top` missing & PMU gated by `perf_event_paranoid=4`. |
| **System RAM (40 GiB DDR5)** | `/proc/meminfo`, `/proc/vmstat`, `/proc/pressure/memory`, `/sys/devices/system/memory/*`, `journalctl -k` (`e820`) | **Live: Full** / **SMBIOS Type 17: Root** | Exact byte reconciliation achieved across `42,949,672,960 B` (`40.000 GiB` physical modules) -> `42,815,455,232 B` (`39.875 GiB` sysfs blocks) -> `42,619,097,088 B` (`39.692 GiB` e820 usable) -> `40,381,542,400 B` (`37.608 GiB` / `40.382 GB` Linux `MemTotal`). Direct `/sys/firmware/dmi/tables` (`dmidecode`) requires root. |
| **NVMe SSD (Samsung 990 PRO 2TB)** | `org.freedesktop.UDisks2.NVMe.Controller` (D-Bus), `hwmon(nvme)`, `/sys/class/nvme/nvme0/*`, `/proc/diskstats`, `lsblk -J -b` | **Full via UDisks2 + sysfs** (`smartctl` raw `/dev/nvme0n1` requires `disk`/root) | Dynamic unprivileged D-Bus `SmartGetAttributes` provides **live** NVMe SMART counters (`total_data_read`, `total_data_written`, `avail_spare`, `percent_used`, `ctrl_busy_time`, `power_cycles`, `power_on_hours`, `unsafe_shutdowns`, `media_errors`, `temp_sensors`, `warning_temp_time`, `critical_temp_time`). `hwmon` provides live Composite, Sensor 1, and Sensor 2 temperatures in m°C. |
| **Thermals, Fans & Cooling** | `hwmon` (`coretemp`, `nvme`, `dell_smm`, `dell_ddv`, `alienware_wmi`, `BAT0`, `iwlwifi_1`), `/sys/class/thermal/*` | **Full** | Both laptop fans (`CPU Fan` & `GPU/Video Fan`) expose live RPM, target RPM (`dell_smm`), max RPM (`4300`/`4600` in `dell_smm`, `4800` in `alienware_wmi`), and raw PWM (`0..255` in `dell_smm`). 23 cooling devices and 11 ACPI thermal zones enumerated. |
| **Battery & Power** | `/sys/class/power_supply/{BAT0,AC,ucsi-source-psy-USBC000:001}` | **Full** | BYD `DELL M59JH29` Li-poly (`2022-09-04`). Design charge `7,394,000 µAh`, Full charge `3,269,000 µAh` -> Derived Battery Health `44.21%`. Firmware reports `CYCLE_COUNT=0` (flagged as unverified/unreported by BMS). USB-C PD source `ucsi` also monitored. |
| **Networking** | `/sys/class/net/*`, `/proc/net/dev`, `iw dev wlp0s20f3 link`, `ethtool enp59s0` | **Full** | Intel AX201 Wi-Fi 6 (`wlp0s20f3`, `iwlwifi`, 5 GHz 80 MHz VHT link, RSSI, RX/TX MCS bitrates + chip temperature `iwlwifi_1`), Realtek Killer E2600 (`enp59s0`, `r8169`), `docker0`, `tailscale0`, `veth*`. |
| **PCIe, USB, TB4 & Peripherals** | `/sys/bus/pci/devices/*`, `lspci -nnk`, `lsusb`, `/sys/bus/thunderbolt/*`, `/proc/asound/*`, `wpctl`, `video4linux` | **Full** | Live PCIe link speed/width (`GT/s`, `xN`) readable unprivileged in sysfs! Thunderbolt 4 Gen12 NHI (`0000:00:0d.2`), ALSA codecs (`Realtek ALC3204`, `Intel HDMI`, `NVIDIA GPU 9f HDMI/DP`), PipeWire sinks/sources, Microdia HD Webcam, Intel AX201 BT (`hci0`), USB hot-plug tracking via `pyudev`. |
| **Kernel & System Logs** | `journalctl -k` (`adm` group), `/proc/modules`, `modinfo`, `/sys/class/dmi/id/*` | **Full** (`sparsh` is in `adm` group) | Full unprivileged read access to kernel ring/journal events (thermal, ACPI, Wi-Fi, PCIe, memory map) and 5-state module binding verification. |

---

## 2. Verified Duplicate Sensor Groups & Correlation Rules

Because Linux exposes identical physical sensors across ACPI, WMI, SMM, and ISA drivers on the Dell G15 5520, the Sensor Registry preserves every raw source sensor individually while grouping verified duplicates under a single `duplicate_group_id` so they are never double-counted:

1. **CPU Package Digital Thermal Sensor (`dup:cpu.package.temp`)**
   - **Primary:** `coretemp` `temp1_input` (`Package id 0`, `100.0°C` max/crit)
   - **Duplicate:** `thermal_zone10` (`x86_pkg_temp`)
2. **Dell EC CPU Thermal Channel (`dup:dell.ec.cpu_temp`)**
   - **Exposures:** `dell_ddv` `temp1_input` (`CPU`), `alienware_wmi` `temp1_input` (`CPU`), `dell_smm` `temp1_input`, ACPI `thermal_zone7` (`TCPU`, +0.05°C Kelvin offset from `273.2 - 273.15`)
3. **Dell EC GPU/Video Thermal Channel (`dup:dell.ec.gpu_temp`)**
   - **Exposures:** `dell_ddv` `temp7_input` (`Video`), `alienware_wmi` `temp2_input` (`GPU`), `dell_smm` `temp7_input`, ACPI `thermal_zone6` (`TVGA`)
   - *Note:* Distinct from NVML on-die `NVML_TEMPERATURE_GPU`, though closely correlated within ~1°C.
4. **Dell EC Board/VRM/VRAM Thermal Channels (`dup:dell.ec.tcvr`, `tgvr`, `ambt`, `vram`)**
   - `dell_ddv` `temp2_input` (`Ambient`) == `dell_smm` `temp2_input` == ACPI `thermal_zone1` (`TCVR`)
   - `dell_ddv` `temp3_input` (`Ambient`) == `dell_smm` `temp3_input` == ACPI `thermal_zone2` (`TGVR`)
   - `dell_ddv` `temp4_input` (`Ambient`) == `dell_smm` `temp4_input` == ACPI `thermal_zone3` (`AMBT`)
   - `dell_ddv` `temp5_input` (`Ambient`) == `dell_smm` `temp5_input` == ACPI `thermal_zone4` (`VRAM`)
   - *Provenance Rule:* Raw `dell_smm` channels lack sysfs labels, and `dell_ddv` labels `temp2..5` generically as `Ambient`. We preserve raw labels verbatim and show the correlated ACPI zone codes (`TCVR`, `TGVR`, `AMBT`, `VRAM`) as cross-interface correlation metadata rather than fabricating unverified board labels.
5. **Battery Thermal Sensor (`dup:battery.bat0.temp`)**
   - **Primary:** `power_supply/BAT0/temp` (`25.2°C`, 0.1°C resolution) == `hwmon(BAT0)/temp1_input` (`25200 m°C`)
   - **Coarse EC Exposures (1°C integer resolution):** `dell_ddv` `temp6_input` (`Unknown`, `25.0°C`), `dell_smm` `temp6_input` (`25.0°C`), ACPI `thermal_zone5` (`BAT0`, `25.05°C`)
6. **Wi-Fi Chip Thermal Sensor (`dup:wifi.iwlwifi.temp`)**
   - **Primary:** `hwmon(iwlwifi_1)/temp1_input`
   - **Duplicate:** `thermal_zone9` (`iwlwifi_1` — virtual hwmon parent)
7. **Dell EC Fan 1 — CPU Fan (`dup:dell.ec.fan1`)**
   - **Exposures:** `alienware_wmi/fan1_input` (`CPU Fan`, `max=4800`), `dell_ddv/fan1_input` (`CPU Fan`), `dell_smm/fan1_input` (`max=4300`, `target=1900`, `pwm1`)
8. **Dell EC Fan 2 — GPU/Video Fan (`dup:dell.ec.fan2`)**
   - **Exposures:** `alienware_wmi/fan2_input` (`GPU Fan`, `max=4800`), `dell_ddv/fan2_input` (`Video Fan`), `dell_smm/fan2_input` (`max=4600`, `target=2200`, `pwm2`)

---

## 3. Firmware Sentinels, Discrepancies & Hardware Quirks Identified

1. **Invalid Thermal Threshold Sentinels (Must Filter, Never Plot as Limits):**
   - ACPI thermal zones `thermal_zone1..6,8..10` report passive trip points of `-274000 m°C` (`-274.0°C`, Linux `THERMAL_TEMP_INVALID`).
   - `hwmon(nvme)` reports `temp1_min = -273150 m°C` (`0 K`) and `temp2_max / temp3_max = 65261850 m°C` (`65535 K = 65,261.85°C`, NVMe `0xFFFF` unused threshold sentinel).
   - `hwmon(dell_ddv)` reports `temp*_min = 0` and `temp*_max = 0` (`0.0°C` unpopulated limits).
   - `hwmon(dell_smm)` `fan1_label` and `fan2_label` raise `OSError` (`ENODATA`) when read even though the files exist in sysfs.
2. **Byte-Exact Memory Reporting Reconciliation:**
   - **Installed Physical Modules (SMBIOS Reference):** `8 GiB + 32 GiB = 42,949,672,960 bytes` (`40.000 GiB` / `42.950 GB`).
   - **Sysfs Online Memory Blocks (`319 × 128 MiB`):** `42,815,455,232 bytes` (`39.875 GiB` / `42.815 GB`).
   - **BIOS-e820 Usable `System RAM` (`41,620,212 KiB`):** `42,619,097,088 bytes` (`39.692 GiB` / `42.619 GB`).
   - **Linux OS-Visible `MemTotal` (`free -b`):** `40,381,542,400 bytes` (`37.608 GiB` / `40.382 GB`), reflecting `~2.28 GiB` kernel/firmware/iGPU reservations.
   - **Earlier `hwinfo --all` (`explain.txt`):** `36 GB` — coarse heuristic rounding artifact in `hwinfo`.
   - **SMBIOS Type 16 Maximum Capacity (`32 GiB`):** Genuine Dell BIOS SMBIOS table inaccuracy (`32 GiB` declared max vs `40 GiB` physically installed and active).
3. **Kernel Module Loaded vs. Bound Discrepancy (`xe` vs `i915`):**
   - Both `i915` and `xe` kernel modules are **loaded** in `/proc/modules` on Ubuntu 26.04 Kernel 7.0, but PCI device `0000:00:02.0` is exclusively **bound** to `i915`.
4. **RTX 3060 PCIe x8 Root Port Topology:**
   - While GA106M silicon supports `PCIe Gen 4 x16` max capability, Dell G15 5520 routes `0000:01:00.0` to Intel CPU Root Port `0000:00:01.0` wired at `PCIe Gen 4 x8` (`max_link_width = 8` on `00:01.0`), dynamically scaling to `Gen 1 (2.5 GT/s) x8` in P8 idle power save.
5. **Dell Fan Max RPM Discrepancy (`dell_smm` vs `alienware_wmi`):**
   - `dell_smm` reports `fan1_max=4300, fan2_max=4600`, whereas `alienware_wmi` reports `fan1_max=4800, fan2_max=4800` (and Dell G-shift boost can exceed nominal RPM). Therefore, raw RPM and raw PWM (`0..255`) are displayed directly, and any derived percentage explicitly cites which `fan_max` denominator was used without equating PWM duty (`pwm/255`) to tachometer RPM percentage.

---

## 4. Permission Boundaries & Least-Privilege Strategy

The backend runs strictly as unprivileged user `sparsh` bound to `127.0.0.1:8000`. Only three hardware interfaces encounter Linux kernel permission gates when running unprivileged:

| Restricted Interface | Affected Telemetry | Unprivileged Fallback / Coverage | Optional Narrow Read-Only Remediation |
|---|---|---|---|
| `/sys/class/powercap/*/energy_uj` (`0400 root:root`, PLATYPUS mitigation) | Live RAPL cumulative energy (`µJ`) & derived average CPU/Core/Uncore/Psys power (`W`) | RAPL domains, max ranges, and PL1/PL2/PL4 power limits (`90W/115W/215W/332W`) ARE readable unprivileged; energy sensors marked `inaccessible` / `permission_denied` | Udev rule granting `0444` (or `root:adm 0440`) on `/sys/class/powercap/*/energy_uj` or optional read-only helper |
| `/dev/nvme0n1` (`0660 root:disk`) via `smartctl -j -a` | Direct `smartctl` host read/write command counts & full self-test log history | **Live NVMe SMART attributes collected unprivileged** via `org.freedesktop.UDisks2.NVMe.Controller` D-Bus + `hwmon(nvme)` + `/sys/class/nvme/nvme0` | Optional read-only helper allowlisting `smartctl -j -a -n standby /dev/nvme[0-9]n[0-9]` |
| `/sys/firmware/dmi/tables/*` (`0400 root:root`) via `dmidecode --type memory` | Live SMBIOS Type 16/17 DIMM SPD strings | BIOS/board/EC versions read unprivileged via `/sys/class/dmi/id/*`; memory map via `e820` + `sysfs` + `/proc/meminfo`; DIMM reference inventory clearly tagged `static` (`quality: provisional` until live SMBIOS helper verifies) | Optional read-only helper allowlisting `dmidecode --type memory` |
| `perf_event_open` (`kernel.perf_event_paranoid = 4`) | Kernel PMU `intel_gpu_top` & hardware IMC memory-bandwidth counters | Intel iGPU engine busyness (`rcs0`, `bcs0`, `vcs0`, `vecs0`) & shared memory read unprivileged via `/proc/<pid>/fdinfo` + GT `rc6_residency_ms`; IMC bandwidth marked `inaccessible` (`perf_event_paranoid=4`) | Documented sysctl `kernel.perf_event_paranoid<=2` (never modified by dashboard) |
