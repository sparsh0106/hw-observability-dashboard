import React, { useEffect, useRef } from 'react';
import * as echarts from 'echarts';

export interface TimeSeriesInput {
  name: string;
  color?: string;
  data: Array<{ ts: number; val: number }>;
  area?: boolean;
}

interface EChartBoxProps {
  title?: string;
  subtitle?: string;
  unit?: string;
  series: TimeSeriesInput[];
  height?: number;
  minY?: number;
  maxY?: number;
  showZoom?: boolean;
  warningLine?: number | null;
  criticalLine?: number | null;
}

const PALETTE = ['#38bdf8', '#34d399', '#f59e0b', '#a78bfa', '#fb7185', '#2dd4bf', '#f472b6'];

export const EChartBox: React.FC<EChartBoxProps> = ({
  title,
  subtitle,
  unit = '',
  series,
  height = 220,
  minY,
  maxY,
  showZoom = false,
  warningLine,
  criticalLine,
}) => {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const chartRef = useRef<echarts.ECharts | null>(null);

  useEffect(() => {
    if (!containerRef.current) return;
    const chart = echarts.init(containerRef.current, undefined, { renderer: 'canvas' });
    chartRef.current = chart;

    const ro = new ResizeObserver(() => {
      chart.resize();
    });
    ro.observe(containerRef.current);

    return () => {
      ro.disconnect();
      chart.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    const chart = chartRef.current;
    if (!chart) return;

    const markLines: any[] = [];
    if (typeof warningLine === 'number' && Number.isFinite(warningLine)) {
      markLines.push({
        yAxis: warningLine,
        lineStyle: { color: '#f59e0b', type: 'dashed', width: 1 },
        label: { formatter: `Warn ${warningLine}${unit}`, color: '#fbbf24', fontSize: 10 },
      });
    }
    if (typeof criticalLine === 'number' && Number.isFinite(criticalLine)) {
      markLines.push({
        yAxis: criticalLine,
        lineStyle: { color: '#f43f5e', type: 'dashed', width: 1.5 },
        label: { formatter: `Crit ${criticalLine}${unit}`, color: '#fda4af', fontSize: 10 },
      });
    }

    const ecSeries = series.map((s, idx) => {
      const color = s.color || PALETTE[idx % PALETTE.length];
      return {
        name: s.name,
        type: 'line',
        showSymbol: false,
        smooth: false,
        sampling: 'lttb',
        lineStyle: { width: 1.75, color },
        itemStyle: { color },
        areaStyle: s.area
          ? {
              color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: `${color}40` },
                { offset: 1, color: `${color}04` },
              ]),
            }
          : undefined,
        data: s.data.map((pt) => [pt.ts, pt.val]),
        markLine: idx === 0 && markLines.length > 0 ? { symbol: 'none', data: markLines } : undefined,
      };
    });

    const option: echarts.EChartsOption = {
      animation: false,
      backgroundColor: 'transparent',
      grid: {
        top: series.length > 1 ? 30 : 14,
        right: 16,
        bottom: showZoom ? 54 : 24,
        left: 50,
      },
      legend:
        series.length > 1
          ? {
              top: 2,
              right: 8,
              textStyle: { color: '#94a3b8', fontSize: 11, fontFamily: 'monospace' },
              itemWidth: 12,
              itemHeight: 6,
            }
          : undefined,
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#0f172ae8',
        borderColor: '#334155',
        textStyle: { color: '#e2e8f0', fontSize: 11, fontFamily: 'monospace' },
        axisPointer: { type: 'cross', lineStyle: { color: '#475569' } },
      },
      xAxis: {
        type: 'time',
        axisLine: { lineStyle: { color: '#1e293b' } },
        axisLabel: { color: '#64748b', fontSize: 10, fontFamily: 'monospace' },
        splitLine: { show: false },
      },
      yAxis: {
        type: 'value',
        min: minY,
        max: maxY,
        axisLine: { show: false },
        axisLabel: {
          color: '#64748b',
          fontSize: 10,
          fontFamily: 'monospace',
          formatter: (v: number) => `${v}${unit ? ' ' + unit : ''}`,
        },
        splitLine: { lineStyle: { color: '#1e293b', type: 'dashed' } },
      },
      dataZoom: showZoom
        ? [
            { type: 'inside', xAxisIndex: 0 },
            {
              type: 'slider',
              xAxisIndex: 0,
              height: 18,
              bottom: 6,
              borderColor: '#1e293b',
              backgroundColor: '#0b111e',
              fillerColor: '#38bdf825',
              textStyle: { color: '#94a3b8', fontSize: 10 },
            },
          ]
        : [{ type: 'inside', xAxisIndex: 0 }],
      series: ecSeries as any,
    };

    chart.setOption(option, { notMerge: true, lazyUpdate: true });
  }, [series, unit, minY, maxY, showZoom, warningLine, criticalLine]);

  const hasPoints = series.some((s) => s.data.length > 0);

  return (
    <div className="bg-[#0e1522] border border-slate-800 rounded-lg p-3 flex flex-col">
      {(title || subtitle) && (
        <div className="flex items-baseline justify-between mb-1.5">
          {title && <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-300">{title}</h3>}
          {subtitle && <span className="text-[11px] font-mono text-slate-500">{subtitle}</span>}
        </div>
      )}
      <div className="relative w-full" style={{ height }}>
        <div ref={containerRef} className="w-full h-full" />
        {!hasPoints && (
          <div className="absolute inset-0 flex items-center justify-center pointer-events-none">
            <span className="text-xs font-mono text-slate-500 bg-slate-900/80 px-3 py-1.5 rounded border border-slate-800">
              Awaiting live telemetry samples...
            </span>
          </div>
        )}
      </div>
    </div>
  );
};
