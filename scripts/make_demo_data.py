#!/usr/bin/env python3
"""Generate a sanitized static demo snapshot from the running local backend (read-only GETs)."""
import json, re, sys, urllib.request
BASE = "http://127.0.0.1:8000"
OUT = "frontend/public/demo"
DROP_KEYS = {"processes", "application_groups", "kernel_hardware_events", "input_devices", "hotplug_events",
             "clients", "pipewire_sinks", "pipewire_sources", "displays", "usb_devices"}
SENS = re.compile(r"serial|uuid|subsysnqn|mac|bssid|ssid|hostname|username|cmdline|manufacture_date|dbus_object|exe$", re.I)
def get(p): return json.load(urllib.request.urlopen(BASE + p))
def clean(o):
    if isinstance(o, dict):
        return {k: ("[redacted]" if SENS.search(k) and isinstance(v, str) else ([] if k in DROP_KEYS else clean(v))) for k, v in o.items()}
    if isinstance(o, list): return [clean(i) for i in o]
    if isinstance(o, str):
        o = o.replace("/home/sparsh", "/home/user").replace("sparsh-Dell-G15-5520", "host").replace("sparsh", "user")
        o = re.sub(r"([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", "xx:xx:xx:xx:xx:xx", o)
        o = re.sub(r"GPU-[0-9a-f-]{36}", "GPU-redacted", o)
        o = re.sub(r"S7HE[A-Z0-9]+", "redacted", o)
        return o
    return o
def dump(name, data):
    with open(f"{OUT}/{name}.json", "w") as f: json.dump(clean(data), f, separators=(",", ":"))
dump("snapshot", get("/api/snapshot"))
dump("sensors", get("/api/sensors"))
dump("components", get("/api/components"))
a = get("/api/alerts"); a["alerts"] = []; dump("alerts", a)
print("demo data written")
