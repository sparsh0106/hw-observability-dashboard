export type AvailabilityStatus =
  | 'available'
  | 'unsupported'
  | 'not_exposed'
  | 'inaccessible'
  | 'not_present'
  | 'unknown';

export type CollectionStatus =
  | 'success'
  | 'permission_denied'
  | 'timeout'
  | 'unsupported_operation'
  | 'parse_error'
  | 'collection_error';

export type FreshnessStatus = 'fresh' | 'stale' | 'expired';
export type HealthSeverity = 'normal' | 'informational' | 'warning' | 'critical' | 'unknown';
export type QualityStatus = 'validated' | 'unverified' | 'estimated' | 'derived' | 'provisional';
export type MeasurementKind = 'direct' | 'derived' | 'estimated' | 'cumulative' | 'static' | 'event';
export type ThresholdSource =
  | 'hardware_defined'
  | 'kernel_reported'
  | 'driver_reported'
  | 'user_defined'
  | 'informational_default';

export type CapacityUnitMode = 'binary' | 'decimal' | 'dual';
export type TempUnitMode = 'C' | 'F' | 'K';

export interface UnitPreferences {
  capacity: CapacityUnitMode;
  temperature: TempUnitMode;
}

export interface SensorDescriptor {
  sensor_id: string;
  metric_id: string;
  component_id: string;
  category: string;
  raw_label: string;
  display_label: string;
  chip_name?: string | null;
  hardware_id?: string | null;
  resolved_path: string;
  unit: string;
  measurement_kind: MeasurementKind;
  source: string;
  driver?: string | null;
  collector_name: string;
  permission_required?: string | null;
  remediation_hint?: string | null;
  poll_interval_ms: number;
  warning_threshold?: number | null;
  critical_threshold?: number | null;
  threshold_source?: ThresholdSource | null;
  duplicate_group_id?: string | null;
  is_primary_in_group: boolean;
  is_provisional_id: boolean;
  availability_status: AvailabilityStatus;
  collection_status: CollectionStatus;
  freshness: FreshnessStatus;
  health_severity: HealthSeverity;
  quality: QualityStatus;
  raw_value?: number | string | boolean | null;
  value?: number | string | boolean | null;
  timestamp_utc?: string | null;
  last_success_utc?: string | null;
  error_detail?: string | null;
  session_min?: number | null;
  session_max?: number | null;
  session_avg?: number | null;
  session_samples: number;
  notes?: string | null;
}

export interface ComponentDescriptor {
  component_id: string;
  category: string;
  name: string;
  vendor?: string | null;
  model?: string | null;
  driver?: string | null;
  bus_address?: string | null;
  device_path?: string | null;
  hardware_ids: Record<string, string>;
  present: boolean;
  discovered_at_utc: string;
  updated_at_utc: string;
  metadata: Record<string, any>;
}

export interface CollectorHealthStatus {
  collector_name: string;
  enabled: boolean;
  running: boolean;
  poll_interval_ms: number;
  last_run_started_utc?: string | null;
  last_success_utc?: string | null;
  last_error_utc?: string | null;
  last_error_message?: string | null;
  last_duration_ms: number;
  avg_duration_ms: number;
  max_duration_ms: number;
  total_runs: number;
  total_errors: number;
  consecutive_errors: number;
  metrics_emitted: number;
}

export interface AlertEvent {
  alert_id: string;
  rule_id: string;
  sensor_id: string;
  metric_id: string;
  component_id: string;
  category: string;
  severity: HealthSeverity;
  title: string;
  message: string;
  trigger_value?: number | null;
  threshold_value?: number | null;
  threshold_source: ThresholdSource;
  unit: string;
  triggered_at_utc: string;
  updated_at_utc: string;
  resolved_at_utc?: string | null;
  active: boolean;
  acknowledged: boolean;
  acknowledged_at_utc?: string | null;
}

export interface AlertRule {
  rule_id: string;
  name: string;
  target_metric_or_sensor: string;
  category: string;
  operator: string;
  warning_threshold?: number | null;
  critical_threshold?: number | null;
  hysteresis: number;
  debounce_samples: number;
  threshold_source: ThresholdSource;
  enabled: boolean;
  unit: string;
  description?: string | null;
}

export interface CoverageSummary {
  total_discovered_sensors: number;
  total_components: number;
  available_sensors: number;
  successfully_monitored_sensors: number;
  unsupported_sensors: number;
  unexposed_sensors: number;
  permission_restricted_sensors: number;
  failing_sensors: number;
  stale_sensors: number;
  duplicate_correlation_groups: number;
  duplicate_secondary_exposures: number;
  by_category: Record<string, number>;
}

export interface TelemetryFrame {
  type: string;
  timestamp_utc: string;
  epoch_ms: number;
  overview: Record<string, any>;
  subsystems: Record<string, any>;
  coverage: CoverageSummary;
  active_alerts: AlertEvent[];
  collectors: CollectorHealthStatus[];
}

export type NavPageId =
  | 'overview'
  | 'cpu'
  | 'nvidia_gpu'
  | 'intel_igpu'
  | 'ram'
  | 'storage'
  | 'thermal'
  | 'fans'
  | 'battery'
  | 'motherboard'
  | 'network'
  | 'pcie_usb'
  | 'processes'
  | 'inventory'
  | 'diagnostics'
  | 'history'
  | 'sensors'
  | 'health';
