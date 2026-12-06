import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Activity, Layers, RefreshCw, Ruler, Sparkles, Waves } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { PriceChart, seriesToOverlay } from "../components/PriceChart";
import {
  Badge,
  Card,
  CardHead,
  EmptyState,
  ErrorNote,
  Field,
  InlineStat,
  PageHeader,
  Spinner,
  Stat,
  StatusBadge,
} from "../components/ui";
import { money, number, pct } from "../lib/format";

const TIMEFRAMES = ["1m", "5m", "15m", "1h", "4h", "1d", "1w", "1M"];

function indicatorTone(signal: string): "positive" | "negative" | "neutral" {
  if (signal === "bullish") return "positive";
  if (signal === "bearish") return "negative";
  return "neutral";
}

export function Technical() {
  const [params, setParams] = useSearchParams();
  const [symbol, setSymbol] = useState((params.get("symbol") ?? "AAPL").toUpperCase());
  const [timeframe, setTimeframe] = useState(params.get("timeframe") ?? "1d");

  const chart = useApi((signal) => api.chart(symbol, timeframe, 320, signal), [symbol, timeframe]);
  const indicators = useApi((signal) => api.indicators(symbol, timeframe, signal), [symbol, timeframe]);
  const patterns = useApi((signal) => api.patterns(symbol, timeframe, signal), [symbol, timeframe]);

  const overlays = useMemo(() => {
    const series = indicators.data?.series;
    if (!series) return [];
    return [
      seriesToOverlay("EMA 20", "#79d4fb", series.ema20),
      seriesToOverlay("EMA 50", "#a78bfa", series.ema50),
      seriesToOverlay("VWAP", "#f2c45a", series.vwap),
    ].filter((overlay): overlay is NonNullable<typeof overlay> => Boolean(overlay));
  }, [indicators.data]);

  const update = (nextSymbol: string, nextTimeframe = timeframe) => {
    setSymbol(nextSymbol.toUpperCase());
    setTimeframe(nextTimeframe);
    setParams({ symbol: nextSymbol.toUpperCase(), timeframe: nextTimeframe });
  };

  const summary = indicators.data?.summary ?? {};
  const signals = indicators.data?.signals ?? [];
  const bullish = signals.filter((signal) => signal.signal === "bullish").length;
  const bearish = signals.filter((signal) => signal.signal === "bearish").length;
  const prefix = indicators.data?.is_demo || patterns.data?.is_demo || chart.data?.is_demo;

  return (
    <>
      <PageHeader
        eyebrow="Technical lab"
        title="Indicators & patterns"
        description="The same deterministic engine used by the AI pipeline. No model output is involved on this page."
        actions={
          <>
            <Link className="btn" to={`/analysis?symbol=${encodeURIComponent(symbol)}`}><Sparkles size={14} /> Full AI analysis</Link>
            <button
              className="btn"
              onClick={() => {
                void chart.refresh();
                void indicators.refresh();
                void patterns.refresh();
              }}
            >
              <RefreshCw size={14} /> Refresh
            </button>
          </>
        }
      />

      <Card>
        <div className="card-pad" style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "flex-end" }}>
          <Field label="Symbol" style={{ flex: "1 1 220px" }}>
            <input
              className="input mono"
              value={symbol}
              onChange={(event) => setSymbol(event.target.value.toUpperCase())}
              onBlur={() => update(symbol)}
              onKeyDown={(event) => {
                if (event.key === "Enter") update(symbol);
              }}
            />
          </Field>
          <Field label="Timeframe" style={{ flex: "0 1 140px" }}>
            <select className="select" value={timeframe} onChange={(event) => update(symbol, event.target.value)}>
              {TIMEFRAMES.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </Field>
          <div style={{ display: "flex", gap: 6, paddingBottom: 2, flexWrap: "wrap" }}>
            {["SPY", "QQQ", "AAPL", "NVDA", "TSLA", "BTC-USD"].map((ticker) => (
              <button key={ticker} className={`tab ${symbol === ticker ? "active" : ""}`} onClick={() => update(ticker)}>{ticker}</button>
            ))}
          </div>
          <div style={{ marginLeft: "auto", display: "flex", gap: 6, alignItems: "center" }}>
            {prefix ? <Badge tone="warning">DEMO DATA</Badge> : <Badge tone="info">{indicators.data?.source ?? "provider"}</Badge>}
            <Badge tone={indicators.data?.ok ? "positive" : "negative"} dot>{indicators.data?.ok ? "engine ok" : "engine error"}</Badge>
          </div>
        </div>
      </Card>

      <ErrorNote error={indicators.error || chart.error || patterns.error} onRetry={() => { void indicators.refresh(); void chart.refresh(); void patterns.refresh(); }} />

      <div className="grid grid-4" style={{ marginTop: 14 }}>
        <Stat label="Last price" value={money(indicators.data?.price ?? chart.data?.candles?.at(-1)?.close)} icon={Activity} foot={<span className="faint">{symbol} · {timeframe}</span>} />
        <Stat
          label="Trend"
          value={indicators.data?.trend?.label ?? "—"}
          tone={indicators.data?.trend?.direction === "bullish" ? "positive" : indicators.data?.trend?.direction === "bearish" ? "negative" : "neutral"}
          icon={Waves}
          foot={<span className="faint">ADX {number(indicators.data?.trend?.adx)}</span>}
        />
        <Stat label="Bullish signals" value={bullish} tone="positive" icon={Layers} foot={<span className="faint">of {signals.length} indicator groups</span>} />
        <Stat label="Bearish signals" value={bearish} tone="negative" icon={Layers} foot={<span className="faint">of {signals.length} indicator groups</span>} />
      </div>

      <Card style={{ marginTop: 14 }}>
        <CardHead
          title={`${symbol} price structure`}
          subtitle={`${chart.data?.candles?.length ?? 0} candles · EMA 20 / EMA 50 / VWAP overlays`}
          action={<Badge tone="neutral">{timeframe}</Badge>}
        />
        <div className="card-pad">
          {chart.loading && !chart.data ? <Spinner label="Loading candles…" /> : <PriceChart candles={chart.data?.candles ?? []} overlays={overlays} height={360} />}
        </div>
      </Card>

      <div className="split-2" style={{ marginTop: 14 }}>
        <Card>
          <CardHead title="Indicator summary" subtitle="Computed from the latest closed candle" />
          <div className="card-pad grid-3" style={{ display: "grid", gap: 8 }}>
            {Object.entries(summary).map(([key, value]) => (
              <div key={key} style={{ padding: 9, borderRadius: 8, border: "1px solid var(--line-soft)", background: "rgba(255,255,255,.02)" }}>
                <div className="faint" style={{ fontSize: 9, letterSpacing: "0.1em", textTransform: "uppercase" }}>{key.replace(/_/g, " ")}</div>
                <div className="mono" style={{ fontSize: 13, marginTop: 2 }}>
                  {typeof value === "number" ? number(value, Math.abs(value) > 1000 ? 0 : 2) : "—"}
                </div>
              </div>
            ))}
            {Object.keys(summary).length === 0 && <span className="muted" style={{ fontSize: 12 }}>No indicator output.</span>}
          </div>
        </Card>

        <Card>
          <CardHead title="Signal reads" subtitle="Rule-based interpretation per indicator group" />
          <div className="card-pad" style={{ display: "grid", gap: 8 }}>
            {signals.map((signal, index) => (
              <div key={`${signal.indicator}-${index}`} style={{ display: "flex", alignItems: "center", gap: 10, padding: "8px 10px", borderRadius: 8, border: "1px solid var(--line-soft)" }}>
                <Badge tone={indicatorTone(signal.signal)}>{signal.signal}</Badge>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontSize: 11.5, fontWeight: 550 }}>{signal.indicator}</div>
                  <div className="faint" style={{ fontSize: 10.5 }}>{signal.detail}</div>
                </div>
              </div>
            ))}
            {signals.length === 0 && <EmptyState title="No signal reads" />}
          </div>
        </Card>
      </div>

      <div className="split-2" style={{ marginTop: 14 }}>
        <Card>
          <CardHead
            title="Support & resistance"
            subtitle="Clustered swing levels from the analysis window"
            action={<Ruler size={15} style={{ color: "var(--muted)" }} />}
          />
          <div className="card-pad grid-2" style={{ display: "grid", gap: 12 }}>
            <div>
              <div className="field-label" style={{ marginBottom: 6 }}>Support</div>
              {(patterns.data?.support_resistance?.support ?? indicators.data?.levels?.support ?? []).map((level, index) => (
                <div key={`s${index}`} className="kv"><span className="k">S{index + 1}</span><span className="v text-green">{money(level)}</span></div>
              ))}
            </div>
            <div>
              <div className="field-label" style={{ marginBottom: 6 }}>Resistance</div>
              {(patterns.data?.support_resistance?.resistance ?? indicators.data?.levels?.resistance ?? []).map((level, index) => (
                <div key={`r${index}`} className="kv"><span className="k">R{index + 1}</span><span className="v text-red">{money(level)}</span></div>
              ))}
            </div>
          </div>
          <div className="divider" style={{ margin: 0 }} />
          <div className="card-pad">
            <div className="field-label" style={{ marginBottom: 6 }}>Fibonacci retracement</div>
            <div className="grid grid-4" style={{ display: "grid", gap: 6 }}>
              {Object.entries(patterns.data?.fibonacci?.levels ?? indicators.data?.levels?.fibonacci?.levels ?? {}).map(([key, value]) => (
                <div key={key} style={{ display: "flex", justifyContent: "space-between", padding: "5px 8px", borderRadius: 7, background: "rgba(255,255,255,.025)", fontSize: 10.5 }}>
                  <span className="faint">{key}%</span>
                  <span className="mono">{money(value as number)}</span>
                </div>
              ))}
            </div>
          </div>
        </Card>

        <Card>
          <CardHead
            title="Detected patterns"
            subtitle={`Bias: ${patterns.data?.bias ?? "neutral"} · ${patterns.data?.bullish_count ?? 0} bullish / ${patterns.data?.bearish_count ?? 0} bearish`}
            action={<Badge tone={patterns.data?.bias === "bullish" ? "positive" : patterns.data?.bias === "bearish" ? "negative" : "neutral"}>{patterns.data?.bias ?? "neutral"}</Badge>}
          />
          <div className="card-pad" style={{ display: "grid", gap: 9 }}>
            {(patterns.data?.combined ?? []).map((pattern, index) => (
              <div key={`${pattern.name}-${index}`} style={{ padding: 10, borderRadius: 9, border: "1px solid var(--line-soft)" }}>
                <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                  <strong style={{ fontSize: 12 }}>{pattern.name}</strong>
                  <div style={{ display: "flex", gap: 5 }}>
                    <Badge tone={pattern.type === "candlestick" ? "info" : "violet"}>{pattern.type}</Badge>
                    <Badge tone={pattern.direction === "bullish" ? "positive" : pattern.direction === "bearish" ? "negative" : "neutral"}>{pattern.direction}</Badge>
                  </div>
                </div>
                <div className="faint" style={{ fontSize: 10.5, marginTop: 4 }}>{pattern.description}</div>
                <div className="mono" style={{ fontSize: 10, color: "var(--muted)", marginTop: 4 }}>confidence {(pattern.confidence * 100).toFixed(0)}%</div>
              </div>
            ))}
            {(patterns.data?.combined ?? []).length === 0 && (
              <EmptyState
                icon={Layers}
                title="No formations detected"
                message="Pattern detection requires a clean, confirmed formation. An empty result is a valid outcome."
              />
            )}
          </div>
        </Card>
      </div>

      <div style={{ display: "flex", gap: 8, marginTop: 14, flexWrap: "wrap" }}>
        <InlineStat label="Candles" value={indicators.data?.candles ?? 0} />
        <InlineStat label="Last timestamp" value={indicators.data?.last_timestamp ? new Date(indicators.data.last_timestamp).toLocaleDateString() : "—"} />
        <InlineStat label="Detected count" value={patterns.data?.combined?.length ?? 0} />
        <InlineStat label="Trend direction" value={indicators.data?.trend?.direction ?? "—"} tone={indicators.data?.trend?.direction === "bullish" ? "var(--green)" : indicators.data?.trend?.direction === "bearish" ? "var(--red)" : undefined} />
        <InlineStat label="Price change" value={pct(chart.data?.candles?.length ? ((chart.data.candles.at(-1)!.close - chart.data.candles.at(-2)!.close) / chart.data.candles.at(-2)!.close) * 100 : null)} />
      </div>
    </>
  );
}
