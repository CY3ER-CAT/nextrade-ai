import { useState } from "react";
import { Link } from "react-router-dom";
import { Filter, Plus, RefreshCw, Search, Star } from "lucide-react";
import { api } from "../services/api";
import { useApi, useDebounced } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { QuoteTable, SourceBadge } from "../components/tables";
import { Badge, Card, CardHead, ErrorNote, Field, PageHeader, Spinner, Stat } from "../components/ui";
import { compact, money } from "../lib/format";

const ASSET_CLASSES = ["", "STOCK", "ETF", "INDEX", "CRYPTO", "FOREX"];

export function Markets() {
  const { notify } = useApp();
  const [assetClass, setAssetClass] = useState("");
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState("symbol");
  const [adding, setAdding] = useState<string | null>(null);
  const debouncedSearch = useDebounced(search, 350);

  const markets = useApi(
    (signal) => api.markets({ asset_class: assetClass || undefined, search: debouncedSearch || undefined, sort, limit: 200 }, signal),
    [assetClass, debouncedSearch, sort],
  );

  const rows = markets.data?.rows ?? [];
  const gainers = rows.filter((row) => (row.change_pct ?? 0) > 0).length;
  const losers = rows.filter((row) => (row.change_pct ?? 0) < 0).length;
  const demo = rows.filter((row) => row.is_demo).length;

  const addToWatchlist = async (symbol: string) => {
    setAdding(symbol);
    try {
      await api.addWatchlist(symbol);
      notify("Watchlist updated", `${symbol} added to your watchlist.`, "positive");
    } catch (error) {
      notify("Could not add symbol", error instanceof Error ? error.message : "Request failed", "negative");
    } finally {
      setAdding(null);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="Market universe"
        title="Markets"
        description="Delayed public quotes from the configured provider. Symbols with no provider data fall back to clearly labelled DEMO candles."
        actions={
          <>
            <Link className="btn" to="/watchlist"><Star size={14} /> Watchlist</Link>
            <button className="btn" onClick={() => void markets.refresh()} disabled={markets.refreshing}>
              {markets.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
          </>
        }
      />

      <ErrorNote error={markets.error} onRetry={() => void markets.refresh()} />

      <div className="grid grid-4" style={{ marginTop: 14 }}>
        <Stat label="Instruments" value={rows.length} icon={Filter} foot={<span className="faint">active universe</span>} />
        <Stat label="Advancing" value={gainers} tone="positive" foot={<span className="faint">positive change today</span>} />
        <Stat label="Declining" value={losers} tone="negative" foot={<span className="faint">negative change today</span>} />
        <Stat
          label="Demo-labelled"
          value={demo}
          tone={demo > 0 ? "warning" : "positive"}
          foot={<span className="faint">{demo > 0 ? "fallback data in use" : "provider data only"}</span>}
        />
      </div>

      <Card style={{ marginTop: 14 }}>
        <div className="card-pad" style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "flex-end" }}>
          <Field label="Search" style={{ flex: "1 1 240px" }}>
            <div style={{ position: "relative" }}>
              <Search size={14} style={{ position: "absolute", left: 10, top: "50%", transform: "translateY(-50%)", color: "var(--faint)" }} />
              <input
                className="input"
                style={{ paddingLeft: 32 }}
                placeholder="Symbol or company name"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
              />
            </div>
          </Field>
          <Field label="Asset class" style={{ flex: "0 1 150px" }}>
            <select className="select" value={assetClass} onChange={(event) => setAssetClass(event.target.value)}>
              {ASSET_CLASSES.map((value) => (
                <option key={value || "all"} value={value}>{value || "All classes"}</option>
              ))}
            </select>
          </Field>
          <Field label="Sort by" style={{ flex: "0 1 150px" }}>
            <select className="select" value={sort} onChange={(event) => setSort(event.target.value)}>
              <option value="symbol">Symbol</option>
              <option value="change_pct">Change %</option>
              <option value="price">Price</option>
              <option value="volume">Volume</option>
            </select>
          </Field>
          <div style={{ display: "flex", gap: 8, alignItems: "center", paddingBottom: 2 }}>
            {markets.data?.supported_timeframes?.slice(0, 4).map((timeframe) => (
              <Badge key={timeframe} tone="neutral">{timeframe}</Badge>
            ))}
          </div>
          <div style={{ marginLeft: "auto", display: "flex", gap: 8, alignItems: "center" }}>
            <SourceBadge source={markets.data?.provider?.provider} />
            <Badge tone={markets.data?.provider?.status === "connected" ? "positive" : "warning"} dot>
              {markets.data?.provider?.status ?? "unknown"}
            </Badge>
          </div>
        </div>
        <div className="divider" style={{ margin: 0 }} />
        <QuoteTable rows={rows} showSource onRemove={undefined} />
        <div className="card-pad" style={{ borderTop: "1px solid var(--line-soft)", display: "flex", gap: 18, flexWrap: "wrap", fontSize: 10.5, color: "var(--faint)" }}>
          <span>Updated {markets.data?.updated_at ? new Date(markets.data.updated_at).toLocaleTimeString() : "—"}</span>
          <span>Aggregate volume {compact(rows.reduce((sum, row) => sum + (row.volume ?? 0), 0))}</span>
          <span>Notional {money(rows.reduce((sum, row) => sum + (row.change ?? 0), 0))} net change across rows</span>
        </div>
      </Card>

      <Card style={{ marginTop: 14 }}>
        <CardHead
          title="Quick add to watchlist"
          subtitle="One click adds the instrument and your watchlist refreshes across the terminal."
        />
        <div className="card-pad" style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          {rows.slice(0, 14).map((row) => (
            <button
              key={row.symbol}
              className="btn btn-sm"
              onClick={() => void addToWatchlist(row.symbol)}
              disabled={adding === row.symbol}
            >
              {adding === row.symbol ? <Spinner /> : <Plus size={12} />}
              {row.symbol}
            </button>
          ))}
          {rows.length === 0 && <span className="muted" style={{ fontSize: 12 }}>No symbols matched the current filters.</span>}
        </div>
      </Card>
    </>
  );
}
