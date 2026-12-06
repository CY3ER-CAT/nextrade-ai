import { useState } from "react";
import { Link } from "react-router-dom";
import { Activity, AlertTriangle, BrainCircuit, CheckCircle2, Clock, Cpu, RefreshCw, Sparkles, X } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import {
  Badge,
  Card,
  CardHead,
  EmptyState,
  ErrorNote,
  InlineStat,
  PageHeader,
  Spinner,
  Stat,
  StatusBadge,
  Tabs,
} from "../components/ui";
import type { Agent, AgentTask } from "../types";
import { dateTime, duration, timeAgo, titleCase } from "../lib/format";

export function Agents() {
  const agents = useApi((signal) => api.agents(signal), [], { interval: 12000 });
  const tasks = useApi((signal) => api.agentTasks({ limit: 60 }, signal), [], { interval: 15000 });
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<Record<string, any> | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailTab, setDetailTab] = useState<"tasks" | "logs" | "output">("tasks");
  const [taskFilter, setTaskFilter] = useState<"all" | "RUNNING" | "COMPLETED" | "FAILED">("all");

  const rows = agents.data?.agents ?? [];
  const running = rows.filter((agent) => agent.status === "RUNNING");
  const failed = rows.filter((agent) => agent.status === "FAILED");
  const taskRows = (tasks.data?.tasks ?? []).filter((task) => taskFilter === "all" || task.status === taskFilter);

  const openAgent = async (agent: Agent) => {
    setSelected(agent.id);
    setDetail(null);
    setDetailLoading(true);
    try {
      setDetail(await api.agent(agent.id));
    } catch {
      setDetail(null);
    } finally {
      setDetailLoading(false);
    }
  };

  return (
    <>
      <PageHeader
        eyebrow="Agent swarm"
        title="Specialist agents"
        description="20 specialist workflows share one local model through a serialized queue. Status shown here comes from real task records, never animation."
        actions={
          <>
            <Link className="btn" to="/analysis"><Sparkles size={14} /> Run analysis</Link>
            <button className="btn" onClick={() => { void agents.refresh(); void tasks.refresh(); }} disabled={agents.refreshing}>
              {agents.refreshing ? <Spinner /> : <RefreshCw size={14} />} Refresh
            </button>
          </>
        }
      />

      <ErrorNote error={agents.error || tasks.error} onRetry={() => { void agents.refresh(); void tasks.refresh(); }} />

      <div className="grid grid-5" style={{ marginTop: 14 }}>
        <Stat label="Agents" value={rows.length} icon={BrainCircuit} foot={<span className="faint">{rows.filter((agent) => agent.enabled).length} enabled</span>} />
        <Stat label="Running" value={running.length} tone={running.length > 0 ? "warning" : "positive"} icon={Activity} foot={<span className="faint">{running[0]?.name ?? "idle"}</span>} />
        <Stat label="Completed tasks" value={agents.data?.completed_tasks ?? 0} tone="positive" icon={CheckCircle2} foot={<span className="faint">persisted</span>} />
        <Stat label="Failed tasks" value={agents.data?.failed_tasks ?? 0} tone={(agents.data?.failed_tasks ?? 0) > 0 ? "negative" : "positive"} icon={AlertTriangle} foot={<span className="faint">see task log</span>} />
        <Stat label="Inference model" value="shared" icon={Cpu} foot={<span className="faint mono">serial queue</span>} />
      </div>

      <div className="grid grid-4" style={{ marginTop: 14 }}>
        {rows.map((agent) => (
          <Card key={agent.id} className="card-hover agent-card" style={{ cursor: "pointer" }} >
            <div onClick={() => void openAgent(agent)} style={{ display: "flex", flexDirection: "column", gap: 10, height: "100%" }}>
              <div style={{ display: "flex", alignItems: "flex-start", gap: 9 }}>
                <span className={`agent-avatar ${agent.status === "RUNNING" ? "running" : agent.status === "FAILED" ? "failed" : ""}`}>{agent.id.slice(1)}</span>
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ fontSize: 12, fontWeight: 600 }}>{agent.name}</div>
                  <div className="faint" style={{ fontSize: 9.5 }}>{agent.id} · {titleCase(agent.role)}</div>
                </div>
                <StatusBadge status={agent.status} dot={false} />
              </div>
              <div className="muted" style={{ fontSize: 10.5, flex: 1, display: "-webkit-box", WebkitLineClamp: 3, WebkitBoxOrient: "vertical", overflow: "hidden" }}>
                {agent.description}
              </div>
              <div style={{ display: "flex", gap: 5, flexWrap: "wrap" }}>
                <Badge tone={agent.mode === "DEEP" ? "violet" : "info"}>{agent.mode}</Badge>
                <Badge tone="neutral">{agent.runs} runs</Badge>
                {agent.errors > 0 && <Badge tone="negative">{agent.errors} err</Badge>}
              </div>
              <div className="faint mono" style={{ fontSize: 9.5 }}>
                {agent.last_activity ? timeAgo(agent.last_activity) : "not run yet"}
                {agent.avg_duration_ms > 0 ? ` · avg ${duration(agent.avg_duration_ms)}` : ""}
              </div>
            </div>
          </Card>
        ))}
      </div>

      <Card style={{ marginTop: 14 }}>
        <CardHead
          title="Task stream"
          subtitle="Recent persisted executions across the swarm"
          action={
            <Tabs
              value={taskFilter}
              onChange={setTaskFilter}
              tabs={[
                { value: "all", label: "All" },
                { value: "RUNNING", label: "Running" },
                { value: "COMPLETED", label: "Completed" },
                { value: "FAILED", label: "Failed" },
              ]}
            />
          }
        />
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Task</th>
                <th>Agent</th>
                <th>Type</th>
                <th>Status</th>
                <th className="num">Duration</th>
                <th className="num">Started</th>
              </tr>
            </thead>
            <tbody>
              {taskRows.map((task: AgentTask) => (
                <tr key={task.id}>
                  <td className="mono">#{task.id}</td>
                  <td style={{ fontSize: 11.5 }}>{task.agent_name ?? task.agent_id}</td>
                  <td className="faint" style={{ fontSize: 10.5 }}>{titleCase(task.task_type)}</td>
                  <td><StatusBadge status={task.status} /></td>
                  <td className="num">{duration(task.duration_ms)}</td>
                  <td className="num faint" style={{ fontSize: 10 }}>{timeAgo(task.created_at)}</td>
                </tr>
              ))}
              {taskRows.length === 0 && (
                <tr><td colSpan={6} style={{ textAlign: "center", padding: 22 }} className="muted">No tasks match this filter.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </Card>

      {selected && (
        <>
          <div className="drawer-backdrop" onClick={() => setSelected(null)} />
          <aside className="drawer">
            <div className="drawer-head">
              <div>
                <div className="card-subtitle">Agent {selected}</div>
                <div style={{ fontSize: 15, fontWeight: 650 }}>
                  {detail?.agent?.name ?? rows.find((agent) => agent.id === selected)?.name ?? "Loading"}
                </div>
              </div>
              <button className="btn btn-ghost btn-icon" onClick={() => setSelected(null)}><X size={16} /></button>
            </div>
            <div className="drawer-body">
              {detailLoading && <Spinner label="Loading agent history…" />}
              {detail && (
                <>
                  <div className="grid grid-2" style={{ gap: 8 }}>
                    <InlineStat label="Status" value={titleCase(detail.agent.status)} tone={detail.agent.status === "RUNNING" ? "var(--cyan)" : undefined} />
                    <InlineStat label="Mode" value={detail.agent.mode} />
                    <InlineStat label="Runs" value={detail.agent.runs} />
                    <InlineStat label="Errors" value={detail.agent.errors} tone={detail.agent.errors > 0 ? "var(--red)" : undefined} />
                    <InlineStat label="Avg duration" value={duration(detail.agent.avg_duration_ms)} />
                    <InlineStat label="Last activity" value={detail.agent.last_activity ? timeAgo(detail.agent.last_activity) : "—"} />
                  </div>
                  <p className="muted" style={{ fontSize: 11.5, lineHeight: 1.65 }}>{detail.agent.description}</p>
                  <div className="note">
                    <Clock size={13} /> Real execution records only. The swarm is idle unless a pipeline is running.
                  </div>

                  <div style={{ marginTop: 12 }}>
                    <Tabs
                      value={detailTab}
                      onChange={setDetailTab}
                      tabs={[
                        { value: "tasks", label: "Tasks", count: detail.tasks?.length ?? 0 },
                        { value: "logs", label: "Logs", count: detail.logs?.length ?? 0 },
                        { value: "output", label: "Last output" },
                      ]}
                    />
                  </div>

                  {detailTab === "tasks" && (
                    <div style={{ marginTop: 10 }}>
                      {(detail.tasks ?? []).map((task: Record<string, any>) => (
                        <div key={task.id} style={{ padding: 9, borderRadius: 8, border: "1px solid var(--line-soft)", marginBottom: 7 }}>
                          <div style={{ display: "flex", justifyContent: "space-between", gap: 8 }}>
                            <span style={{ fontSize: 11 }}>#{task.id} {titleCase(task.task_type)}</span>
                            <StatusBadge status={task.status} dot={false} />
                          </div>
                          <div className="faint" style={{ fontSize: 10, marginTop: 2 }}>
                            {duration(task.duration_ms)} · {dateTime(task.created_at)}
                          </div>
                          {task.error && <div className="text-red" style={{ fontSize: 10, marginTop: 2 }}>{task.error}</div>}
                        </div>
                      ))}
                      {(detail.tasks ?? []).length === 0 && <EmptyState title="No tasks yet" />}
                    </div>
                  )}

                  {detailTab === "logs" && (
                    <div style={{ marginTop: 10 }}>
                      {(detail.logs ?? []).map((log: Record<string, any>) => (
                        <div key={log.id} style={{ padding: "6px 0", borderBottom: "1px solid var(--line-soft)", fontSize: 10.5 }}>
                          <Badge tone={log.level === "ERROR" ? "negative" : log.level === "WARNING" ? "warning" : "neutral"}>{log.level}</Badge>
                          <span style={{ marginLeft: 7 }}>{log.message}</span>
                          <div className="faint" style={{ fontSize: 9.5, marginTop: 2 }}>{dateTime(log.created_at)}</div>
                        </div>
                      ))}
                      {(detail.logs ?? []).length === 0 && <EmptyState title="No logs" />}
                    </div>
                  )}

                  {detailTab === "output" && (
                    <pre className="mono" style={{ fontSize: 9.5, whiteSpace: "pre-wrap", wordBreak: "break-word", color: "var(--muted)", marginTop: 10, maxHeight: 460, overflow: "auto" }}>
                      {JSON.stringify(detail.tasks?.[0]?.output ?? detail.agent.last_output ?? {}, null, 2)}
                    </pre>
                  )}
                </>
              )}
            </div>
          </aside>
        </>
      )}
    </>
  );
}
