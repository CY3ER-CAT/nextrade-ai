import { useEffect, useRef } from "react";
import {
  ColorType,
  CrosshairMode,
  createChart,
  type UTCTimestamp,
} from "lightweight-charts";
import type { Candle, SeriesPoint } from "../types";

export interface Overlay {
  label: string;
  color: string;
  data: Array<{ time: number; value: number }>;
}

export function PriceChart({
  candles,
  height = 340,
  overlays = [],
  showVolume = true,
}: {
  candles: Candle[];
  height?: number;
  overlays?: Overlay[];
  showVolume?: boolean;
}) {
  const container = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const element = container.current;
    if (!element || candles.length === 0) return;

    const chart = createChart(element, {
      width: element.clientWidth,
      height,
      layout: {
        background: { type: ColorType.Solid, color: "transparent" },
        textColor: "#8090a8",
        fontSize: 11,
        fontFamily: "JetBrains Mono, ui-monospace, monospace",
      },
      grid: {
        vertLines: { color: "rgba(26,38,56,.42)" },
        horzLines: { color: "rgba(26,38,56,.42)" },
      },
      rightPriceScale: {
        borderColor: "rgba(26,38,56,.7)",
        scaleMargins: { top: 0.08, bottom: showVolume ? 0.26 : 0.08 },
      },
      timeScale: {
        borderColor: "rgba(26,38,56,.7)",
        timeVisible: true,
        secondsVisible: false,
      },
      crosshair: {
        mode: CrosshairMode.Normal,
        vertLine: { color: "rgba(121,212,251,.4)", labelBackgroundColor: "#132033" },
        horzLine: { color: "rgba(121,212,251,.4)", labelBackgroundColor: "#132033" },
      },
      handleScale: { axisPressedMouseMove: true },
    });

    const series = chart.addCandlestickSeries({
      upColor: "#35e6ac",
      downColor: "#ff6b81",
      borderUpColor: "#35e6ac",
      borderDownColor: "#ff6b81",
      wickUpColor: "rgba(53,230,172,.75)",
      wickDownColor: "rgba(255,107,129,.75)",
      priceLineColor: "rgba(121,212,251,.35)",
    });
    series.setData(
      candles.map((candle) => ({
        time: candle.time as UTCTimestamp,
        open: candle.open,
        high: candle.high,
        low: candle.low,
        close: candle.close,
      })),
    );

    if (showVolume) {
      const volume = chart.addHistogramSeries({
        priceFormat: { type: "volume" },
        priceScaleId: "volume",
        lastValueVisible: false,
        priceLineVisible: false,
      });
      volume.priceScale().applyOptions({
        scaleMargins: { top: 0.8, bottom: 0 },
      });
      volume.setData(
        candles.map((candle) => ({
          time: candle.time as UTCTimestamp,
          value: candle.volume,
          color: candle.close >= candle.open ? "rgba(53,230,172,.28)" : "rgba(255,107,129,.28)",
        })),
      );
    }

    overlays.forEach((overlay) => {
      const line = chart.addLineSeries({
        color: overlay.color,
        lineWidth: 1,
        priceLineVisible: false,
        lastValueVisible: false,
        crosshairMarkerVisible: false,
      });
      line.setData(
        overlay.data.map((point) => ({
          time: point.time as UTCTimestamp,
          value: point.value,
        })),
      );
    });

    chart.timeScale().fitContent();

    const observer = new ResizeObserver(() => {
      chart.applyOptions({ width: element.clientWidth });
    });
    observer.observe(element);

    return () => {
      observer.disconnect();
      chart.remove();
    };
  }, [candles, height, overlays, showVolume]);

  if (candles.length === 0) {
    return (
      <div className="empty-state" style={{ minHeight: height }}>
        <span>No candles returned for this symbol and timeframe.</span>
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      <div ref={container} style={{ width: "100%", height }} />
      {overlays.length > 0 && (
        <div style={{ display: "flex", gap: 14, flexWrap: "wrap", padding: "0 4px", fontSize: 10.5, color: "var(--muted)" }}>
          {overlays.map((overlay) => (
            <span key={overlay.label} style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
              <i style={{ width: 10, height: 2, background: overlay.color, display: "inline-block" }} />
              {overlay.label}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

export function seriesToOverlay(label: string, color: string, points: SeriesPoint[] | undefined): Overlay | null {
  if (!points || points.length === 0) return null;
  const data = points
    .map((point) => ({ time: Math.floor(new Date(point.time).getTime() / 1000), value: point.value }))
    .filter((point) => Number.isFinite(point.time) && Number.isFinite(point.value));
  if (data.length === 0) return null;
  return { label, color, data };
}
