import { CheckCircle2, ShieldAlert, XCircle } from "lucide-react";
import { Badge, Card, CardHead } from "./ui";
import { money, pnlClass } from "../lib/format";

export interface ScorecardRow {
  name: string;
  trades: number;
  win_rate_pct: number;
  net_pnl: number;
  profit_factor: number | null;
  average_pnl: number;
}

export interface ScorecardData {
  by_strategy: ScorecardRow[];
  by_symbol: ScorecardRow[];
  readiness: {
    ready: boolean;
    summary: string;
    checks: Array<{ name: string; value: string | number | null; need: string; passed: boolean }>;
  };
}

function BreakdownTable({ title, rows }: { title: string; rows: ScorecardRow[] }) {
  return (
    <Card>
      <CardHead title={title} subtitle="Closed paper trades, profit after fees" />
      {rows.length === 0 ? (
        <p className="faint" style={{ fontSize: 13 }}>No closed trades yet.</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Name</th>
                <th className="num">Trades</th>
                <th className="num">Win rate</th>
                <th className="num">Net profit</th>
                <th className="num">Profit factor</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.name}>
                  <td style={{ fontWeight: 600 }}>{row.name}</td>
                  <td className="num mono">{row.trades}</td>
                  <td className="num mono">{row.win_rate_pct.toFixed(1)}%</td>
                  <td className={`num mono ${pnlClass(row.net_pnl)}`}>{money(row.net_pnl)}</td>
                  <td className="num mono">{row.profit_factor == null ? "—" : row.profit_factor.toFixed(2)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  );
}

/** Real-money readiness gate plus per-strategy and per-asset results. */
export function Scorecard({ data }: { data: ScorecardData }) {
  const { readiness } = data;
  return (
    <>
      <Card style={{ marginTop: 14 }}>
        <CardHead
          title="Ready for real money?"
          subtitle="Every check must pass on paper first. These rules never loosen themselves."
          action={<Badge tone={readiness.ready ? "positive" : "warning"}>{readiness.ready ? "ALL CHECKS PASS" : "NOT YET"}</Badge>}
        />
        <p style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 10 }}>
          {readiness.ready ? <CheckCircle2 size={16} className="text-green" /> : <ShieldAlert size={16} className="text-amber" />}
          {readiness.summary}
        </p>
        <div className="table-wrap">
          <table className="table">
            <tbody>
              {readiness.checks.map((check) => (
                <tr key={check.name}>
                  <td style={{ width: 24 }}>
                    {check.passed ? <CheckCircle2 size={15} className="text-green" /> : <XCircle size={15} className="text-red" />}
                  </td>
                  <td style={{ fontWeight: 600 }}>{check.name}</td>
                  <td className="mono">{check.value ?? "—"}</td>
                  <td className="faint">need {check.need}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      <div className="grid grid-2" style={{ marginTop: 14 }}>
        <BreakdownTable title="By strategy" rows={data.by_strategy} />
        <BreakdownTable title="By asset" rows={data.by_symbol} />
      </div>
    </>
  );
}
