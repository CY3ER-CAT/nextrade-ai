import { useState } from "react";
import { Link } from "react-router-dom";
import { ExternalLink, Newspaper, RefreshCw, Search } from "lucide-react";
import { api } from "../services/api";
import { useApi, useDebounced } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { DistributionBar } from "../components/charts";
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
} from "../components/ui";
import { dateTime, timeAgo, truncate } from "../lib/format";

export function News() {
  const { notify } = useApp();
  const [symbol, setSymbol] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const debounced = useDebounced(symbol, 400);
  const news = useApi(
    (signal) => api.news({ symbol: debounced || undefined, limit: 100 }, signal),
    [debounced],
    { interval: 60000 },
  );

  const items = news.data?.items ?? [];
  const bullish = items.filter((item) => item.sentiment === "bullish").length;
  const bearish = items.filter((item) => item.sentiment === "bearish").length;
  const neutral = items.filter((item) => item.sentiment === "neutral").length;
  const sources = [...new Set(items.map((item) => item.source))];
  const symbols = [...new Set(items.map((item) => item.symbol).filter(Boolean))];

  const refresh = async () => {
    setRefreshing(true);
    try {
      const result = await api.refreshNews(symbol || undefined);
      notify("News refreshed", `${result.stored ?? result.count ?? "New"} headlines stored from the provider.`, "positive");
      await news.refresh();
    } catch (cause) {
      notify("News refresh failed", cause instanceof Error ? cause.message : "Request failed", "negative");
    } finally {
      setRefreshing(false);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="Headline intelligence"
        title="Newsroom"
        description="Headlines, sources and publication times are preserved exactly as returned by the provider. No synthetic or invented stories."
        actions={
          <>
            <button className="btn" onClick={() => void news.refresh()} disabled={news.refreshing}>
              {news.refreshing ? <Spinner /> : <RefreshCw size={14} />} Reload stored
            </button>
            <button className="btn btn-primary" onClick={() => void refresh()} disabled={refreshing}>
              {refreshing ? <Spinner /> : <Newspaper size={14} />} Fetch from provider
            </button>
          </>
        }
      />

      <ErrorNote error={news.error} onRetry={() => void news.refresh()} />

      <div className="grid grid-4" style={{ marginTop: 14 }}>
        <Stat label="Headlines" value={items.length} icon={Newspaper} foot={<span className="faint">{sources.length} sources</span>} />
        <Stat label="Bullish" value={bullish} tone="positive" foot={<span className="faint">lexicon score</span>} />
        <Stat label="Bearish" value={bearish} tone="negative" foot={<span className="faint">lexicon score</span>} />
        <Stat label="Neutral" value={neutral} foot={<span className="faint">no strong signal</span>} />
      </div>

      <Card style={{ marginTop: 14 }}>
        <div className="card-pad" style={{ display: "flex", gap: 10, alignItems: "flex-end", flexWrap: "wrap" }}>
          <Field label="Filter symbol" style={{ flex: "1 1 220px" }}>
            <div style={{ position: "relative" }}>
              <Search size={14} style={{ position: "absolute", left: 10, top: "50%", transform: "translateY(-50%)", color: "var(--faint)" }} />
              <input className="input" style={{ paddingLeft: 32 }} value={symbol} onChange={(event) => setSymbol(event.target.value.toUpperCase())} placeholder="All symbols" />
            </div>
          </Field>
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", paddingBottom: 2 }}>
            {symbols.slice(0, 12).map((ticker) => (
              <button key={ticker} className={`tab ${symbol === ticker ? "active" : ""}`} onClick={() => setSymbol(symbol === ticker ? "" : ticker ?? "")}>
                {ticker}
              </button>
            ))}
          </div>
          <div style={{ marginLeft: "auto", minWidth: 200 }}>
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 10.5, color: "var(--muted)", marginBottom: 4 }}>
              <span>Sentiment mix</span><span className="mono">{items.length} items</span>
            </div>
            <DistributionBar positive={bullish} neutral={neutral} negative={bearish} />
          </div>
        </div>
      </Card>

      <div className="grid grid-2" style={{ marginTop: 14 }}>
        {items.map((item) => (
          <Card key={item.id}>
            <div className="card-pad" style={{ display: "flex", flexDirection: "column", gap: 8, minHeight: 150 }}>
              <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
                {item.symbol && <Badge tone="info">{item.symbol}</Badge>}
                <Badge tone={item.sentiment === "bullish" ? "positive" : item.sentiment === "bearish" ? "negative" : "neutral"}>{item.sentiment}</Badge>
                <span className="faint" style={{ fontSize: 10 }}>{item.source} · {timeAgo(item.published_at)}</span>
                {item.is_demo && <Badge tone="warning">DEMO</Badge>}
              </div>
              <a href={item.url} target="_blank" rel="noreferrer" style={{ fontSize: 13, fontWeight: 550, lineHeight: 1.45 }}>
                {item.headline}
              </a>
              {item.summary && <p className="muted" style={{ margin: 0, fontSize: 11 }}>{truncate(item.summary, 190)}</p>}
              <div style={{ marginTop: "auto", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <span className="faint mono" style={{ fontSize: 9.5 }}>{dateTime(item.published_at)}</span>
                <a className="btn btn-ghost btn-sm" href={item.url} target="_blank" rel="noreferrer"><ExternalLink size={12} /> Open source</a>
              </div>
            </div>
          </Card>
        ))}
      </div>

      {items.length === 0 && !news.loading && (
        <Card style={{ marginTop: 14 }}>
          <EmptyState
            icon={Newspaper}
            title="No stored headlines"
            message="Run a provider fetch to populate the newsroom. Stored headlines are reused by the analysis pipeline and sentiment page."
            action={<button className="btn btn-primary btn-sm" onClick={() => void refresh()}>Fetch headlines</button>}
          />
        </Card>
      )}

      <Card style={{ marginTop: 14 }}>
        <CardHead title="Sources & coverage" subtitle="Sourced from the configured provider only" action={<Badge tone="neutral">{sources.length} sources</Badge>} />
        <div className="card-pad" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {sources.map((source) => <Badge key={source} tone="neutral">{source}</Badge>)}
          {sources.length === 0 && <span className="muted" style={{ fontSize: 12 }}>No sources yet.</span>}
        </div>
        <div className="card-pad" style={{ paddingTop: 0 }}>
          <div className="note">
            Headlines are provider data. Sentiment is a deterministic lexicon score over the stored text; it is not a prediction and can conflict with the technical trend.
          </div>
        </div>
      </Card>

      <div className="grid grid-3" style={{ marginTop: 14 }}>
        <InlineStat label="Tracked symbols" value={symbols.length} />
        <InlineStat label="Latest story" value={items[0] ? timeAgo(items[0].published_at) : "—"} />
        <InlineStat label="Earliest story" value={items.length ? timeAgo(items[items.length - 1].published_at) : "—"} />
      </div>
    </>
  );
}
