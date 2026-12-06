import { useState } from "react";
import { Link } from "react-router-dom";
import { Plus, RefreshCw, Star, TrendingDown, TrendingUp } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { QuoteTable } from "../components/tables";
import { Card, CardHead, ErrorNote, Field, PageHeader, Spinner, Stat } from "../components/ui";
import { compact, money, pnlClass } from "../lib/format";

export function Watchlist() {
  const { notify } = useApp();
  const [selected, setSelected] = useState("");
  const [busy, setBusy] = useState(false);
  const watchlist = useApi((signal) => api.watchlist(signal), [], { interval: 45000 });
  const instruments = useApi((signal) => api.instruments(signal), []);

  const rows = watchlist.data?.rows ?? [];
  const gainers = rows.filter((row) => (row.change_pct ?? 0) > 0);
  const losers = rows.filter((row) => (row.change_pct ?? 0) < 0);
  const totalValue = rows.reduce((sum, row) => sum + (row.price ?? 0), 0);

  const add = async (event: React.FormEvent) => {
    event.preventDefault();
    const symbol = selected || instruments.data?.instruments?.[0]?.symbol;
    if (!symbol) return;
    setBusy(true);
    try {
      await api.addWatchlist(symbol);
      setSelected("");
      notify("Watchlist updated", `${symbol} is now tracked.`, "positive");
      await watchlist.refresh();
    } catch (error) {
      notify("Could not add symbol", error instanceof Error ? error.message : "Request failed", "negative");
    } finally {
      setBusy(false);
    }
  };

  const remove = async (symbol: string) => {
    setBusy(true);
    try {
      await api.removeWatchlist(symbol);
      notify("Removed", `${symbol} removed from the watchlist.`, "info");
      await watchlist.refresh();
    } catch (error) {
      notify("Could not remove symbol", error instanceof Error ? error.message : "Request failed", "negative");
    } finally {
      setBusy(false);
    }
  };

  const unwatched = (instruments.data?.instruments ?? []).filter(
    (instrument) => !rows.some((row) => row.symbol === instrument.symbol),
  );

  return (
    <>
      <PageHeader
        eyebrow="Focus list"
        title="Watchlist"
        description="A focused set of instruments used by the dashboard, news refresh and sentiment scans."
        actions={
          <>
            <Link className="btn" to="/markets">Browse markets</Link>
            <button className="btn" onClick={() => void watchlist.refresh()} disabled={watchlist.refreshing}>
              {watchlist.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
          </>
        }
      />

      <ErrorNote error={watchlist.error} onRetry={() => void watchlist.refresh()} />

      <div className="grid grid-4" style={{ marginTop: 14 }}>
        <Stat label="Tracked" value={rows.length} icon={Star} foot={<span className="faint">instruments</span>} />
        <Stat label="Advancing" value={gainers.length} tone="positive" icon={TrendingUp} foot={<span className="faint">positive today</span>} />
        <Stat label="Declining" value={losers.length} tone="negative" icon={TrendingDown} foot={<span className="faint">negative today</span>} />
        <Stat label="Combined last" value={money(totalValue)} foot={<span className="faint">sum of last prices</span>} />
      </div>

      <Card style={{ marginTop: 14 }}>
        <CardHead
          title="Add instrument"
          subtitle="Instruments come from the seeded provider-backed universe."
          action={<Badgeish count={unwatched.length} />}
        />
        <form className="card-pad" onSubmit={add} style={{ display: "flex", gap: 10, alignItems: "flex-end", flexWrap: "wrap" }}>
          <Field label="Instrument" style={{ flex: "1 1 260px" }}>
            <select className="select" value={selected} onChange={(event) => setSelected(event.target.value)}>
              <option value="">Select an instrument…</option>
              {unwatched.map((instrument) => (
                <option key={instrument.symbol} value={instrument.symbol}>
                  {instrument.symbol} — {instrument.name}
                </option>
              ))}
              {unwatched.length === 0 && <option value="">All instruments are already tracked</option>}
            </select>
          </Field>
          <button className="btn btn-primary" type="submit" disabled={busy || unwatched.length === 0}>
            {busy ? <Spinner /> : <Plus size={14} />} Add to watchlist
          </button>
          <div className="faint" style={{ fontSize: 10.5, paddingBottom: 8 }}>
            {instruments.loading ? "Loading instruments…" : `${unwatched.length} available`}
          </div>
        </form>
        <div className="divider" style={{ margin: 0 }} />
        <QuoteTable rows={rows} showVolume onRemove={remove} />
      </Card>

      <div className="split-2" style={{ marginTop: 14 }}>
        <Card>
          <CardHead title="Unrealised focus" subtitle="Changes relative to the previous close" />
          <div className="card-pad" style={{ display: "grid", gap: 8 }}>
            {rows.slice(0, 8).map((row) => (
              <div key={row.symbol} style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10 }}>
                <span style={{ fontWeight: 600, fontSize: 12 }}>{row.symbol}</span>
                <div style={{ flex: 1, height: 5, background: "rgba(255,255,255,.05)", borderRadius: 99, overflow: "hidden" }}>
                  <span
                    style={{
                      display: "block",
                      height: "100%",
                      width: `${Math.min(100, Math.abs(row.change_pct ?? 0) * 14)}%`,
                      background: (row.change_pct ?? 0) >= 0 ? "var(--green)" : "var(--red)",
                      marginLeft: (row.change_pct ?? 0) >= 0 ? 0 : "auto",
                    }}
                  />
                </div>
                <span className={`mono ${pnlClass(row.change_pct)}`} style={{ fontSize: 11.5, width: 68, textAlign: "right" }}>
                  {row.change_pct === null ? "—" : `${(row.change_pct ?? 0) >= 0 ? "+" : ""}${(row.change_pct ?? 0).toFixed(2)}%`}
                </span>
              </div>
            ))}
            {rows.length === 0 && <span className="muted" style={{ fontSize: 12 }}>Add instruments to see relative movement.</span>}
          </div>
        </Card>
        <Card>
          <CardHead title="Watchlist notes" subtitle="How this list is used" />
          <div className="card-pad" style={{ fontSize: 12, color: "var(--muted)", display: "grid", gap: 10 }}>
            <p style={{ margin: 0 }}>
              The watchlist drives the dashboard quote strip, the default news refresh and the sentiment scan.
              Removing a symbol never deletes stored headlines or signals.
            </p>
            <p style={{ margin: 0 }}>
              Provider quotes can be delayed outside market hours. If a symbol has no provider series, charts fall back to
              synthetic candles marked <strong style={{ color: "var(--amber)" }}>DEMO DATA</strong>.
            </p>
            <div className="kv"><span className="k">Combined volume</span><span className="v">{compact(rows.reduce((sum, row) => sum + (row.volume ?? 0), 0))}</span></div>
            <div className="kv"><span className="k">Combined change</span><span className="v">{money(rows.reduce((sum, row) => sum + (row.change ?? 0), 0))}</span></div>
          </div>
        </Card>
      </div>
    </>
  );
}

function Badgeish({ count }: { count: number }) {
  return <span className="badge badge-neutral">{count} available</span>;
}
