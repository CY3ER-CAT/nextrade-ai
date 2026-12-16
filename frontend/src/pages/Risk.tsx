import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { AlertTriangle, Gauge, RefreshCw, Save, ShieldAlert, ShieldCheck, SlidersHorizontal } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import {
  Badge,
  Card,
  CardHead,
  ErrorNote,
  Field,
  InlineStat,
  KV,
  PageHeader,
  Progress,
  Spinner,
  Stat,
} from "../components/ui";
import { money, number, pct } from "../lib/format";

interface LimitForm {
  max_risk_per_trade_pct: string;
  max_daily_loss_pct: string;
  max_drawdown_pct: string;
  max_open_positions: string;
  max_exposure_pct: string;
  max_concentration_pct: string;
  max_leverage: string;
}

const EMPTY: LimitForm = {
  max_risk_per_trade_pct: "1",
  max_daily_loss_pct: "2",
  max_drawdown_pct: "10",
  max_open_positions: "5",
  max_exposure_pct: "60",
  max_concentration_pct: "25",
  max_leverage: "1",
};

export function Risk() {
  const { notify } = useApp();
  const risk = useApi((signal) => api.riskStatus(signal), [], { interval: 20000 });
  const [form, setForm] = useState<LimitForm>(EMPTY);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    if (risk.data && !dirty) {
      setForm({
        max_risk_per_trade_pct: String(risk.data.limits.max_risk_per_trade_pct ?? 1),
        max_daily_loss_pct: String(risk.data.limits.max_daily_loss_pct ?? 2),
        max_drawdown_pct: String(risk.data.limits.max_drawdown_pct ?? 10),
        max_open_positions: String(risk.data.limits.max_open_positions ?? 5),
        max_exposure_pct: String(risk.data.limits.max_exposure_pct ?? 60),
        max_concentration_pct: String(risk.data.limits.max_concentration_pct ?? 25),
        max_leverage: String(risk.data.limits.max_leverage ?? 1),
      });
    }
  }, [risk.data, dirty]);

  const update = (key: keyof LimitForm, value: string) => {
    setForm((current) => ({ ...current, [key]: value }));
    setDirty(true);
  };

  const save = async (event: React.FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await api.updateRiskLimits(
        Object.fromEntries(Object.entries(form).map(([key, value]) => [key, Number(value)])),
      );
      notify("Risk limits updated", "New limits apply to subsequent pre-trade checks.", "positive");
      setDirty(false);
      await risk.refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not update limits");
    } finally {
      setSaving(false);
    }
  };

  const current = risk.data?.current;
  const limits = risk.data?.limits;

  return (
    <>
      <PageHeader
        eyebrow="Deterministic guardrails"
        title="Risk control"
        description="The risk engine is authoritative. It sizes positions and blocks orders before the simulator runs. No model output can override it."
        actions={
          <>
            <Link className="btn" to="/paper">Paper desk</Link>
            <button className="btn" onClick={() => void risk.refresh()} disabled={risk.refreshing}>
              {risk.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
          </>
        }
      />

      <ErrorNote error={risk.error} onRetry={() => void risk.refresh()} />

      {risk.data && current && limits && (
        <>
          <div className="grid grid-4" style={{ marginTop: 14 }}>
            <Stat
              label="Drawdown"
              value={pct(-Math.abs(current.drawdown_pct))}
              tone={current.drawdown_pct > limits.max_drawdown_pct * 0.7 ? "negative" : "positive"}
              icon={Gauge}
              progress={(current.drawdown_pct / limits.max_drawdown_pct) * 100}
              foot={<span className="faint">limit {pct(-Math.abs(limits.max_drawdown_pct))}</span>}
            />
            <Stat
              label="Exposure"
              value={pct(current.exposure_pct)}
              tone={current.exposure_pct > limits.max_exposure_pct * 0.8 ? "warning" : "positive"}
              progress={(current.exposure_pct / limits.max_exposure_pct) * 100}
              foot={<span className="faint">limit {pct(limits.max_exposure_pct)}</span>}
            />
            <Stat
              label="Open positions"
              value={`${current.open_positions}/${limits.max_open_positions}`}
              tone={current.open_positions >= limits.max_open_positions ? "negative" : "positive"}
              progress={(current.open_positions / limits.max_open_positions) * 100}
              foot={<span className="faint">capacity used</span>}
            />
            <Stat
              label="Daily loss budget"
              value={money(current.daily_loss_limit)}
              tone={current.daily_pnl < 0 ? "warning" : "positive"}
              foot={<span className={`faint ${current.daily_pnl < 0 ? "text-red" : ""}`}>day P&L {money(current.daily_pnl)}</span>}
            />
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead
                title="Live limit utilisation"
                subtitle="Measured against the current account state"
                action={<Badge tone={risk.data.halted ? "warning" : "positive"} dot>{risk.data.halted ? "HALTED" : "ACTIVE"}</Badge>}
              />
              <div className="card-pad" style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                <div>
                  <Progress value={(current.risk_pct ?? 0) > 0 ? (current.risk_pct / limits.max_risk_per_trade_pct) * 100 : 0} label={`Risk per trade · limit ${limits.max_risk_per_trade_pct}%`} />
                  <div className="faint" style={{ fontSize: 10, marginTop: 3 }}>Applies to each new BUY; sizing is solved from stop distance.</div>
                </div>
                <div>
                  <Progress value={(Math.abs(Math.min(0, current.daily_pnl)) / Math.max(1, current.daily_loss_limit)) * 100} label={`Daily loss · limit ${limits.max_daily_loss_pct}%`} tone="warn" />
                  <div className="faint" style={{ fontSize: 10, marginTop: 3 }}>Realised + unrealised loss for the current session.</div>
                </div>
                <div>
                  <Progress value={(current.drawdown_pct / limits.max_drawdown_pct) * 100} label={`Drawdown · limit ${limits.max_drawdown_pct}%`} tone="danger" />
                  <div className="faint" style={{ fontSize: 10, marginTop: 3 }}>Peak equity {money(current.peak_equity)} · current {money(current.equity)}.</div>
                </div>
                <div>
                  <Progress value={(current.exposure_pct / limits.max_exposure_pct) * 100} label={`Exposure · limit ${limits.max_exposure_pct}%`} />
                  <div className="faint" style={{ fontSize: 10, marginTop: 3 }}>Invested notional divided by equity.</div>
                </div>
                <div>
                  <Progress value={(current.concentration_pct / limits.max_concentration_pct) * 100} label={`Concentration · limit ${limits.max_concentration_pct}%`} />
                  <div className="faint" style={{ fontSize: 10, marginTop: 3 }}>Largest single position as a share of equity.</div>
                </div>
                <div>
                  <Progress value={(current.leverage / limits.max_leverage) * 100} label={`Leverage · limit ${limits.max_leverage}x`} />
                </div>
              </div>
            </Card>

            <Card>
              <CardHead title="Account snapshot" subtitle="Computed from the paper ledger" action={<ShieldCheck size={15} style={{ color: "var(--green)" }} />} />
              <div className="card-pad">
                <KV k="Equity" v={money(current.equity)} />
                <KV k="Cash" v={money(current.cash)} />
                <KV k="Peak equity" v={money(current.peak_equity)} />
                <KV k="Drawdown" v={pct(-Math.abs(current.drawdown_pct))} tone="var(--red)" />
                <KV k="Exposure" v={pct(current.exposure_pct)} />
                <KV k="Concentration" v={pct(current.concentration_pct)} />
                <KV k="Leverage" v={`${number(current.leverage, 3)}x`} />
                <KV k="Rejected orders" v={current.rejected_trades} tone={current.rejected_trades > 0 ? "var(--amber)" : undefined} />
                <KV k="Trading state" v={risk.data.halted ? "HALTED" : "ACTIVE"} tone={risk.data.halted ? "var(--amber)" : "var(--green)"} />
                <div className="note" style={{ marginTop: 12 }}>
                  <ShieldAlert size={13} /> {risk.data.enforcement}
                </div>
              </div>
            </Card>
          </div>

          <div className="split-2" style={{ marginTop: 14 }}>
            <Card>
              <CardHead title="Stop-loss coverage" subtitle="Every open long should have an invalidation level" />
              <div className="card-pad">
                {risk.data.stop_loss_coverage.length === 0 ? (
                  <div className="muted" style={{ fontSize: 12 }}>No open positions.</div>
                ) : (
                  risk.data.stop_loss_coverage.map((row) => (
                    <div key={row.symbol} className="kv">
                      <span className="k">{row.symbol}</span>
                      <span className="v">
                        {row.has_stop ? <Badge tone="positive">{money(row.stop_loss)}</Badge> : <Badge tone="warning">NO STOP</Badge>}
                      </span>
                    </div>
                  ))
                )}
              </div>
            </Card>

            <Card>
              <CardHead title="Edit limits" subtitle="Changes are audited and affect subsequent evaluations" action={<SlidersHorizontal size={15} style={{ color: "var(--muted)" }} />} />
              <form className="card-pad" onSubmit={save} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                <ErrorNote error={error} />
                <div className="form-grid">
                  <Field label="Risk per trade %"><input className="input mono" type="number" step="0.1" min="0.1" max="20" value={form.max_risk_per_trade_pct} onChange={(event) => update("max_risk_per_trade_pct", event.target.value)} /></Field>
                  <Field label="Daily loss %"><input className="input mono" type="number" step="0.1" min="0.1" max="50" value={form.max_daily_loss_pct} onChange={(event) => update("max_daily_loss_pct", event.target.value)} /></Field>
                  <Field label="Max drawdown %"><input className="input mono" type="number" step="0.1" min="1" max="100" value={form.max_drawdown_pct} onChange={(event) => update("max_drawdown_pct", event.target.value)} /></Field>
                  <Field label="Max open positions"><input className="input mono" type="number" step="1" min="1" max="100" value={form.max_open_positions} onChange={(event) => update("max_open_positions", event.target.value)} /></Field>
                  <Field label="Max exposure %"><input className="input mono" type="number" step="1" min="1" max="100" value={form.max_exposure_pct} onChange={(event) => update("max_exposure_pct", event.target.value)} /></Field>
                  <Field label="Max concentration %"><input className="input mono" type="number" step="1" min="1" max="100" value={form.max_concentration_pct} onChange={(event) => update("max_concentration_pct", event.target.value)} /></Field>
                  <Field label="Max leverage"><input className="input mono" type="number" step="0.1" min="0.1" max="10" value={form.max_leverage} onChange={(event) => update("max_leverage", event.target.value)} /></Field>
                </div>
                <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <button className="btn btn-primary" type="submit" disabled={saving || !dirty}>
                    {saving ? <Spinner /> : <Save size={14} />} Save limits
                  </button>
                  {dirty && <span className="faint" style={{ fontSize: 10.5 }}>Unsaved changes</span>}
                </div>
              </form>
            </Card>
          </div>

          <div className="grid grid-4" style={{ marginTop: 14 }}>
            <InlineStat label="Suggested risk budget" value={money(current.equity * limits.max_risk_per_trade_pct / 100)} />
            <InlineStat label="Max notional at concentration" value={money(current.equity * limits.max_concentration_pct / 100)} />
            <InlineStat label="Exposure headroom" value={money(Math.max(0, current.equity * limits.max_exposure_pct / 100 - (current.equity - current.cash)))} />
            <InlineStat label="Account state" value={risk.data.halted ? "HALTED" : "ACTIVE"} tone={risk.data.halted ? "var(--amber)" : "var(--green)"} />
          </div>

          <div className="note warn" style={{ marginTop: 14 }}>
            <AlertTriangle size={13} /> Tightening limits is always safe. Loosening them increases simulated risk; the backend validates ranges and records every change in the audit log.
          </div>
        </>
      )}
    </>
  );
}
