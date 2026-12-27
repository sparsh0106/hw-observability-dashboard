# Dell G15 5520 — Comprehensive Linux Hardware Observability Platform

An engineering-grade, strictly **read-only**, local real-time hardware observability and historical diagnostics platform built specifically for Linux (`Ubuntu 26.04.1 LTS`, Kernel `7.0+`) on the **Dell G15 5520** (Intel Core i7-12650H Alder Lake Hybrid + NVIDIA GeForce RTX 3060 Laptop GPU + Intel UHD iGPU + 40 GiB DDR5-4800 + Samsung SSD 990 PRO 2TB).

## Fundamental Engineering Guarantees

1. **Zero Data Fabrication:** Unavailable, unsupported, or permission-restricted sensors emit `null` (`N/A`) with explicit diagnostic provenance — **never `0`**.
2. **Strict Measurement Semantics:** Every metric carries an explicit `measurement_kind` (`direct`, `derived`, `estimated`, `cumulative`, `static`, `event`) and 5 orthogonal state dimensions (`availability_status`, `collection_status`, `freshness`, `health_severity`, `quality`).
3. **Reboot-Stable Sensor Identity:** Volatile Linux `hwmon0..8` and `card1..2` indexes are stripped; sensor IDs anchor to canonical PCI BDF addresses, WMI GUIDs, ACPI/platform nodes, and GPU UUIDs.
4. **Cross-Interface Duplicate Correlation:** Duplicate physical exposures (e.g., `coretemp` vs `x86_pkg_temp`, `dell_ddv` vs `dell_smm` vs `alienware_wmi` vs ACPI `TCPU`/`TVGA`/`TCVR`/`TGVR`/`AMBT`/`VRAM`/`BAT0`, `iwlwifi_1`) preserve raw source readings while grouping under a primary logical sensor so nothing is double-counted.
5. **Sentinel Threshold Filtering:** Firmware/kernel invalid sentinels (`-274.0°C` ACPI `THERMAL_TEMP_INVALID`, `-273.15°C` / `65,261.85°C` NVMe `0x0000`/`0xFFFF` Kelvin, `0/0` `dell_ddv` limits) are automatically filtered.
6. **Strictly Read-Only & Local-Only:** Binds exclusively to `127.0.0.1:8000`. Zero fan PWM writes, zero EC register writes, zero clock/voltage changes, zero destructive disk/self-test actions, zero process termination, and zero external network telemetry.

---

## Quick Start (Native Ubuntu — No Docker Required)

```bash
cd /home/sparsh/.gemini/antigravity/scratch/hw-observability-dashboard

# 1. Install isolated Python .venv + local Node.js LTS toolchain + build React SPA
./install.sh

# 2. Start the telemetry engine & web dashboard on http://127.0.0.1:8000
./start.sh
```

Open **`http://127.0.0.1:8000`** in your browser.

### Clean Shutdown

Press `Ctrl+C` in the terminal running `./start.sh`, or run:

```bash
./stop.sh
```

Shutdown sends `SIGTERM`, cleanly cancels all 12 independent async collector loops, releases the persistent `pynvml` driver handle, flushes pending telemetry batches, and runs `PRAGMA wal_checkpoint(TRUNCATE)` on SQLite.

---

## Architecture

```text
Linux Kernel 7.0 Interfaces (/sys, /proc, persistent pynvml, UDisks2 D-Bus, pyudev, journalctl -k)
       │
       ▼
Dynamic Hardware Discovery & Reboot-Stable Identity Engine (backend/identity.py)
       │
       ▼
12 Independent Async Collectors (Non-Overlapping Locks, Timeouts, Backoff, Error Isolation)
  ├── cpu            (/proc/stat deltas, cpu_core/cpu_atom hybrid topology, cpufreq, coretemp, RAPL)
  ├── nvidia_gpu     (Persistent pynvml + capability matrix + processes + nvidia-smi fallback)
  ├── intel_igpu     (DRM card2 i915 vs loaded-unbound xe, GT clocks, RC6, /proc/*/fdinfo engines & RAM)
  ├── memory         (/proc/meminfo, /proc/vmstat, PSI, 6-source byte-exact SMBIOS/e820 reconciliation)
  ├── storage_io     (UDisks2 D-Bus live NVMe SMART + smartctl probe, 990 PRO baseline diff, diskstats, lsblk)
  ├── thermal_fans   (coretemp, nvme, dell_smm, dell_ddv, alienware_wmi, ACPI zones, 23 cooling devices)
  ├── battery_power  (BAT0 BYD M59JH29 derived wear health, AC mains, ucsi USB-C PD, power domains)
  ├── motherboard    (Raw hwmon voltage, current, temp, fan, PWM inspection matrix)
  ├── network        (sysfs counter deltas, iw Wi-Fi 6 RF link, ethtool GbE, Docker/Tailscale/veth)
  ├── peripherals    (PCIe live GT/s & width, USB, Thunderbolt 4, ALSA codecs, PipeWire, V4L2, BT, pyudev)
  ├── processes      (Read-only psutil + /proc + NVML VRAM + i915 shared memory correlation)
  └── diagnostics    (DMI BIOS 1.44.0 / EC 1.32, 5-state module matrix, journalctl -k, self-overhead)
       │
       ▼
SensorRegistry + Provenance-Aware AlertEngine (Hysteresis & Debounce) + Async SQLite WAL Storage
  (Raw samples: 2h │ 10-second aggregates: 24h │ 1-minute aggregates: 30d │ Size cap: 512 MB)
       │
       ▼
FastAPI REST + 1s Live WebSocket Stream (http://127.0.0.1:8000)
       │
       ▼
18-View React + TypeScript + Tailwind CSS + Apache ECharts Engineering Dashboard
```

---

## Navigation Views (All 18 Pages Implemented)

1. **Overview** — Reorderable widget layout, pinned sensor favourites, 18 live KPIs, and 4 synchronized live charts.
2. **CPU (i7-12650H)** — 6 P-core + 4 E-core topology matrix, SMT threads, clocks, DTS temperatures, thermal throttle counters, RAPL limits, cache/ISA/mitigations.
3. **NVIDIA RTX 3060** — Strictly separated Compute SM %, GDDR6 Bus %, Dedicated VRAM, BAR1, NVENC/NVDEC, clocks, power/energy, PCIe Gen/Width & throughput, throttle bitmask, GPU processes, and NVML capability matrix.
4. **Intel UHD iGPU** — Verified `i915` binding (vs loaded-unbound `xe`), GT clocks, RC6 residency, `fdinfo` per-engine busyness (`rcs0`, `bcs0`, `vcs0`, `vecs0`), shared DDR5 vs stolen memory semantics.
5. **RAM (40 GiB DDR5)** — Byte-exact 6-source reconciliation matrix, memory composition bar, swap, page fault rates, PSI memory pressure, DIMM A & B SMBIOS cards.
6. **Storage (Samsung 990 PRO 2TB)** — Live SMART vs historical baseline diff, separate NVMe `Percentage Used` vs `1,200 TBW` warranty endurance, Composite/Sensor 1/Sensor 2 thermals vs lifetime thermal minutes, live IOPS/throughput, partitions.
7. **Thermal Monitoring** — Multi-sensor thermal chart, duplicate correlation groups explorer, ACPI zones & filtered `-274°C` sentinel counts.
8. **Fans & Cooling** — Dual Dell EC fans (`CPU Fan` & `GPU Fan`) separating Tachometer RPM, EC Target RPM, Raw PWM (`0–255`), PWM Duty %, and driver max RPM limits + 23 cooling devices.
9. **Battery & Power** — `BAT0` derived capacity health (`44.21%`), unverified `cycle_count=0` BMS detection, AC & USB-C PD (`ucsi`), subsystem power domains without fabricated `CPU+GPU` totals.
10. **Motherboard Sensors** — Filterable raw `hwmon` chip and channel inspection matrix.
11. **Network** — Per-NIC live upload/download charts, Intel AX201 Wi-Fi 6 RF link metrics, Realtek Killer E2600 Ethernet, Docker/Tailscale/veth.
12. **PCIe & USB Devices** — Live PCIe negotiated `GT/s` & lane widths, bound drivers vs candidate modules, USB peripherals, Thunderbolt 4, `pyudev` hot-plug log.
13. **Processes** — Sortable/filterable/grouped read-only CPU, RAM, Disk I/O, and GPU process monitor.
14. **Hardware Inventory** — Searchable component registry + ALSA HDA codecs (`ALC3204`, `Nvidia HDMI`, `Intel HDMI`), PipeWire sinks/sources, V4L2 webcam, Bluetooth, inputs, displays.
15. **System Diagnostics** — DMI BIOS/EC/microcode, 5-state kernel module matrix, PSI pressure, `journalctl -k` hardware/thermal log viewer.
16. **Historical Analytics** — Zoomable multi-series SQLite ECharts explorer (`1m`..`7d`/custom), CSV/JSON/Masked-Snapshot exports, custom alert rules.
17. **Sensor Discovery** — Full filterable sensor provenance registry & 7 coverage counters.
18. **Collector & App Health** — Live per-collector latency & interval tuning, backend CPU/RSS self-overhead, SQLite WAL diagnostics, and permission remediation guide.

---

## Configuration & Custom Database Directory

Edit `config.yaml` or override environment variables:
- `HWOBS_CONFIG=/path/to/config.yaml`
- `HWOBS_DB_PATH=/alternative/path/telemetry.sqlite3` (useful if you want SQLite writes on a RAM disk `/dev/shm/telemetry.sqlite3` or secondary partition).

## Automatic Launch on Boot (`systemd --user` + Linger)

Because `loginctl linger` is enabled for your user account, the dashboard runs automatically at computer boot (before login) strictly as an unprivileged user bound to `127.0.0.1:8000` with `NoNewPrivileges=yes`, automatic crash recovery, and clean `SIGTERM` SQLite WAL checkpointing on shutdown/reboot:

```bash
# Install, enable on boot, and start immediately (also adds Ubuntu app launcher icon)
./scripts/autostart.sh install

# Check boot-linger state, systemd status, and live health
./scripts/autostart.sh status

# Inspect live service logs
./scripts/autostart.sh logs

# Restart or remove autostart
./scripts/autostart.sh restart
./scripts/autostart.sh uninstall
```

You can also bootstrap and enable boot-launch in a single step via `./install.sh --enable-autostart`. The portable unit template lives at `systemd/hw-observability.service.template`.

## Running Automated Verification Suite

```bash
PYTHONPATH=. ./.venv/bin/pytest -v
```

## Further Documentation

- [Phase 0 Hardware Discovery Report](docs/HARDWARE_DISCOVERY_REPORT.md)
- [Least-Privilege Permissions Guide](docs/PERMISSIONS.md)
- [Troubleshooting Guide](docs/TROUBLESHOOTING.md)
- [Hardware Compatibility & Live Validation Report](docs/HARDWARE_COMPATIBILITY_AND_VALIDATION_REPORT.md)
