#!/usr/bin/env python3
"""Generate a sanitized static demo snapshot & real captured SQLite timeseries from the running local backend (read-only GETs)."""
import json
import re
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:8000"
OUT = "frontend/public/demo"
DROP_KEYS = {
    "processes",
    "application_groups",
    "kernel_hardware_events",
    "input_devices",
    "hotplug_events",
    "clients",
    "pipewire_sinks",
    "pipewire_sources",
    "displays",
    "usb_devices",
}
SENS = re.compile(
    r"serial|uuid|subsysnqn|mac|bssid|ssid|hostname|username|cmdline|manufacture_date|dbus_object|exe$",
    re.I,
)


def get(p: str):
    return json.load(urllib.request.urlopen(BASE + p))


def clean(o):
    if isinstance(o, dict):
        return {
            clean(k): (
                "[redacted]"
                if SENS.search(str(k)) and isinstance(v, str)
                else ([] if k in DROP_KEYS else clean(v))
            )
            for k, v in o.items()
        }
    if isinstance(o, list):
        return [clean(i) for i in o]
    if isinstance(o, str):
        o = (
            o.replace("/home/sparsh", "/home/user")
            .replace("sparsh-Dell-G15-5520", "host")
            .replace("sparsh", "user")
        )
        o = re.sub(r"([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}", "xx:xx:xx:xx:xx:xx", o)
        o = re.sub(r"GPU-[0-9a-f-]{36}", "GPU-redacted", o)
        o = re.sub(r"S7HE[A-Z0-9]+", "redacted", o)
        return o
    return o


def dump(name: str, data):
    with open(f"{OUT}/{name}.json", "w", encoding="utf-8") as f:
        json.dump(clean(data), f, separators=(",", ":"))


snap = get("/api/snapshot")
sensors_resp = get("/api/sensors")
dump("snapshot", snap)
dump("sensors", sensors_resp)
dump("components", get("/api/components"))
a = get("/api/alerts")
a["alerts"] = []
dump("alerts", a)

# Capture real stored SQLite timeseries for numeric sensors so demo charts show real recorded curves
numeric_metrics = [
    s["metric_id"]
    for s in sensors_resp.get("sensors", [])
    if s.get("availability_status") == "available"
    and isinstance(s.get("value"), (int, float))
    and not isinstance(s.get("value"), bool)
]
# Batch query in chunks of 40 metrics
combined_series = {}
stored_span = 0
resolution = "raw"
for i in range(0, len(numeric_metrics), 40):
    chunk = numeric_metrics[i : i + 40]
    q = urllib.parse.quote(",".join(chunk))
    h = get(f"/api/history/timeseries?metrics={q}&range_sec=1800&max_points=180")
    stored_span = max(stored_span, h.get("stored_span_seconds", 0))
    resolution = h.get("resolution", "raw")
    for k, pts in (h.get("series") or {}).items():
        if pts:
            combined_series[k] = pts

dump(
    "history",
    {
        "resolution": resolution,
        "stored_span_seconds": stored_span,
        "series": combined_series,
    },
)
print(f"demo data written ({len(combined_series)} real historical series captured)")
