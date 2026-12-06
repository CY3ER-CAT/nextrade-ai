import { useMemo, useState } from "react";
import { Download, FileClock, Filter, RefreshCw, Search, X } from "lucide-react";
import { api } from "../services/api";
import { useApi, useDebounced } from "../hooks/useApi";
import { useApp } from "../state/AppState";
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
import { dateTime, timeAgo, titleCase, truncate } from "../lib/format";

interface AuditRecord {
  id: number;
  actor: string;
  action: string;
  entity: string;
  entity_id: number | string | null;
  details: Record<string, any> | null;
  created_at: string;
}

const ACTION_TONE = (action: string): "positive" | "negative" | "warning" | "info" | "neutral" => {
  if (action.includes("reject") || action.includes("block") || action.includes("halt")) return "negative";
  if (action.includes("fill") || action.includes("approve") || action.includes("resume")) return "positive";
  if (action.includes("update") || action.includes("change")) return "warning";
  if (action.includes("analy")) return "info";
  return "neutral";
};

export function Audit() {
  const { notify } = useApp();
  const audit = useApi((signal) => api.audit(500, signal), [], { interval: 30000 });
  const [search, setSearch] = useState("");
  const [action, setAction] = useState("all");
  const [selected, setSelected] = useState<AuditRecord | null>(null);
  const debounced = useDebounced(search, 250);

  const records = (audit.data?.records ?? []) as AuditRecord[];

  const actions = useMemo(() => [...new Set(records.map((record) => record.action))].sort(), [records]);
  const actors = useMemo(() => [...new Set(records.map((record) => record.actor))], [records]);
  const entities = useMemo(() => [...new Set(records.map((record) => record.entity))], [records]);

  const filtered = useMemo(() => {
    const term = debounced.trim().toLowerCase();
    return records.filter((record) => {
      if (action !== "all" && record.action !== action) return false;
      if (!term) return true;
      return (
        String(record.id).includes(term) ||
        record.action.toLowerCase().includes(term) ||
        record.entity.toLowerCase().includes(term) ||
        record.actor.toLowerCase().includes(term) ||
        String(record.entity_id ?? "").toLowerCase().includes(term) ||
        JSON.stringify(record.details ?? {}).toLowerCase().includes(term)
      );
    });
  }, [records, action, debounced]);

  const counts = useMemo(() => {
    const map = new Map<string, number>();
    records.forEach((record) => map.set(record.action, (map.get(record.action) ?? 0) + 1));
    return map;
  }, [records]);

  const exportJson = () => {
    const payload = {
      exported_at: new Date().toISOString(),
      source: "nextrade-audit",
      count: filtered.length,
      records: filtered,
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `nextrade-audit-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-")}.json`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
    notify("Audit exported", `${filtered.length} records written to a local JSON file.`, "info");
  };

  return (
    <>
      <PageHeader
        eyebrow="Immutable trail"
        title="Audit log"
        description="Every state change that matters — fills, rejections, halts, limit updates and analysis events — is appended to the local database. This view is read-only."
        actions={
          <>
            <button className="btn" onClick={() => void audit.refresh()} disabled={audit.refreshing}>
              {audit.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
            <button className="btn btn-primary" onClick={exportJson} disabled={filtered.length === 0}>
              <Download size={14} /> Export filtered
            </button>
          </>
        }
      />

      <ErrorNote error={audit.error} onRetry={() => void audit.refresh()} />

      <div className="grid grid-4" style={{ marginTop: 14 }}>
        <Stat label="Records" value={records.length} icon={FileClock} foot={<span className="faint">retrieved from SQLite</span>} />
        <Stat label="Distinct actions" value={actions.length} icon={Filter} foot={<span className="faint">event types</span>} />
        <Stat label="Actors" value={actors.length} foot={<span className="faint">{actors.join(", ") || "—"}</span>} />
        <Stat label="Entities" value={entities.length} foot={<span className="faint">{entities.slice(0, 4).join(", ") || "—"}</span>} />
      </div>

      <Card style={{ marginTop: 14 }}>
        <div className="card-pad" style={{ display: "flex", gap: 10, alignItems: "flex-end", flexWrap: "wrap" }}>
          <Field label="Search" style={{ flex: "1 1 280px" }}>
            <div style={{ position: "relative" }}>
              <Search size={14} style={{ position: "absolute", left: 10, top: "50%", transform: "translateY(-50%)", color: "var(--faint)" }} />
              <input
                className="input"
                style={{ paddingLeft: 32 }}
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search action, entity, actor, id or details…"
              />
            </div>
          </Field>
          <Field label="Action" style={{ flex: "0 1 220px" }}>
            <select className="select" value={action} onChange={(event) => setAction(event.target.value)}>
              <option value="all">All actions ({records.length})</option>
              {actions.map((value) => (
                <option key={value} value={value}>{value} ({counts.get(value)})</option>
              ))}
            </select>
          </Field>
          <span className="faint" style={{ fontSize: 10.5, paddingBottom: 9 }}>
            {filtered.length} of {records.length} records · newest first
          </span>
        </div>

        <div className="divider" style={{ margin: 0 }} />

        {audit.loading && !audit.data ? (
          <div style={{ padding: 20 }}><Spinner label="Loading audit trail…" /></div>
        ) : filtered.length === 0 ? (
          <EmptyState
            icon={FileClock}
            title={records.length === 0 ? "No audit records" : "No matching records"}
            message={
              records.length === 0
                ? "Actions such as simulated fills, risk rejections and limit changes will be recorded here."
                : "Adjust the search term or action filter to see other events."
            }
          />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>ID</th>
                  <th>When</th>
                  <th>Action</th>
                  <th>Entity</th>
                  <th>Ref</th>
                  <th>Actor</th>
                  <th>Details</th>
                  <th />
                </tr>
              </thead>
              <tbody>
                {filtered.map((record) => (
                  <tr key={record.id} style={{ cursor: "pointer" }} onClick={() => setSelected(record)}>
                    <td className="mono">#{record.id}</td>
                    <td style={{ fontSize: 10.5 }}>
                      <div>{timeAgo(record.created_at)}</div>
                      <div className="faint mono" style={{ fontSize: 9.5 }}>{dateTime(record.created_at)}</div>
                    </td>
                    <td><Badge tone={ACTION_TONE(record.action)}>{record.action}</Badge></td>
                    <td className="faint">{record.entity}</td>
                    <td className="mono faint" style={{ fontSize: 10.5 }}>{record.entity_id ?? "—"}</td>
                    <td className="faint">{record.actor}</td>
                    <td className="faint" style={{ fontSize: 10, maxWidth: 280 }}>
                      {record.details ? truncate(JSON.stringify(record.details), 90) : "—"}
                    </td>
                    <td className="center">
                      <button
                        className="btn btn-sm btn-ghost"
                        onClick={(event) => {
                          event.stopPropagation();
                          setSelected(record);
                        }}
                      >
                        Inspect
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>

      <div className="split-2" style={{ marginTop: 14 }}>
        <Card>
          <CardHead title="Action breakdown" subtitle="Frequency across the retrieved window" />
          <div className="card-pad" style={{ display: "flex", flexDirection: "column", gap: 7 }}>
            {actions.map((value) => {
              const count = counts.get(value) ?? 0;
              const width = records.length ? (count / records.length) * 100 : 0;
              return (
                <button
                  key={value}
                  className="audit-bar"
                  onClick={() => setAction(action === value ? "all" : value)}
                  style={{ width: "100%", textAlign: "left" }}
                >
                  <span style={{ display: "flex", justifyContent: "space-between", fontSize: 10.5, marginBottom: 3 }}>
                    <span>{value}</span><span className="mono faint">{count}</span>
                  </span>
                  <span className="progress"><span style={{ width: `${width}%` }} /></span>
                </button>
              );
            })}
            {actions.length === 0 && <span className="muted" style={{ fontSize: 12 }}>No actions recorded.</span>}
          </div>
        </Card>

        <Card>
          <CardHead title="Why this exists" subtitle="Trust boundaries in the terminal" />
          <div className="card-pad" style={{ display: "grid", gap: 10, fontSize: 11.5, color: "var(--muted)" }}>
            <div><strong style={{ color: "var(--text)" }}>Orders are auditable.</strong> Every simulated fill records symbol, side, quantity, price, fees and slippage.</div>
            <div><strong style={{ color: "var(--text)" }}>Rejections are visible.</strong> Risk-blocked orders leave a reason trail rather than disappearing.</div>
            <div><strong style={{ color: "var(--text)" }}>Limits are tracked.</strong> Changes to risk or runtime settings are appended, not overwritten silently.</div>
            <div><strong style={{ color: "var(--text)" }}>Read-only.</strong> This interface cannot edit or delete audit history.</div>
            <div className="note">Records are stored locally in SQLite. Export produces a JSON file on your machine; nothing is uploaded.</div>
          </div>
        </Card>
      </div>

      <div className="grid grid-4" style={{ marginTop: 14 }}>
        <InlineStat label="Shown" value={filtered.length} />
        <InlineStat label="Newest" value={filtered[0] ? timeAgo(filtered[0].created_at) : "—"} />
        <InlineStat label="Oldest" value={filtered.length ? timeAgo(filtered[filtered.length - 1].created_at) : "—"} />
        <InlineStat label="Filter" value={action === "all" ? "all actions" : action} />
      </div>

      {selected && (
        <>
          <div className="drawer-backdrop" onClick={() => setSelected(null)} />
          <aside className="drawer">
            <div className="drawer-head">
              <div>
                <div className="card-subtitle">Audit record #{selected.id}</div>
                <div style={{ fontSize: 15, fontWeight: 650 }}>{selected.action}</div>
              </div>
              <button className="btn btn-ghost btn-icon" onClick={() => setSelected(null)}><X size={16} /></button>
            </div>
            <div className="drawer-body">
              <div className="grid grid-2" style={{ gap: 8 }}>
                <InlineStat label="Entity" value={selected.entity} />
                <InlineStat label="Entity id" value={selected.entity_id ?? "—"} />
                <InlineStat label="Actor" value={selected.actor} />
                <InlineStat label="Action" value={titleCase(selected.action.replace(/\./g, " "))} />
              </div>
              <div className="divider" />
              <div className="field-label" style={{ marginBottom: 6 }}>Timestamp</div>
              <div className="mono" style={{ fontSize: 11 }}>{dateTime(selected.created_at)}</div>
              <div className="field-label" style={{ marginTop: 14, marginBottom: 6 }}>Details</div>
              <pre className="mono" style={{ fontSize: 10, whiteSpace: "pre-wrap", wordBreak: "break-word", color: "var(--muted)", margin: 0, background: "rgba(3,6,11,.5)", padding: 12, borderRadius: 9 }}>
                {JSON.stringify(selected.details ?? {}, null, 2)}
              </pre>
              <div className="note" style={{ marginTop: 12 }}>
                Audit rows are append-only. This drawer is an inspector, not an editor.
              </div>
            </div>
          </aside>
        </>
      )}
    </>
  );
}
