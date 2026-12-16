import { useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { FlaskConical, Play, RefreshCw, X } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { EquityChart, MetricBars, PercentLine } from "../components/charts";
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
  StatusBadge,
} from "../components/ui";
import type { BacktestRun } from "../types";
import { dateTime, money, number, pct } from "../lib/format";
import { TIMEFRAMES } from "../lib/timeframes";

export function Backtesting() {
  const [params] = useSearchParams();
  const { notify } = useApp();
  const strategies = useApi((signal) => api.strategies(signal), []);
  const instruments = useApi((signal) => api.instruments(signal), []);
  const runs = useApi((signal) => api.backtestRuns(signal), [], { interval: 45000 });

  const [strategySlug, setStrategySlug] = useState(params.get("strategy") ?? "ema-crossover");
  const [symbol, setSymbol] = useState("AAPL");
  const [timeframe, setTimeframe] = useState("1d");
  const [initialCapital, setInitialCapital] = useState("100000");
  const [feesBps, setFeesBps] = useState("5");
  const [slippageBps, setSlippageBps] = useState("2");
  const [riskPct, setRiskPct] = useState("1");
  const [stopAtr, setStopAtr] = useState("1.5");
  const [riskReward, setRiskReward] = useState("2");
  const [holdingBars, setHoldingBars] = useState("60");
  const [minConfidence, setMinConfidence] = useState("0.5");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<BacktestRun | null>(null);
  const [detail, setDetail] = useState<Record<string, any> | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);

  useEffect(() => {
    const slug = params.get("strategy");
    if (slug) setStrategySlug(slug);
  }, [params]);

  const run = async (event: React.FormEvent) => {
    event.preventDefault();
    setRunning(true);
    setError(null);
    try {
      const payload = {
        strategy_slug: strategySlug,
        symbol,
        timeframe,
        initial_capital: Number(initialCapital),
        fees_bps: Number(feesBps),
        slippage_bps: Number(slippageBps),
        risk_per_trade_pct: Number(riskPct),
        stop_atr_mult: Number(stopAtr),
        risk_reward: Number(riskReward),
        max_holding_bars: Number(holdingBars),
        min_confidence: Number(minConfidence),
      };
      const response = await api.backtestRun(payload);
      setResult(response);
      notify(
        "Backtest complete",
        `${response.strategy} on ${response.symbol} · ${response.metrics?.total_trades ?? 0} trades · return ${pct(response.metrics?.total_return_pct)}`,
        "positive",
      );
      await runs.refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Backtest failed");
    } finally {
      setRunning(false);
    }
  };

  const openRun = async (id: number) => {
    setDetailLoading(true);
    setDetail({ id });
    try {
      setDetail(await api.backtestRunDetail(id));
    } catch (cause) {
      setDetail({ id, error: cause instanceof Error ? cause.message : "Could not load run" });
    } finally {
      setDetailLoading(false);
    }
  };

  const curve = useMemo(() => {
    const values = result?.metrics?.equity_curve ?? [];
    return values.map((value, index) => ({ label: String(index), equity: value }));
  }, [result]);

  const drawdown = result?.metrics?.drawdown_curve ?? [];

  return (
    <>
      <PageHeader
        eyebrow="Research lab"
        title="Backtesting"
        description="Long-only event backtests: decision at bar close, fill at the next bar open, intrabar stop and target checks, explicit fees and slippage."
        actions={
          <button className="btn" onClick={() => void runs.refresh()} disabled={runs.refreshing}>
            {runs.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh runs
          </button>
        }
      />

      <div className="split-wide">
        <Card>
          <CardHead title="Run configuration" subtitle="Candles are loaded from the provider or labelled DEMO fallback" action={<Badge tone="warning">RESEARCH ONLY</Badge>} />
          <form className="card-pad" onSubmit={run} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <ErrorNote error={error} />
            <div className="form-grid">
              <Field label="Strategy">
                <select className="select" value={strategySlug} onChange={(event) => setStrategySlug(event.target.value)}>
                  {(strategies.data?.strategies ?? []).map((strategy) => (
                    <option key={strategy.slug} value={strategy.slug}>{strategy.name}</option>
                  ))}
                </select>
              </Field>
              <Field label="Symbol">
                <select className="select" value={symbol} onChange={(event) => setSymbol(event.target.value)}>
                  {(instruments.data?.instruments ?? []).map((instrument) => (
                    <option key={instrument.symbol} value={instrument.symbol}>{instrument.symbol}</option>
                  ))}
                </select>
              </Field>
              <Field label="Timeframe">
                <select className="select" value={timeframe} onChange={(event) => setTimeframe(event.target.value)}>
                  {TIMEFRAMES.map((value) => <option key={value} value={value}>{value}</option>)}
                </select>
              </Field>
              <Field label="Initial capital"><input className="input mono" type="number" min="1000" value={initialCapital} onChange={(event) => setInitialCapital(event.target.value)} /></Field>
              <Field label="Fees (bps)"><input className="input mono" type="number" min="0" max="200" value={feesBps} onChange={(event) => setFeesBps(event.target.value)} /></Field>
              <Field label="Slippage (bps)"><input className="input mono" type="number" min="0" max="200" value={slippageBps} onChange={(event) => setSlippageBps(event.target.value)} /></Field>
              <Field label="Risk per trade %"><input className="input mono" type="number" step="0.1" min="0.1" max="10" value={riskPct} onChange={(event) => setRiskPct(event.target.value)} /></Field>
              <Field label="Stop ATR multiple"><input className="input mono" type="number" step="0.1" min="0.1" max="10" value={stopAtr} onChange={(event) => setStopAtr(event.target.value)} /></Field>
              <Field label="Risk / reward"><input className="input mono" type="number" step="0.1" min="0.1" max="10" value={riskReward} onChange={(event) => setRiskReward(event.target.value)} /></Field>
              <Field label="Max holding bars"><input className="input mono" type="number" step="1" min="1" max="500" value={holdingBars} onChange={(event) => setHoldingBars(event.target.value)} /></Field>
              <Field label="Min confidence"><input className="input mono" type="number" step="0.05" min="0" max="1" value={minConfidence} onChange={(event) => setMinConfidence(event.target.value)} /></Field>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <button className="btn btn-primary" type="submit" disabled={running}>
                {running ? <Spinner /> : <Play size={14} />} {running ? "Running backtest…" : "Run backtest"}
              </button>
              <span className="faint" style={{ fontSize: 10.5, alignSelf: "center" }}>
                Decisions use closed bars only. No look-ahead.
              </span>
            </div>
          </form>
        </Card>

        <Card>
          <CardHead title="Methodology" subtitle="How the simulator treats signals" />
          <div className="card-pad" style={{ display: "grid", gap: 10, fontSize: 11.5, color: "var(--muted)" }}>
            <div><strong style={{ color: "var(--text)" }}>Long-only.</strong> SELL candidates are ignored; there is no shorting.</div>
            <div><strong style={{ color: "var(--text)" }}>Next-bar fills.</strong> A signal produced at bar close is entered at the next bar open.</div>
            <div><strong style={{ color: "var(--text)" }}>Intrabar exits.</strong> Stop is checked before target on each bar for a conservative bias.</div>
            <div><strong style={{ color: "var(--text)" }}>Costs.</strong> Fees and slippage are applied on entry and exit.</div>
            <div><strong style={{ color: "var(--text)" }}>Position sizing.</strong> Quantity is solved from the ATR stop distance and risk budget.</div>
            <div className="note warn">Backtests are approximate. Delayed data, gaps and limited history all reduce realism. Past performance does not predict future results.</div>
          </div>
        </Card>
      </div>

      {result && (
        <>
          <div className="grid grid-5" style={{ marginTop: 14 }}>
            <InlineStat label="Total return" value={pct(result.metrics?.total_return_pct)} tone={(result.metrics?.total_return_pct ?? 0) >= 0 ? "var(--green)" : "var(--red)"} />
            <InlineStat label="Trades" value={result.metrics?.total_trades ?? 0} />
            <InlineStat label="Win rate" value={pct(result.metrics?.win_rate_pct)} />
            <InlineStat label="Max drawdown" value={pct(-Math.abs(result.metrics?.max_drawdown_pct ?? 0))} tone="var(--red)" />
            <InlineStat label="Sharpe" value={number(result.metrics?.sharpe_ratio)} />
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead
                title={`${result.symbol} · ${result.strategy}`}
                subtitle={`${result.timeframe} · ${result.candles} candles · ${result.source}`}
                action={<Badge tone={result.is_demo ? "warning" : "info"}>{result.is_demo ? "DEMO DATA" : "PROVIDER"}</Badge>}
              />
              <div className="card-pad">
                <EquityChart data={curve} height={260} />
              </div>
            </Card>
            <Card>
              <CardHead title="Drawdown profile" subtitle="Percentage below running peak" action={<Badge tone="negative">RISK</Badge>} />
              <div className="card-pad">
                <PercentLine data={drawdown} invert height={260} />
              </div>
            </Card>
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead title="Performance detail" subtitle="Completed backtest metrics" />
              <div className="card-pad grid-2" style={{ display: "grid", gap: "0 18px" }}>
                <div>
                  <KV k="Initial capital" v={money(result.metrics?.initial_capital)} />
                  <KV k="Final equity" v={money(result.metrics?.final_equity)} />
                  <KV k="Gross profit" v={money(result.metrics?.gross_profit)} />
                  <KV k="Gross loss" v={money(result.metrics?.gross_loss)} />
                  <KV k="Profit factor" v={result.metrics?.profit_factor === null ? "—" : number(result.metrics?.profit_factor)} />
                  <KV k="Expectancy" v={money(result.metrics?.expectancy)} />
                </div>
                <div>
                  <KV k="Winning / losing" v={`${result.metrics?.winning_trades ?? 0} / ${result.metrics?.losing_trades ?? 0}`} />
                  <KV k="Average win" v={money(result.metrics?.average_win)} />
                  <KV k="Average loss" v={money(result.metrics?.average_loss)} />
                  <KV k="Annualised return" v={pct(result.metrics?.annualized_return_pct)} />
                  <KV k="Sortino" v={number(result.metrics?.sortino_ratio)} />
                  <KV k="Period" v={`${dateTime(result.first_timestamp)} → ${dateTime(result.last_timestamp)}`} />
                </div>
              </div>
              <div className="card-pad" style={{ paddingTop: 0 }}>
                <div className="note">{result.disclaimer}</div>
              </div>
            </Card>
            <Card>
              <CardHead title="Trade distribution" subtitle="Return contribution per closed trade" />
              <div className="card-pad">
                {(result.trades ?? []).length === 0 ? (
                  <EmptyState icon={FlaskConical} title="No trades" message="The strategy produced no entries in this window." />
                ) : (
                  <MetricBars
                    data={(result.trades ?? []).map((trade, index) => ({
                      name: String(index + 1),
                      value: ((trade.pnl ?? 0) / (result.metrics?.initial_capital ?? 100000)) * 100,
                    }))}
                    height={220}
                  />
                )}
              </div>
              <div className="divider" style={{ margin: 0 }} />
              <div className="table-wrap" style={{ maxHeight: 220, overflowY: "auto" }}>
                <table className="table">
                  <thead><tr><th>Entry</th><th>Exit</th><th className="num">P&L</th><th>Reason</th></tr></thead>
                  <tbody>
                    {(result.trades ?? []).map((trade, index) => (
                      <tr key={index}>
                        <td className="faint" style={{ fontSize: 10 }}>{dateTime(trade.entry_time)}</td>
                        <td className="faint" style={{ fontSize: 10 }}>{dateTime(trade.exit_time)}</td>
                        <td className={`num ${trade.pnl >= 0 ? "text-green" : "text-red"}`}>{money(trade.pnl)}</td>
                        <td className="faint" style={{ fontSize: 10 }}>{trade.reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          </div>
        </>
      )}

      <Card style={{ marginTop: 14 }}>
        <CardHead title="Run history" subtitle="Persisted backtest runs with their metrics" action={<Badge tone="neutral">{runs.data?.runs?.length ?? 0} runs</Badge>} />
        <ErrorNote error={runs.error} onRetry={() => void runs.refresh()} />
        {(runs.data?.runs ?? []).length === 0 ? (
          <EmptyState title="No backtests yet" message="Configure a run above to persist the first result." />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>ID</th><th>Symbol</th><th>Strategy</th><th>TF</th><th>Status</th><th className="num">Trades</th><th className="num">Return</th><th className="num">Max DD</th><th className="num">Created</th><th /></tr>
              </thead>
              <tbody>
                {(runs.data?.runs ?? []).map((row) => (
                  <tr key={row.id}>
                    <td className="mono">#{row.id}</td>
                    <td style={{ fontWeight: 600 }}>{row.symbol}</td>
                    <td className="faint" style={{ fontSize: 10.5 }}>{row.strategy}</td>
                    <td>{row.timeframe}</td>
                    <td><StatusBadge status={row.status} /></td>
                    <td className="num">{row.metrics?.total_trades ?? "—"}</td>
                    <td className={`num ${(row.metrics?.total_return_pct ?? 0) >= 0 ? "text-green" : "text-red"}`}>{pct(row.metrics?.total_return_pct)}</td>
                    <td className="num text-red">{pct(-Math.abs(row.metrics?.max_drawdown_pct ?? 0))}</td>
                    <td className="num faint" style={{ fontSize: 10 }}>{dateTime(row.created_at)}</td>
                    <td><button className="btn btn-sm" onClick={() => void openRun(row.id)}>Open</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      {detail && (
        <>
          <div className="drawer-backdrop" onClick={() => setDetail(null)} />
          <aside className="drawer">
            <div className="drawer-head">
              <div>
                <div className="card-subtitle">Backtest run #{detail.id}</div>
                <div style={{ fontSize: 15, fontWeight: 650 }}>{detail.run?.parameters?.strategy_slug ?? "run detail"}</div>
              </div>
              <button className="btn btn-ghost btn-icon" onClick={() => setDetail(null)}><X size={16} /></button>
            </div>
            <div className="drawer-body">
              {detailLoading && <Spinner label="Loading run…" />}
              {detail.error && <ErrorNote error={detail.error} />}
              {detail.run && (
                <>
                  <div className="grid grid-2" style={{ gap: 8 }}>
                    <InlineStat label="Status" value={detail.run.status} />
                    <InlineStat label="Timeframe" value={detail.run.timeframe} />
                    <InlineStat label="Initial capital" value={money(detail.run.initial_capital)} />
                    <InlineStat label="Fees" value={`${detail.run.fees_bps} bps`} />
                    <InlineStat label="Slippage" value={`${detail.run.slippage_bps} bps`} />
                    <InlineStat label="Trades" value={detail.trades?.length ?? 0} />
                  </div>
                  <div className="divider" />
                  <div className="table-wrap">
                    <table className="table">
                      <thead><tr><th>Entry</th><th>Exit</th><th className="num">P&L</th><th>Reason</th></tr></thead>
                      <tbody>
                        {(detail.trades ?? []).map((trade: Record<string, any>) => (
                          <tr key={trade.id}>
                            <td className="faint" style={{ fontSize: 10 }}>{dateTime(trade.entry_time)}</td>
                            <td className="faint" style={{ fontSize: 10 }}>{dateTime(trade.exit_time)}</td>
                            <td className={`num ${trade.pnl >= 0 ? "text-green" : "text-red"}`}>{money(trade.pnl)}</td>
                            <td className="faint" style={{ fontSize: 10 }}>{trade.reason}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <details style={{ marginTop: 12 }}>
                    <summary className="faint" style={{ fontSize: 10.5, cursor: "pointer" }}>Raw metrics</summary>
                    <pre className="mono" style={{ fontSize: 9.5, whiteSpace: "pre-wrap", color: "var(--muted)", marginTop: 6 }}>
                      {JSON.stringify(detail.run.metrics, null, 2)}
                    </pre>
                  </details>
                </>
              )}
            </div>
          </aside>
        </>
      )}
    </>
  );
}
