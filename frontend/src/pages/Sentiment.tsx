import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, RefreshCw, Smile, Sparkles } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { DistributionBar, PercentLine } from "../components/charts";
import {
  Badge,
  Card,
  CardHead,
  EmptyState,
  ErrorNote,
  Field,
  InlineStat,
  KV,
  PageHeader,
  Spinner,
  Stat,
} from "../components/ui";
import { number } from "../lib/format";

export function Sentiment() {
  const { notify } = useApp();
  const instruments = useApi((signal) => api.instruments(signal), []);
  const [symbol, setSymbol] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const sentiment = useApi(
    (signal) => api.sentiment({ symbol: symbol || undefined }, signal),
    [symbol],
    { interval: 45000 },
  );

  const data = sentiment.data;
  const history = useMemo(() => (data?.history ?? []).map((point: Record<string, any>) => point.score * 100), [data]);
  const labelTone = data?.label === "bullish" ? "positive" : data?.label === "bearish" ? "negative" : "neutral";

  const refresh = async () => {
    setRefreshing(true);
    try {
      const result = await api.refreshSentiment(symbol || undefined);
      notify("Sentiment snapshot stored", `${result.sample_size ?? 0} headlines scored · ${result.label}`, "info");
      await sentiment.refresh();
    } catch (cause) {
      notify("Sentiment refresh failed", cause instanceof Error ? cause.message : "Request failed", "negative");
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="Deterministic scoring"
        title="Sentiment"
        description="A lexicon model scores only stored headlines with identified sources. It is a descriptive signal, not a forecast, and may disagree with price structure."
        actions={
          <>
            <Link className="btn" to="/news">Newsroom</Link>
            <button className="btn btn-primary" onClick={() => void refresh()} disabled={refreshing}>
              {refreshing ? <Spinner /> : <RefreshCw size={14} />} Snapshot now
            </button>
          </>
        }
      />

      <ErrorNote error={sentiment.error} onRetry={() => void sentiment.refresh()} />

      <Card>
        <div className="card-pad" style={{ display: "flex", gap: 10, alignItems: "flex-end", flexWrap: "wrap" }}>
          <Field label="Scope" style={{ flex: "1 1 240px" }}>
            <select className="select" value={symbol} onChange={(event) => setSymbol(event.target.value)}>
              <option value="">All tracked headlines</option>
              {(instruments.data?.instruments ?? []).map((instrument) => (
                <option key={instrument.symbol} value={instrument.symbol}>{instrument.symbol} — {instrument.name}</option>
              ))}
            </select>
          </Field>
          <Link className="btn" to={`/analysis?symbol=${symbol || "NVDA"}`}><Sparkles size={14} /> Analyse {symbol || "a symbol"}</Link>
          <div style={{ marginLeft: "auto", display: "flex", gap: 6, alignItems: "center" }}>
            <Badge tone={labelTone === "positive" ? "positive" : labelTone === "negative" ? "negative" : "neutral"}>{data?.label ?? "neutral"}</Badge>
            <Badge tone="info">{data?.source ?? "lexicon"}</Badge>
          </div>
        </div>
      </Card>

      {data && (
        <>
          <div className="grid grid-4" style={{ marginTop: 14 }}>
            <Stat label="Score" value={number(data.score, 3)} tone={data.score > 0.1 ? "positive" : data.score < -0.1 ? "negative" : "neutral"} icon={Smile} foot={<span className="faint">range −1 to +1</span>} />
            <Stat label="Sample size" value={data.sample_size} foot={<span className="faint">stored headlines</span>} />
            <Stat label="Confidence" value={`${(data.confidence * 100).toFixed(0)}%`} foot={<span className="faint">coverage-weighted</span>} />
            <Stat
              label="Conflict flag"
              value={data.conflicting ? "DIVERGENT" : "ALIGNED"}
              tone={data.conflicting ? "warning" : "positive"}
              icon={AlertTriangle}
              foot={<span className="faint">{data.conflicting ? "bullish/bearish mix" : "no sharp split"}</span>}
            />
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead title="Headline distribution" subtitle={`${data.positive} positive · ${data.neutral} neutral · ${data.negative} negative`} />
              <div className="card-pad">
                <div style={{ display: "flex", alignItems: "baseline", gap: 12, marginBottom: 10 }}>
                  <span className="mono" style={{ fontSize: 32 }}>{number(data.score, 2)}</span>
                  <Badge tone={labelTone === "positive" ? "positive" : labelTone === "negative" ? "negative" : "neutral"}>{data.label}</Badge>
                </div>
                <DistributionBar positive={data.positive} neutral={data.neutral} negative={data.negative} />
                <div className="grid grid-3" style={{ marginTop: 12, gap: 8 }}>
                  <InlineStat label="Positive" value={data.positive} tone="var(--green)" />
                  <InlineStat label="Neutral" value={data.neutral} />
                  <InlineStat label="Negative" value={data.negative} tone="var(--red)" />
                </div>
                <div className="note" style={{ marginTop: 12 }}>{data.note ?? "Scores are derived from stored headline text only."}</div>
              </div>
            </Card>

            <Card>
              <CardHead title="Score history" subtitle="Captured sentiment snapshots" action={<Badge tone="neutral">{history.length} points</Badge>} />
              <div className="card-pad">
                {history.length > 1 ? (
                  <PercentLine data={history} height={240} color="#79d4fb" />
                ) : (
                  <EmptyState title="Not enough history" message="Store more snapshots over time to build a sentiment trend." />
                )}
              </div>
            </Card>
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead title="Scored headlines" subtitle="Each item keeps its source and publication time" />
              <div className="card-pad" style={{ display: "flex", flexDirection: "column", gap: 9 }}>
                {(data.items ?? []).map((item: Record<string, any>, index: number) => (
                  <a key={index} href={item.url} target="_blank" rel="noreferrer" style={{ padding: 10, borderRadius: 9, border: "1px solid var(--line-soft)" }}>
                    <div style={{ display: "flex", gap: 6, alignItems: "center", marginBottom: 3 }}>
                      <Badge tone={item.sentiment === "bullish" ? "positive" : item.sentiment === "bearish" ? "negative" : "neutral"}>{item.sentiment}</Badge>
                      {item.symbol && <Badge tone="info">{item.symbol}</Badge>}
                      <span className="faint" style={{ fontSize: 10 }}>{item.source}</span>
                    </div>
                    <div style={{ fontSize: 11.5 }}>{item.headline}</div>
                  </a>
                ))}
                {(data.items ?? []).length === 0 && (
                  <EmptyState icon={Smile} title="No headlines scored" message="Fetch provider headlines first, then store a snapshot." />
                )}
              </div>
            </Card>

            <Card>
              <CardHead title="How to read this" subtitle="Limits of headline sentiment" />
              <div className="card-pad" style={{ display: "grid", gap: 10, fontSize: 11.5, color: "var(--muted)" }}>
                <div><strong style={{ color: "var(--text)" }}>Descriptive, not predictive.</strong> A positive score does not imply a BUY.</div>
                <div><strong style={{ color: "var(--text)" }}>Small samples are noisy.</strong> Five headlines cannot represent market positioning.</div>
                <div><strong style={{ color: "var(--text)" }}>Headline-only.</strong> The scorer does not read full articles or track revisions.</div>
                <div><strong style={{ color: "var(--text)" }}>Conflicts matter.</strong> A divergent mix is shown as a warning rather than averaged away.</div>
                <div className="note"><AlertTriangle size={13} /> The signal validator treats sentiment as one input among trend, momentum, volume and patterns.</div>
                <div className="kv"><span className="k">Scope</span><span className="v">{symbol || "all tracked"}</span></div>
                <div className="kv"><span className="k">Label tone</span><span className="v">{data.label}</span></div>
              </div>
            </Card>
          </div>

          <div className="grid grid-3" style={{ marginTop: 14 }}>
            <InlineStat label="Scope" value={symbol || "All tracked"} />
            <InlineStat label="Snapshots" value={data.history?.length ?? 0} />
            <InlineStat label="Source" value={data.source ?? "lexicon"} />
          </div>
        </>
      )}
    </>
  );
}
