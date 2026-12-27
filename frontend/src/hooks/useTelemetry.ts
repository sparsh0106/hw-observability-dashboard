import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertEvent,
  AlertRule,
  ComponentDescriptor,
  SensorDescriptor,
  TelemetryFrame,
} from '../types';
import { isPresentNumber } from '../utils/format';

export interface LiveSeriesPoint {
  ts: number;
  val: number;
}

const MAX_RING_POINTS = 300; // 5 minutes at 1s polling
export const DEMO_MODE = import.meta.env.VITE_DEMO === '1';
export const DEMO_BASE = import.meta.env.BASE_URL + 'demo/';

const DEMO_METRIC_TO_RING: Record<string, string[]> = {
  'cpu.utilization.total': ['ov.cpu_util_pct'],
  'cpu.package.temperature': ['ov.cpu_temp_c'],
  'nvidia.utilization.gpu': ['ov.nvidia_util_pct'],
  'nvidia.utilization.memory_interface': ['ov.nvidia_mem_bus_pct'],
  'nvidia.temperature.gpu': ['ov.nvidia_temp_c'],
  'nvidia.power.draw_w': ['ov.nvidia_power_w'],
  'nvidia.clock.graphics_mhz': ['nv.clk_gfx'],
  'nvidia.clock.memory_mhz': ['nv.clk_mem'],
  'nvidia.utilization.encoder': ['nv.enc'],
  'nvidia.utilization.decoder': ['nv.dec'],
  'nvidia.pcie.tx_kbps': ['nv.pcie_tx'],
  'nvidia.pcie.rx_kbps': ['nv.pcie_rx'],
  'intel_igpu.utilization.gt_active_derived_pct': ['ov.intel_igpu_gt_active_pct'],
  'intel_igpu.frequency.actual_mhz': ['igpu.freq_act'],
  'intel_igpu.rc6.residency_pct': ['igpu.rc6'],
  'intel_igpu.engine.render.busy_pct': ['igpu.render'],
  'intel_igpu.engine.video.busy_pct': ['igpu.video'],
  'memory.used_percent': ['ov.ram_used_pct'],
  'storage.nvme.temperature.composite': ['ov.ssd_composite_temp_c', 'nvme.temp.Composite'],
  'storage.nvme.temperature.sensor_1': ['nvme.temp.Sensor 1'],
  'storage.nvme.temperature.sensor_2': ['ov.ssd_sensor2_temp_c', 'nvme.temp.Sensor 2'],
  'storage.nvme0n1.read_bps': ['ov.ssd_read_bps'],
  'storage.nvme0n1.write_bps': ['ov.ssd_write_bps'],
  'storage.nvme0n1.read_iops': ['nvme.r_iops'],
  'storage.nvme0n1.write_iops': ['nvme.w_iops'],
  'fan.fan1.rpm': ['ov.cpu_fan_rpm'],
  'fan.fan2.rpm': ['ov.gpu_fan_rpm'],
  'network.physical.rx_bytes_per_sec': ['ov.net_rx_bps'],
  'network.physical.tx_bytes_per_sec': ['ov.net_tx_bps'],
  'network.wlp0s20f3.rx_bytes_per_sec': ['net.wlp0s20f3.rx'],
  'network.wlp0s20f3.tx_bytes_per_sec': ['net.wlp0s20f3.tx'],
};

export function useTelemetry() {
  const [frame, setFrame] = useState<TelemetryFrame | null>(null);
  const [wsStatus, setWsStatus] = useState<'connecting' | 'connected' | 'disconnected'>('connecting');
  const [paused, setPaused] = useState(false);
  const [sensors, setSensors] = useState<SensorDescriptor[]>([]);
  const [components, setComponents] = useState<ComponentDescriptor[]>([]);
  const [allAlerts, setAllAlerts] = useState<AlertEvent[]>([]);
  const [alertRules, setAlertRules] = useState<AlertRule[]>([]);
  const [favourites, setFavourites] = useState<string[]>(() => {
    try {
      const raw = localStorage.getItem('hwobs_favourites');
      return raw
        ? JSON.parse(raw)
        : [
            'cpu.utilization.total',
            'cpu.package.temperature',
            'nvidia.temperature.gpu',
            'nvidia.power.draw_w',
            'memory.used_percent',
            'storage.nvme.temperature.composite',
            'fan.fan1.rpm',
            'fan.fan2.rpm',
          ];
    } catch {
      return [];
    }
  });

  // Rolling live history ring buffer keyed by overview key or sub-metric key
  const historyRef = useRef<Record<string, LiveSeriesPoint[]>>({});
  const pausedRef = useRef(paused);
  pausedRef.current = paused;

  const pushPoint = (key: string, ts: number, val: unknown) => {
    if (!isPresentNumber(val)) return;
    const arr = historyRef.current[key] || (historyRef.current[key] = []);
    arr.push({ ts, val });
    if (arr.length > MAX_RING_POINTS) {
      arr.splice(0, arr.length - MAX_RING_POINTS);
    }
  };

  const ingestFrame = useCallback((f: TelemetryFrame) => {
    const ts = f.epoch_ms || Date.now();
    const ov = f.overview || {};
    for (const [k, v] of Object.entries(ov)) {
      pushPoint(`ov.${k}`, ts, v);
    }

    // Track per-NIC RX/TX rates
    const nics = f.subsystems?.network?.interfaces || [];
    for (const nic of nics) {
      pushPoint(`net.${nic.interface}.rx`, ts, nic.rx_bytes_per_sec);
      pushPoint(`net.${nic.interface}.tx`, ts, nic.tx_bytes_per_sec);
    }

    // Track per-core CPU temperatures & utilizations
    const pcores = f.subsystems?.cpu?.physical_cores || [];
    for (const pc of pcores) {
      pushPoint(`cpu.core.${pc.physical_core_id}.temp`, ts, pc.temperature_c);
      pushPoint(`cpu.core.${pc.physical_core_id}.util`, ts, pc.derived_utilization_pct);
    }

    // Track GPU clocks & engines
    const nv = f.subsystems?.nvidia_gpu?.live;
    if (nv) {
      pushPoint('nv.clk_gfx', ts, nv.clock_graphics_mhz);
      pushPoint('nv.clk_mem', ts, nv.clock_memory_mhz);
      pushPoint('nv.enc', ts, nv.encoder_util_pct);
      pushPoint('nv.dec', ts, nv.decoder_util_pct);
      pushPoint('nv.pcie_tx', ts, nv.pcie_tx_kbps);
      pushPoint('nv.pcie_rx', ts, nv.pcie_rx_kbps);
    }

    const ig = f.subsystems?.intel_igpu;
    if (ig) {
      pushPoint('igpu.freq_act', ts, ig.frequencies_mhz?.actual);
      pushPoint('igpu.rc6', ts, ig.activity?.rc6_residency_pct);
      pushPoint('igpu.render', ts, ig.activity?.engines_user_fdinfo_pct?.render);
      pushPoint('igpu.video', ts, ig.activity?.engines_user_fdinfo_pct?.video);
    }

    const st = f.subsystems?.storage?.nvme_devices?.[0];
    if (st) {
      for (const t of st.temperatures || []) {
        pushPoint(`nvme.temp.${t.label}`, ts, t.temperature_c);
      }
      const io = st.io_performance?.nvme0n1;
      if (io) {
        pushPoint('nvme.r_iops', ts, io.read_iops);
        pushPoint('nvme.w_iops', ts, io.write_iops);
      }
    }

    setFrame(f);
  }, []);

  const refreshRegistryAndAlerts = useCallback(async () => {
    try {
      const [sRes, cRes, aRes] = await Promise.all(
        DEMO_MODE
          ? [fetch(DEMO_BASE + 'sensors.json'), fetch(DEMO_BASE + 'components.json'), fetch(DEMO_BASE + 'alerts.json')]
          : [fetch('/api/sensors'), fetch('/api/components'), fetch('/api/alerts')]
      );
      if (sRes.ok) {
        const sj = await sRes.json();
        setSensors(sj.sensors || []);
      }
      if (cRes.ok) {
        const cj = await cRes.json();
        setComponents(cj.components || []);
      }
      if (aRes.ok) {
        const aj = await aRes.json();
        setAllAlerts(aj.alerts || []);
        setAlertRules(aj.rules || []);
      }
    } catch {
      // Keep existing state on transient error
    }
  }, []);

  useEffect(() => {
    // Initial HTTP snapshot fetch for instant first paint
    if (DEMO_MODE) {
      setWsStatus('disconnected');
      Promise.all([
        fetch(DEMO_BASE + 'history.json').then((r) => (r.ok ? r.json() : null)).catch(() => null),
        fetch(DEMO_BASE + 'snapshot.json').then((r) => (r.ok ? r.json() : null)).catch(() => null),
      ]).then(([hist, snap]) => {
        if (hist?.series) {
          for (const [mId, pts] of Object.entries<any[]>(hist.series)) {
            const cleanPts = pts.map((p) => ({ ts: p.ts, val: p.val }));
            for (const rk of DEMO_METRIC_TO_RING[mId] || []) {
              historyRef.current[rk] = [...cleanPts];
            }
            const mCore = mId.match(/^cpu\.core\.(\d+)\.temperature$/);
            if (mCore) historyRef.current[`cpu.core.${mCore[1]}.temp`] = [...cleanPts];
          }
        }
        if (snap) ingestFrame(snap);
      });
      refreshRegistryAndAlerts();
      return () => {};
    }

    fetch('/api/snapshot')
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d) ingestFrame(d);
      })
      .catch(() => {});
    refreshRegistryAndAlerts();

    const regTimer = window.setInterval(refreshRegistryAndAlerts, 5000);

    let ws: WebSocket | null = null;
    let reconnectTimer: number | undefined;
    let unmounted = false;

    const connect = () => {
      if (unmounted) return;
      setWsStatus('connecting');
      const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      ws = new WebSocket(`${proto}//${window.location.host}/ws/telemetry`);

      ws.onopen = () => {
        if (!unmounted) setWsStatus('connected');
      };

      ws.onmessage = (ev) => {
        if (pausedRef.current) return;
        try {
          const parsed = JSON.parse(ev.data);
          if (parsed.type === 'telemetry_frame') {
            ingestFrame(parsed);
          }
        } catch {
          // ignore malformed frame
        }
      };

      ws.onclose = () => {
        if (unmounted) return;
        setWsStatus('disconnected');
        reconnectTimer = window.setTimeout(connect, 2000);
      };

      ws.onerror = () => {
        ws?.close();
      };
    };

    connect();

    return () => {
      unmounted = true;
      window.clearInterval(regTimer);
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      ws?.close();
    };
  }, [ingestFrame, refreshRegistryAndAlerts]);

  const toggleFavourite = useCallback((metricOrSensorId: string) => {
    setFavourites((prev) => {
      const next = prev.includes(metricOrSensorId)
        ? prev.filter((x) => x !== metricOrSensorId)
        : [...prev, metricOrSensorId];
      try {
        localStorage.setItem('hwobs_favourites', JSON.stringify(next));
      } catch {}
      return next;
    });
  }, []);

  const getSeries = useCallback((key: string): LiveSeriesPoint[] => {
    return historyRef.current[key] || [];
  }, []);

  return {
    frame,
    wsStatus,
    paused,
    setPaused,
    sensors,
    components,
    allAlerts,
    alertRules,
    refreshRegistryAndAlerts,
    favourites,
    toggleFavourite,
    getSeries,
  };
}
