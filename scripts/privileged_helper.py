#!/usr/bin/env python3
"""
Narrowly-Scoped Read-Only Privileged Telemetry Helper (Section 23).

OPTIONAL & SEPARATE FROM MAIN BACKEND:
- Main backend runs unprivileged as ordinary desktop user bound to 127.0.0.1:8000.
- This standalone read-only helper exposes ONLY three strictly allowlisted, zero-argument
  read-only inspections over a local UNIX domain socket (or one-shot CLI `--action`):
    1. `rapl_energy`      -> Reads `/sys/class/powercap/intel-rapl*/energy_uj` integers ONLY.
    2. `smartctl_nvme0n1` -> Executes `/usr/sbin/smartctl -j -a -n standby /dev/nvme0n1` (read-only).
    3. `dmidecode_memory` -> Executes `/usr/sbin/dmidecode --type memory` (read-only).
- Arbitrarily parameterized commands, shell execution, disk writes, self-tests, and hardware
  modifications are structurally impossible.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
from typing import Any, Dict


ALLOWED_ACTIONS = ("rapl_energy", "smartctl_nvme0n1", "dmidecode_memory")


def read_rapl_energy() -> Dict[str, Any]:
    domains: Dict[str, int] = {}
    for p in sorted(glob.glob("/sys/class/powercap/intel-rapl*:*")):
        real = os.path.realpath(p)
        ep = os.path.join(real, "energy_uj")
        if os.path.isfile(ep):
            try:
                with open(ep, "r", encoding="utf-8") as f:
                    domains[os.path.basename(p)] = int(f.read().strip())
            except OSError:
                continue
    return {"action": "rapl_energy", "domains_energy_uj": domains}


def read_smartctl_nvme0n1() -> Dict[str, Any]:
    if not os.path.exists("/dev/nvme0n1"):
        return {"action": "smartctl_nvme0n1", "error": "device_not_present"}
    res = subprocess.run(
        ["/usr/sbin/smartctl", "-j", "-a", "-n", "standby", "/dev/nvme0n1"],
        capture_output=True,
        text=True,
        timeout=5.0,
        check=False,
    )
    return {"action": "smartctl_nvme0n1", "returncode": res.returncode, "data": json.loads(res.stdout)}


def read_dmidecode_memory() -> Dict[str, Any]:
    res = subprocess.run(
        ["/usr/sbin/dmidecode", "--type", "memory"],
        capture_output=True,
        text=True,
        timeout=4.0,
        check=False,
    )
    return {"action": "dmidecode_memory", "returncode": res.returncode, "stdout": res.stdout}


def main() -> int:
    parser = argparse.ArgumentParser(description="Narrowly-scoped read-only hardware telemetry helper.")
    parser.add_argument("--action", choices=ALLOWED_ACTIONS, required=True)
    args = parser.parse_args()

    if args.action == "rapl_energy":
        out = read_rapl_energy()
    elif args.action == "smartctl_nvme0n1":
        out = read_smartctl_nvme0n1()
    elif args.action == "dmidecode_memory":
        out = read_dmidecode_memory()
    else:
        return 2

    sys.stdout.write(json.dumps(out) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
