# Hardware Compatibility, Collector Status & Live Validation Report

**Machine Validated:** Dell Inc. Dell G15 5520 (`0D42DN` Rev `A01`, BIOS `1.44.0`, EC `1.32`)
**OS / Kernel:** Ubuntu 26.04.1 LTS (Resolute Raccoon), Linux `7.0.0-56-generic` (`x86_64`)
**Validation URL & Binding:** `http://127.0.0.1:8000` (`LISTEN 127.0.0.1:8000`, verified via `ss -tlnp`)

---

## 1. Sensor Coverage Summary Achieved (Unprivileged Mode)

| Metric Category | Discovered Sensors | Monitored OK | Unsupported | Not Exposed | Permission-Restricted | Failing |
|---|---:|---:|---:|---:|---:|---:|
| **Total Across Machine** | **308** | **291 (94.5%)** | **5** | **2** | **10** | **0** |
| CPU (`i7-12650H`) | 88 | 81 | 0 | 1 (`dram` RAPL) | 6 (`energy_uj` + `/dev/cpu/0/msr`) | 0 |
| NVIDIA GPU (`RTX 3060`) | 29 | 24 | 5 (`fan`, `mem_temp`, `hotspot`, `voltage`, `ecc`) | 0 | 0 | 0 |
| Intel iGPU (`UHD GT1`) | 15 | 14 | 0 | 0 | 1 (`i915` global PMU `paranoid=4`) | 0 |
| Memory (`40 GiB DDR5`) | 32 | 29 | 0 | 1 (SODIMM `spd5118` temp) | 2 (live `dmidecode` + `uncore_imc` PMU) | 0 |
| Storage (`990 PRO 2TB`) | 30 | 29 | 0 | 0 | 1 (direct `smartctl` raw `/dev/nvme0n1`; live SMART collected via `UDisks2`!) | 0 |
| Thermal Zones & EC | 29 | 29 | 0 | 0 | 0 | 0 |
| Fans & Cooling | 14 | 14 | 0 | 0 | 0 | 0 |
| Battery & Power | 12 | 12 | 0 | 0 | 0 | 0 |
| Motherboard Raw Hwmon | 4 | 4 | 0 | 0 | 0 | 0 |
| Network (`AX201`/`E2600`/Virt) | 47 | 47 | 0 | 0 | 0 | 0 |
| PCIe / USB / Processes / System | 8 | 8 | 0 | 0 | 0 | 0 |

*Duplicate physical sensor exposures correlated:* **11 logical groups** covering **24 secondary duplicate channels** without double-counting.

---

## 2. Side-by-Side Cross-Validation Against Native Linux Interfaces (Section 27)

| Subsystem | Dashboard Live Value | Native Tool Validation Reading | Source Compared | Result |
|---|---|---|---|---|
| **CPU Topology** | `6 P + 4 E = 10 physical / 16 logical` | `CPU(s): 16`, `cpu_core: 0-11`, `cpu_atom: 12-15` | `lscpu -J`, `/sys/devices/cpu_*` | **Exact Match** |
| **CPU Package Temp** | `64.0 °C` (crit `100.0 °C`) | `64.000000 °C` (`temp1_crit: 100.0`) | `sensors -j` (`coretemp-isa-0000`) | **Exact Match** |
| **CPU Utilization** | Counter-delta `%` (`user`, `sys`, `iowait`, `irq`, `softirq`) | Counter deltas from `/proc/stat` | `/proc/stat` | **Verified Delta Math** |
| **CPU RAPL Limits** | `PL1: 90W (MMIO) / 200W (MSR)`, `PL2: 115W`, `PL4: 215W`, `Psys: 332W` | `90000000`, `115000000`, `215000000`, `332000000 uW` | `/sys/class/powercap/*/constraint_*` | **Exact Match** |
| **NVIDIA GPU Temp** | `54.0 °C` (slowdown `102°C`, max `105°C`) | `54 C` | `nvidia-smi` | **Exact Match** |
| **NVIDIA GPU Power** | `10.99 W` (limit `115.0 W`) | `10.88 W` (20ms window) | `nvidia-smi` | **Verified Match** |
| **NVIDIA Dedicated VRAM** | `6,442,450,944 B` (`6.00 GiB`) | `6144 MiB` (`6,442,450,944 B`) | `nvidia-smi` | **Byte-Exact Match** |
| **Intel iGPU Driver & Clock** | Bound `i915` (`xe` loaded-unbound), `0–600 MHz` | `Kernel driver in use: i915`, `rps_act_freq_mhz` | `lspci -nnk`, `/sys/class/drm/card2` | **Exact Match** |
| **System RAM `MemTotal`** | `40,381,542,400 B` (`37.608 GiB` / `40.382 GB`) | `40381542400` bytes | `free -b`, `/proc/meminfo` | **Byte-Exact Match** |
| **NVMe SSD Temperatures** | Composite `40.85 °C`, Sensor 1 `40.85 °C`, Sensor 2 `50.85–52.85 °C` | `40.850000 °C`, `65261.85` sentinel filtered | `sensors -j` (`nvme-pci-0200`) | **Millidegree-Exact** |
| **NVMe SMART Counters** | `121.72 TB` read, `87.47 TB` written, `792` cycles, `11,516 h` POH, `6%` used | `121721873920000`, `87467720704000`, `792`, `11516`, `6` | `busctl` `UDisks2.NVMe.Controller` | **Byte-Exact Match** |
| **Cooling Fans (EC #1 & #2)** | CPU Fan `2084 RPM`, GPU Fan `2406 RPM`, Raw PWM `64..128 / 255` | `2084.0 RPM`, `2406.0 RPM`, `pwm1: 64.0` | `sensors -j` (`alienware_wmi`, `dell_smm`) | **Exact Match** |
| **Battery (`BAT0`)** | `81%`, `24.8 °C`, `11.809 V`, Derived Health `44.21%` | `capacity=81`, `temp=248`, `3269000/7394000 uAh` | `/sys/class/power_supply/BAT0` | **Exact Match** |
| **Wi-Fi 6 (`wlp0s20f3`)** | `5805 MHz` (5 GHz Ch 161), `-64 dBm`, `585 / 175.5 Mbps` | `freq: 5805.0`, `signal: -64 dBm` | `iw dev wlp0s20f3 link` | **Exact Match** |
| **PCI & USB Enumeration** | `23` PCI functions, `8` USB nodes (`16.0 GT/s x4` NVMe, `2.5 GT/s x8` dGPU idle) | `23` lines in `lspci`, `8` lines in `lsusb` | `lspci -nnk`, `lsusb`, `/sys/bus/pci` | **Exact Match** |

---

## 3. Measured Application Performance & Overhead (Soak Session)

Measured over `1,016` consecutive collector runs (`33,413` raw SQLite samples + `4,214` 10s aggregates + `1,391` 1m aggregates):

- **Backend CPU Usage:** `1.55% – 1.58%` of total 16-thread CPU capacity.
- **Backend Resident Memory (RSS):** `98.02 MiB` initial $\rightarrow$ `97.91 MiB` steady-state (**0.00 MiB leak / flat plateau**).
- **Open File Descriptors:** `104 – 106` FDs steady-state (**zero FD leaks**).
- **Collector Error Count:** `0` unhandled errors across all 12 independent collectors.
- **Per-Collector Mean Execution Durations:**
  - `memory`: `0.90 ms`
  - `cpu`: `8.27 ms`
  - `battery_power`: `16.88 ms`
  - `storage_io`: `20.10 ms` (1s `diskstats` + 30s `UDisks2` SMART)
  - `network`: `23.41 ms`
  - `diagnostics`: `55.76 ms` (15s interval)
  - `processes`: `59.83 ms` (2s interval, offloaded via `asyncio.to_thread`)
  - `nvidia_gpu`: `60.66 ms` (persistent `pynvml`, zero subprocess forks)
  - `motherboard`: `67.44 ms` (2s interval)
  - `thermal_fans`: `99.57 ms` (1.5s interval)
  - `intel_igpu`: `136.13 ms` (1.5s interval, `fdinfo` scan offloaded via `asyncio.to_thread`)
  - `peripherals`: `408.22 ms` (30s interval + instant `pyudev` netlink hot-plug events)
- **SQLite Batch Flush Latency:** `< 8 ms` per 2-second WAL batch transaction.
