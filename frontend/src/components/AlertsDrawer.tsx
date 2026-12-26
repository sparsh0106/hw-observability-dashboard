import React, { useState } from 'react';
import { Bell, CheckCircle2, Plus, Trash2, X } from 'lucide-react';
import { AlertEvent, AlertRule, SensorDescriptor } from '../types';
import { formatLocalDateTime } from '../utils/format';
import { SeverityBadge, ThresholdSourceBadge } from './Badges';

interface AlertsDrawerProps {
  open: boolean;
  alerts: AlertEvent[];
  rules: AlertRule[];
  sensors: SensorDescriptor[];
  onRefresh: () => Promise<void>;
  onClose: () => void;
}

export const AlertsDrawer: React.FC<AlertsDrawerProps> = ({
  open,
  alerts,
  rules,
  sensors,
  onRefresh,
  onClose,
}) => {
  const [tab, setTab] = useState<'events' | 'rules'>('events');
  const [targetMetric, setTargetMetric] = useState('cpu.package.temperature');
  const [ruleName, setRuleName] = useState('Custom CPU Thermal Watch');
  const [warnVal, setWarnVal] = useState('85');
  const [critVal, setCritVal] = useState('95');
  const [hystVal, setHystVal] = useState('2');
  const [debounceVal, setDebounceVal] = useState('2');

  if (!open) return null;

  const ackAlert = async (id: string) => {
    await fetch(`/api/alerts/${encodeURIComponent(id)}/acknowledge`, { method: 'POST' });
    await onRefresh();
  };

  const createRule = async (e: React.FormEvent) => {
    e.preventDefault();
    const matched = sensors.find((s) => s.metric_id === targetMetric || s.sensor_id === targetMetric);
    const body = {
      rule_id: `user.${Date.now()}`,
      name: ruleName.trim() || `Alert on ${targetMetric}`,
      target_metric_or_sensor: targetMetric,
      category: matched?.category || 'cpu',
      operator: 'gt',
      warning_threshold: warnVal ? Number(warnVal) : null,
      critical_threshold: critVal ? Number(critVal) : null,
      hysteresis: Number(hystVal) || 2.0,
      debounce_samples: Math.max(1, Number(debounceVal) || 2),
      threshold_source: 'user_defined',
      enabled: true,
      unit: matched?.unit || '',
      description: 'User-defined custom threshold rule with hysteresis & debounce.',
    };
    await fetch('/api/alerts/rules', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    });
    await onRefresh();
  };

  const deleteRule = async (ruleId: string) => {
    await fetch(`/api/alerts/rules/${encodeURIComponent(ruleId)}`, { method: 'DELETE' });
    await onRefresh();
  };

  const numericSensors = sensors.filter(
    (s) => s.availability_status === 'available' && typeof s.value === 'number' && s.is_primary_in_group
  );

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/60 backdrop-blur-xs">
      <div className="w-full max-w-2xl bg-[#0b111d] border-l border-slate-800 h-full overflow-y-auto p-5 flex flex-col gap-4 shadow-2xl">
        <div className="flex items-center justify-between border-b border-slate-800 pb-3">
          <div className="flex items-center gap-2">
            <Bell className="w-5 h-5 text-cyan-400" />
            <h2 className="text-base font-semibold text-slate-100">
              Provenance-Aware Alert Engine (Hysteresis & Debounce)
            </h2>
          </div>
          <button onClick={onClose} className="p-1.5 rounded bg-slate-800 hover:bg-slate-700">
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="flex gap-2">
          <button
            onClick={() => setTab('events')}
            className={`px-3 py-1.5 rounded text-xs font-mono ${
              tab === 'events'
                ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/40'
                : 'bg-slate-800/60 text-slate-400'
            }`}
          >
            Alert Events ({alerts.length})
          </button>
          <button
            onClick={() => setTab('rules')}
            className={`px-3 py-1.5 rounded text-xs font-mono ${
              tab === 'rules'
                ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/40'
                : 'bg-slate-800/60 text-slate-400'
            }`}
          >
            Threshold Rules ({rules.length})
          </button>
        </div>

        {tab === 'events' ? (
          <div className="space-y-2.5">
            {alerts.length === 0 ? (
              <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-6 text-center text-xs font-mono text-slate-400">
                No active or historical alert threshold breaches recorded. All hardware limits nominal.
              </div>
            ) : (
              alerts.map((a) => (
                <div
                  key={a.alert_id}
                  className={`rounded-lg border p-3 text-xs space-y-1.5 ${
                    a.active
                      ? 'border-amber-500/50 bg-amber-950/20'
                      : 'border-slate-800 bg-[#0e1522] opacity-80'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2 flex-wrap">
                      <SeverityBadge severity={a.severity} />
                      <ThresholdSourceBadge source={a.threshold_source} />
                      <span className="font-semibold text-slate-200">{a.title}</span>
                    </div>
                    <span className="font-mono text-[10px] text-slate-400">
                      {a.active ? 'ACTIVE' : 'RESOLVED'}
                    </span>
                  </div>
                  <p className="font-mono text-slate-300">{a.message}</p>
                  <div className="flex items-center justify-between text-[11px] font-mono text-slate-500 pt-1">
                    <span>Triggered: {formatLocalDateTime(a.triggered_at_utc)}</span>
                    {!a.acknowledged ? (
                      <button
                        onClick={() => ackAlert(a.alert_id)}
                        className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30 hover:bg-emerald-500/25 flex items-center gap-1"
                      >
                        <CheckCircle2 className="w-3 h-3" /> Acknowledge
                      </button>
                    ) : (
                      <span className="text-emerald-400">Acknowledged</span>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        ) : (
          <div className="space-y-4">
            <form
              onSubmit={createRule}
              className="bg-[#0e1522] border border-slate-800 rounded-lg p-3.5 space-y-3 text-xs"
            >
              <div className="font-semibold text-slate-200 uppercase tracking-wider">
                Create User-Defined Threshold Rule
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Target Metric</label>
                  <select
                    value={targetMetric}
                    onChange={(e) => setTargetMetric(e.target.value)}
                    className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1.5 font-mono text-slate-200"
                  >
                    {numericSensors.map((s) => (
                      <option key={s.sensor_id} value={s.metric_id}>
                        {s.display_label} ({s.value} {s.unit})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Rule Title</label>
                  <input
                    value={ruleName}
                    onChange={(e) => setRuleName(e.target.value)}
                    className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1.5 text-slate-200"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Warning Limit</label>
                  <input
                    type="number"
                    step="any"
                    value={warnVal}
                    onChange={(e) => setWarnVal(e.target.value)}
                    className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1.5 font-mono text-slate-200"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Critical Limit</label>
                  <input
                    type="number"
                    step="any"
                    value={critVal}
                    onChange={(e) => setCritVal(e.target.value)}
                    className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1.5 font-mono text-slate-200"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Hysteresis Band</label>
                  <input
                    type="number"
                    step="any"
                    value={hystVal}
                    onChange={(e) => setHystVal(e.target.value)}
                    className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1.5 font-mono text-slate-200"
                  />
                </div>
                <div>
                  <label className="block text-[11px] text-slate-400 mb-1">Debounce Samples</label>
                  <input
                    type="number"
                    min={1}
                    max={20}
                    value={debounceVal}
                    onChange={(e) => setDebounceVal(e.target.value)}
                    className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1.5 font-mono text-slate-200"
                  />
                </div>
              </div>
              <button
                type="submit"
                className="px-3 py-1.5 rounded bg-cyan-600 hover:bg-cyan-500 text-white font-medium flex items-center gap-1.5"
              >
                <Plus className="w-3.5 h-3.5" /> Save Alert Rule
              </button>
            </form>

            <div className="space-y-2">
              {rules.map((r) => (
                <div
                  key={r.rule_id}
                  className="bg-[#0e1522] border border-slate-800 rounded-lg p-3 flex items-center justify-between gap-3 text-xs"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-slate-200">{r.name}</span>
                      <ThresholdSourceBadge source={r.threshold_source} />
                    </div>
                    <div className="font-mono text-[11px] text-slate-400 mt-1">
                      Target: {r.target_metric_or_sensor} | Warn: {r.warning_threshold ?? '—'} {r.unit} | Crit:{' '}
                      {r.critical_threshold ?? '—'} {r.unit} | Hyst: {r.hysteresis} | Debounce: {r.debounce_samples}
                    </div>
                  </div>
                  <button
                    onClick={() => deleteRule(r.rule_id)}
                    className="p-1.5 rounded bg-rose-500/15 text-rose-300 hover:bg-rose-500/25"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
