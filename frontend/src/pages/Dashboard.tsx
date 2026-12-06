import { useMemo } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  Activity,
  ArrowDownRight,
  ArrowUpRight,
  BrainCircuit,
  Cpu,
  Newspaper,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Wallet,
  Zap,
} from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { EquityChart } from "../components/charts";
import { QuoteTable, SignalTable, SourceBadge } from "../components/tables";
import {
  Badge,
  Card,
  CardHead,
  EmptyState,
  ErrorNote,
  KV,
  LoadingBlock,
  PageHeader,
  Spinner,
  Stat,
  StatusBadge,
} from "../components/ui";
import { compact, money, pct, pnlClass, timeAgo, titleCase } from "../lib/format";

export function Dashboard() {
  const navigate = useNavigate();
  const { notify } = useApp();
  const dashboard = useApi((signal) => api.dashboard(signal), [], { interval: 20000 });
  const data = dashboard.data;

  const equityData = useMemo(() => {
    const curve = data?.portfolio.equity_curve ?? [];
    return curve.map((point) => ({
      label: new Date(point.time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      equity: point.equity,
    }));
  }, [data]);

  const runningAgents = (data?.agents ?? []).filter((agent) => agent.status === "RUNNING");
  const topAgent = runningAgents[0] ?? data?.agents?.[0];

  const defaultSymbol = data?.watchlist?.[0]?.symbol ?? "AAPL";

  if (dashboard.loading && !data) {
    return (
      <>
        <PageHeader eyebrow="Command center" title="Market intelligence dashboard" description="Loading live state from the local backend." />
        <div className="grid grid-5">
          {Array.from({ length: 5 }).map((_, index) => (
            <div key={index} className="card stat-card"><div className="skeleton" style={{ height: 60 }} /></div>
          ))}
        </div>
        <div style={{ marginTop: 14 }}><Card><LoadingBlock label="Fetching quotes, portfolio and agents…" /></Card></div>
      </>
    );
  }

  return (
    <>
      <PageHeader
        eyebrow="Command center"
        title="Market intelligence dashboard"
        description={
          <>
            Local multi-agent analysis over delayed public data. Every trade is simulated.
            {data && (
              <span className="faint"> Snapshot {timeAgo(data.generated_at)}.</span>
            )}
          </>
        }
        actions={
          <>
            <button className="btn" onClick={() => void dashboard.refresh()} disabled={dashboard.refreshing}>
              {dashboard.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
            <button className="btn btn-primary" onClick={() => navigate(`/analysis?symbol=${defaultSymbol}`)}>
              <Sparkles size={14} /> Run full analysis
            </button>
          </>
        }
      />

      <ErrorNote error={dashboard.error} onRetry={() => void dashboard.refresh()} />

      {data && (
        <>
          <div className="grid grid-5" style={{ marginTop: dashboard.error ? 12 : 0 }}>
            <Stat
              label="Paper equity"
              value={money(data.portfolio.equity)}
              icon={Wallet}
              foot={
                <>
                  <span className={pnlClass(data.portfolio.total_return_pct)}>{pct(data.portfolio.total_return_pct)}</span>
                  <span className="faint">all-time</span>
                </>
              }
            />
            <Stat
              label="Unrealised P&L"
              value={money(data.portfolio.unrealized_pnl)}
              tone={data.portfolio.unrealized_pnl >= 0 ? "positive" : "negative"}
              icon={Activity}
              foot={<span className="faint">{data.portfolio.open_positions} open positions</span>}
            />
            <Stat
              label="Active signals"
              value={data.ai.signals.active}
              icon={Zap}
              foot={<span className="faint">{data.ai.signals.total} generated total</span>}
            />
            <Stat
              label="Agents running"
              value={`${data.ai.agents_running}/${data.ai.agents_total}`}
              icon={BrainCircuit}
              tone="warning"
              foot={<span className="faint">{runningAgents.length > 0 ? "Swarm is active" : "Swarm idle"}</span>}
            />
            <Stat
              label="Model queue"
              value={data.ai.model.queue_depth}
              icon={Cpu}
              tone={data.ai.model.queue_depth > 0 ? "warning" : "positive"}
              foot={<span className="faint mono">{data.ai.model.model}</span>}
            />
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead
                title="Paper equity curve"
                subtitle="Captured from the simulated portfolio ledger"
                action={<Badge tone="info">SIMULATED</Badge>}
              />
              <div className="card-pad">
                <EquityChart data={equityData} height={248} />
                <div className="grid grid-3" style={{ marginTop: 12, gap: 8 }}>
                  <div>
                    <div className="field-label">Cash</div>
                    <div className="mono" style={{ fontSize: 14 }}>{money(data.portfolio.cash)}</div>
                  </div>
                  <div>
                    <div className="field-label">Invested</div>
                    <div className="mono" style={{ fontSize: 14 }}>{money(data.portfolio.invested_value)}</div>
                  </div>
                  <div>
                    <div className="field-label">Realised P&L</div>
                    <div className={`mono ${pnlClass(data.portfolio.realized_pnl)}`} style={{ fontSize: 14 }}>
                      {money(data.portfolio.realized_pnl)}
                    </div>
                  </div>
                </div>
              </div>
            </Card>

            <Card>
              <CardHead
                title="Agent swarm"
                subtitle={runningAgents.length > 0 ? `${runningAgents.length} specialists working now` : "All specialists idle"}
                action={<Link className="btn btn-sm" to="/agents">Open</Link>}
              />
              <div className="card-pad" style={{ display: "flex", flexDirection: "column", gap: 9 }}>
                {(data.agents ?? []).slice(0, 6).map((agent) => (
                  <div key={agent.id} style={{ display: "flex", alignItems: "center", gap: 10 }}>
                    <span className={`agent-avatar ${agent.status === "RUNNING" ? "running" : agent.status === "FAILED" ? "failed" : ""}`}>
                      {agent.id}
                    </span>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontSize: 11.5, fontWeight: 550 }}>{agent.name}</div>
                      <div className="faint" style={{ fontSize: 10 }}>
                        {agent.current_task ?? titleCase(agent.role)} · {agent.runs} runs
                      </div>
                    </div>
                    <StatusBadge status={agent.status} />
                  </div>
                ))}
                {data.agents.length === 0 && <EmptyState title="No agents seeded" />}
                {topAgent && (
                  <div className="divider" style={{ margin: "4px 0" }} />
                )}
                {topAgent && (
                  <KV k="Total completed tasks" v={data.agents.reduce((sum, agent) => sum + agent.runs, 0)} />
                )}
              </div>
            </Card>
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead
                title="Benchmark indices"
                subtitle={data.market_summary.note}
                action={<SourceBadge source={data.market_summary.source} />}
              />
              <div className="card-pad" style={{ display: "grid", gap: 8 }}>
                {data.market_summary.indices.map((index) => (
                  <div
                    key={index.symbol}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      padding: "9px 10px",
                      borderRadius: 9,
                      border: "1px solid var(--line-soft)",
                      background: "rgba(255,255,255,.02)",
                    }}
                  >
                    <div>
                      <div style={{ fontSize: 12, fontWeight: 600 }}>{index.name}</div>
                      <div className="faint mono" style={{ fontSize: 10 }}>{index.symbol}</div>
                    </div>
                    <div style={{ textAlign: "right" }}>
                      <div className="mono" style={{ fontSize: 14 }}>{money(index.price)}</div>
                      <div className={`mono ${pnlClass(index.change_pct)}`} style={{ fontSize: 10.5 }}>
                        {pct(index.change_pct)}
                      </div>
                    </div>
                  </div>
                ))}
                {data.market_summary.indices.length === 0 && <EmptyState title="No index quotes available" />}
              </div>
            </Card>

            <Card>
              <CardHead title="Movers" subtitle="Top gainers and losers from the active universe" />
              <div className="card-pad" style={{ display: "grid", gap: 14 }}>
                <div>
                  <div className="field-label" style={{ marginBottom: 6 }}>Gainers</div>
                  {data.market_summary.gainers.slice(0, 4).map((row) => (
                    <Link key={row.symbol} to={`/analysis?symbol=${row.symbol}`} className="mover-row">
                      <span style={{ fontWeight: 600 }}>{row.symbol}</span>
                      <span className="mono">{money(row.price)}</span>
                      <span className="mono text-green"><ArrowUpRight size={12} /> {pct(row.change_pct)}</span>
                    </Link>
                  ))}
                </div>
                <div>
                  <div className="field-label" style={{ marginBottom: 6 }}>Losers</div>
                  {data.market_summary.losers.slice(0, 4).map((row) => (
                    <Link key={row.symbol} to={`/analysis?symbol=${row.symbol}`} className="mover-row">
                      <span style={{ fontWeight: 600 }}>{row.symbol}</span>
                      <span className="mono">{money(row.price)}</span>
                      <span className="mono text-red"><ArrowDownRight size={12} /> {pct(row.change_pct)}</span>
                    </Link>
                  ))}
                </div>
              </div>
            </Card>
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead
                title="Latest signals"
                subtitle="Validated candidates from the supervisor pipeline"
                action={<Link className="btn btn-sm" to="/signals">All signals</Link>}
              />
              <SignalTable signals={data.signals.slice(0, 6)} compactView />
            </Card>

            <Card>
              <CardHead
                title="Watchlist"
                subtitle={`${data.watchlist.length} tracked instruments`}
                action={<Link className="btn btn-sm" to="/watchlist">Manage</Link>}
              />
              {data.watchlist.length > 0 ? (
                <QuoteTable rows={data.watchlist.slice(0, 6)} showVolume={false} />
              ) : (
                <EmptyState
                  title="Watchlist is empty"
                  message="Add instruments from the Markets page to track them here."
                  action={<Link className="btn btn-sm" to="/markets">Browse markets</Link>}
                />
              )}
            </Card>
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead
                title="Market headlines"
                subtitle="Stored provider headlines, never generated"
                action={<Link className="btn btn-sm" to="/news">Newsroom</Link>}
              />
              <div className="card-pad" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {data.news.slice(0, 5).map((item) => (
                  <div key={item.id} style={{ borderBottom: "1px solid var(--line-soft)", paddingBottom: 9 }}>
                    <div style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 2 }}>
                      <Badge tone={item.sentiment === "bullish" ? "positive" : item.sentiment === "bearish" ? "negative" : "neutral"}>
                        {item.symbol ?? "MARKET"}
                      </Badge>
                      <span className="faint" style={{ fontSize: 10 }}>{item.source} · {timeAgo(item.published_at)}</span>
                    </div>
                    <a href={item.url} target="_blank" rel="noreferrer" style={{ fontSize: 12 }}>
                      {item.headline}
                    </a>
                  </div>
                ))}
                {data.news.length === 0 && (
                  <EmptyState
                    icon={Newspaper}
                    title="No headlines stored"
                    message="Refresh the newsroom to pull current provider headlines."
                    action={<Link className="btn btn-sm" to="/news">Open newsroom</Link>}
                  />
                )}
              </div>
            </Card>

            <Card>
              <CardHead title="System posture" subtitle="Local runtime and data integrity" />
              <div className="card-pad">
                <KV k="AI model" v={data.ai.model.model} />
                <KV k="FAST requests" v={data.ai.model.fast_requests} />
                <KV k="DEEP requests" v={data.ai.model.deep_requests} />
                <KV k="Model errors" v={data.ai.model.errors} tone={data.ai.model.errors > 0 ? "var(--red)" : undefined} />
                <KV k="Last model success" v={data.ai.model.last_success ? timeAgo(data.ai.model.last_success) : "—"} />
                <KV k="Paper trading" v={data.portfolio.halted ? "HALTED" : "ACTIVE"} tone={data.portfolio.halted ? "var(--amber)" : "var(--green)"} />
                <KV k="Execution" v="SIMULATED · long-only" />
                <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 12, padding: 10, borderRadius: 9, background: "var(--green-soft)", border: "1px solid rgba(53,230,172,.18)" }}>
                  <ShieldCheck size={15} style={{ color: "var(--green)", flexShrink: 0 }} />
                  <span style={{ fontSize: 11, color: "#b6f5df" }}>
                    Risk limits are deterministic and enforced by the backend. The LLM cannot approve or execute trades.
                  </span>
                </div>
              </div>
            </Card>
          </div>

          <div style={{ marginTop: 14, display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", color: "var(--faint)", fontSize: 10.5 }}>
            <Badge tone="neutral">NO LIVE TRADING</Badge>
            <Badge tone="neutral">NO FAKE PRICES</Badge>
            <Badge tone="neutral">LOCAL INFERENCE</Badge>
            <span>Quotes may be delayed. DEMO rows are explicitly labelled. Nothing here is investment advice.</span>
            <button className="btn btn-ghost btn-sm" style={{ marginLeft: "auto" }} onClick={() => notify("Diagnostics", "Open Monitoring for runtime health and logs.", "info")}>
              Diagnostics
            </button>
          </div>
        </>
      )}
    </>
  );
}
