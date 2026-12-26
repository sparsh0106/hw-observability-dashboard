import { CapacityUnitMode, TempUnitMode } from '../types';

/**
 * Formatting helpers enforcing strict hardware observability accuracy:
 * NEVER converts null/undefined into '0'!
 */

export function isPresentNumber(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v);
}

export function formatBytes(
  bytes: number | null | undefined,
  mode: CapacityUnitMode = 'binary',
  decimals = 2
): string {
  if (!isPresentNumber(bytes)) return 'N/A';

  const fmtBin = (b: number): string => {
    const abs = Math.abs(b);
    if (abs >= 1024 ** 4) return `${(b / 1024 ** 4).toFixed(decimals)} TiB`;
    if (abs >= 1024 ** 3) return `${(b / 1024 ** 3).toFixed(decimals)} GiB`;
    if (abs >= 1024 ** 2) return `${(b / 1024 ** 2).toFixed(decimals)} MiB`;
    if (abs >= 1024) return `${(b / 1024).toFixed(1)} KiB`;
    return `${Math.round(b)} B`;
  };

  const fmtDec = (b: number): string => {
    const abs = Math.abs(b);
    if (abs >= 1e12) return `${(b / 1e12).toFixed(decimals)} TB`;
    if (abs >= 1e9) return `${(b / 1e9).toFixed(decimals)} GB`;
    if (abs >= 1e6) return `${(b / 1e6).toFixed(decimals)} MB`;
    if (abs >= 1e3) return `${(b / 1e3).toFixed(1)} KB`;
    return `${Math.round(b)} B`;
  };

  if (mode === 'binary') return fmtBin(bytes);
  if (mode === 'decimal') return fmtDec(bytes);
  return `${fmtBin(bytes)} (${fmtDec(bytes)})`;
}

export function formatThroughputBps(bps: number | null | undefined): string {
  if (!isPresentNumber(bps)) return 'N/A';
  if (bps >= 1024 ** 3) return `${(bps / 1024 ** 3).toFixed(2)} GiB/s`;
  if (bps >= 1024 ** 2) return `${(bps / 1024 ** 2).toFixed(2)} MiB/s`;
  if (bps >= 1024) return `${(bps / 1024).toFixed(1)} KiB/s`;
  return `${bps.toFixed(0)} B/s`;
}

export function convertTemp(celsius: number | null | undefined, unit: TempUnitMode): number | null {
  if (!isPresentNumber(celsius)) return null;
  if (unit === 'F') return Math.round(((celsius * 9) / 5 + 32) * 10) / 10;
  if (unit === 'K') return Math.round((celsius + 273.15) * 100) / 100;
  return Math.round(celsius * 10) / 10;
}

export function formatTemp(celsius: number | null | undefined, unit: TempUnitMode = 'C'): string {
  const c = convertTemp(celsius, unit);
  if (c === null) return 'N/A';
  const sym = unit === 'K' ? ' K' : `°${unit}`;
  return `${c.toFixed(1)}${sym}`;
}

export function formatPct(val: number | null | undefined, decimals = 1): string {
  if (!isPresentNumber(val)) return 'N/A';
  return `${val.toFixed(decimals)}%`;
}

export function formatNum(
  val: number | null | undefined,
  unit = '',
  decimals = 1
): string {
  if (!isPresentNumber(val)) return 'N/A';
  return `${val.toFixed(decimals)}${unit ? ' ' + unit : ''}`;
}

export function formatUptime(sec: number | null | undefined): string {
  if (!isPresentNumber(sec)) return 'N/A';
  const d = Math.floor(sec / 86400);
  const h = Math.floor((sec % 86400) / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = Math.floor(sec % 60);
  if (d > 0) return `${d}d ${h}h ${m}m`;
  if (h > 0) return `${h}h ${m}m ${s}s`;
  return `${m}m ${s}s`;
}

export function formatLocalTime(isoUtc: string | null | undefined): string {
  if (!isoUtc) return '—';
  try {
    const dt = new Date(isoUtc);
    if (Number.isNaN(dt.getTime())) return isoUtc;
    return dt.toLocaleTimeString([], { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' });
  } catch {
    return isoUtc;
  }
}

export function formatLocalDateTime(isoUtc: string | null | undefined): string {
  if (!isoUtc) return '—';
  try {
    const dt = new Date(isoUtc);
    if (Number.isNaN(dt.getTime())) return isoUtc;
    return dt.toLocaleString([], { hour12: false });
  } catch {
    return isoUtc;
  }
}
