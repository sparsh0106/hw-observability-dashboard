# Troubleshooting & Hardware Diagnostics Guide

## 1. Dashboard Startup or Port Conflict (`127.0.0.1:8000`)

- Check if an instance is already running:
  ```bash
  ss -tlnp | grep 8000
  ```
- Stop an existing instance cleanly:
  ```bash
  ./stop.sh
  ```
- Launch on an alternate local loopback port if `8000` is occupied by another local dev tool:
  ```bash
  HWOBS_PORT=8080 ./start.sh
  ```

## 2. Why Does NVIDIA RTX 3060 Show `NVML GPU Fan: N/A (Unsupported)`?

This is **expected hardware architecture on the Dell G15 5520**, not a driver bug:
- Both physical cooling fans inside the Dell G15 5520 chassis (`CPU Fan` and `GPU/Video Fan`) are wired directly to the **Dell Embedded Controller (EC)**, NOT to the discrete GA106M GPU's on-die PWM controller.
- Consequently, `nvmlDeviceGetFanSpeed` returns `NVMLError_NotSupported`.
- View real-time GPU Fan RPM (`fan2_input`), EC Target RPM (`fan2_target`), and Raw PWM duty (`pwm2`) on the **Overview** and **Fans & Cooling** pages via `dell_smm`, `alienware_wmi`, and `dell_ddv`!

## 3. Why Is `xe` Listed as `Loaded: Yes` While `Device Bound: No`?

On Ubuntu 26.04 (Linux Kernel `7.0`), both Intel graphics modules (`i915` and `xe`) may be loaded in `/proc/modules`, but Alder Lake-P (`8086:46a3`) binds by default to `i915`.
- The **Intel UHD iGPU** and **System Diagnostics** pages dynamically verify `/sys/bus/pci/devices/0000:00:02.0/driver` so `xe` is never mistakenly assumed to control the GPU.

## 4. Why Does Battery `Cycle Count` Show `N/A (Unverified)`?

- Reading `/sys/class/power_supply/BAT0/cycle_count` on this Dell/BYD `M59JH29` pack returns `0`, even though the battery was manufactured `2022-09-04` and its full-charge capacity is `3.269 Ah` vs `7.394 Ah` factory design (`44.21%` derived capacity health).
- Per our strict data-accuracy policy, when BMS firmware leaves `cycle_count` unpopulated (`0`) on an aged pack, the dashboard preserves raw `0` in sensor provenance while displaying `N/A (Unverified BMS 0)` instead of claiming zero battery cycles.

## 5. SQLite Database Maintenance or Relocation

- Default database path: `data/telemetry.sqlite3` (WAL mode, automatic pruning at 2h raw / 24h 10s / 30d 1m, capped at 512 MB).
- To relocate SQLite writes (e.g., to tmpfs `/dev/shm` if you want zero SSD writes during a benchmark session):
  ```bash
  HWOBS_DB_PATH=/dev/shm/hwobs_telemetry.sqlite3 ./start.sh
  ```
