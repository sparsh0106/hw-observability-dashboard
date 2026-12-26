import React from 'react';
import {
  AvailabilityStatus,
  CollectionStatus,
  FreshnessStatus,
  HealthSeverity,
  MeasurementKind,
  ThresholdSource,
} from '../types';

export const KindBadge: React.FC<{ kind: MeasurementKind | string }> = ({ kind }) => {
  const styles: Record<string, string> = {
    direct: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
    derived: 'bg-cyan-500/15 text-cyan-300 border-cyan-500/30',
    estimated: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
    cumulative: 'bg-violet-500/15 text-violet-300 border-violet-500/30',
    static: 'bg-slate-500/20 text-slate-300 border-slate-500/30',
    event: 'bg-pink-500/15 text-pink-300 border-pink-500/30',
  };
  return (
    <span
      className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-mono uppercase tracking-wider border ${
        styles[kind] || styles.static
      }`}
    >
      {kind}
    </span>
  );
};

export const AvailabilityBadge: React.FC<{ status: AvailabilityStatus | string }> = ({ status }) => {
  const styles: Record<string, string> = {
    available: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
    unsupported: 'bg-slate-700/40 text-slate-400 border-slate-600/50',
    not_exposed: 'bg-slate-700/40 text-slate-400 border-slate-600/50',
    inaccessible: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
    not_present: 'bg-slate-800 text-slate-500 border-slate-700',
    unknown: 'bg-slate-800 text-slate-400 border-slate-700',
  };
  return (
    <span
      className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-mono uppercase border ${
        styles[status] || styles.unknown
      }`}
    >
      {status.replace('_', ' ')}
    </span>
  );
};

export const CollectionBadge: React.FC<{ status: CollectionStatus | string }> = ({ status }) => {
  const styles: Record<string, string> = {
    success: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/25',
    permission_denied: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
    unsupported_operation: 'bg-slate-700/40 text-slate-400 border-slate-600/50',
    timeout: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
    parse_error: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
    collection_error: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  };
  return (
    <span
      className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-mono uppercase border ${
        styles[status] || styles.collection_error
      }`}
    >
      {status.replace('_', ' ')}
    </span>
  );
};

export const SeverityBadge: React.FC<{ severity: HealthSeverity | string }> = ({ severity }) => {
  const styles: Record<string, string> = {
    normal: 'bg-emerald-500/10 text-emerald-400 border-emerald-500/25',
    informational: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
    warning: 'bg-amber-500/20 text-amber-300 border-amber-500/40',
    critical: 'bg-rose-500/25 text-rose-200 border-rose-500/50 font-semibold',
    unknown: 'bg-slate-800 text-slate-400 border-slate-700',
  };
  return (
    <span
      className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-mono uppercase border ${
        styles[severity] || styles.unknown
      }`}
    >
      {severity}
    </span>
  );
};

export const FreshnessBadge: React.FC<{ freshness: FreshnessStatus | string }> = ({ freshness }) => {
  const styles: Record<string, string> = {
    fresh: 'text-emerald-400',
    stale: 'text-amber-400',
    expired: 'text-slate-500',
  };
  return (
    <span className={`text-[10px] font-mono uppercase ${styles[freshness] || 'text-slate-400'}`}>
      ● {freshness}
    </span>
  );
};

export const ThresholdSourceBadge: React.FC<{ source?: ThresholdSource | string | null }> = ({
  source,
}) => {
  if (!source) return null;
  return (
    <span className="inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-mono bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">
      {source.replace(/_/g, ' ')}
    </span>
  );
};
