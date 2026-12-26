import React from 'react';
import { Info, Star } from 'lucide-react';
import { MeasurementKind, SensorDescriptor } from '../types';
import { KindBadge } from './Badges';

interface MetricCardProps {
  label: string;
  valueDisplay: string;
  subtext?: string;
  unavailableReason?: string;
  kind?: MeasurementKind;
  sensor?: SensorDescriptor;
  metricId?: string;
  isFavourite?: boolean;
  onToggleFavourite?: (id: string) => void;
  onInspect?: (metricOrSensorId: string) => void;
  accent?: 'cyan' | 'emerald' | 'amber' | 'rose' | 'violet';
}

export const MetricCard: React.FC<MetricCardProps> = ({
  label,
  valueDisplay,
  subtext,
  unavailableReason,
  kind,
  sensor,
  metricId,
  isFavourite,
  onToggleFavourite,
  onInspect,
}) => {
  const isNA = valueDisplay === 'N/A' || valueDisplay === '—';
  const sev = sensor?.health_severity || 'normal';
  const targetId = sensor?.sensor_id || metricId;

  const borderCls =
    sev === 'critical'
      ? 'border-rose-500/70 bg-rose-950/20'
      : sev === 'warning'
      ? 'border-amber-500/60 bg-amber-950/15'
      : 'border-slate-800 bg-[#0e1522] hover:border-slate-700';

  const resolvedKind = sensor?.measurement_kind || kind;

  return (
    <div
      onClick={() => targetId && onInspect && onInspect(targetId)}
      className={`rounded-lg border p-3 transition-colors flex flex-col justify-between ${borderCls} ${
        targetId && onInspect ? 'cursor-pointer' : ''
      }`}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="text-[11px] font-medium text-slate-400 uppercase tracking-wider leading-tight">
          {label}
        </span>
        <div className="flex items-center gap-1 shrink-0">
          {resolvedKind && <KindBadge kind={resolvedKind} />}
          {targetId && onToggleFavourite && (
            <button
              type="button"
              title={isFavourite ? 'Unpin from Favourites' : 'Pin to Favourites'}
              onClick={(e) => {
                e.stopPropagation();
                onToggleFavourite(metricId || targetId);
              }}
              className={`p-0.5 rounded hover:bg-slate-800 ${
                isFavourite ? 'text-amber-400' : 'text-slate-600 hover:text-slate-400'
              }`}
            >
              <Star className="w-3.5 h-3.5" fill={isFavourite ? 'currentColor' : 'none'} />
            </button>
          )}
          {targetId && onInspect && (
            <Info className="w-3.5 h-3.5 text-slate-600" />
          )}
        </div>
      </div>

      <div className="mt-2">
        <div
          className={`font-mono tabular-nums font-semibold tracking-tight ${
            isNA ? 'text-sm text-slate-500' : 'text-xl text-slate-100'
          }`}
        >
          {valueDisplay}
        </div>
        {isNA && (unavailableReason || sensor?.error_detail) ? (
          <div className="text-[10px] font-mono text-amber-400/90 mt-0.5 line-clamp-2">
            {unavailableReason ||
              (sensor?.collection_status === 'permission_denied'
                ? 'Permission restricted (0400 root)'
                : sensor?.availability_status === 'unsupported'
                ? 'Unsupported by hardware/driver'
                : sensor?.availability_status === 'not_exposed'
                ? 'Not exposed by firmware'
                : 'Unavailable')}
          </div>
        ) : (
          subtext && <div className="text-[11px] font-mono text-slate-400 mt-0.5 truncate">{subtext}</div>
        )}
      </div>

      {sensor && sensor.session_samples > 0 && sensor.session_min != null && sensor.session_max != null && (
        <div className="mt-2 pt-1.5 border-t border-slate-800/80 flex items-center justify-between text-[10px] font-mono text-slate-500 tabular-nums">
          <span>min {sensor.session_min.toFixed(1)}</span>
          <span>avg {(sensor.session_avg ?? sensor.session_min).toFixed(1)}</span>
          <span>max {sensor.session_max.toFixed(1)}</span>
        </div>
      )}
    </div>
  );
};
