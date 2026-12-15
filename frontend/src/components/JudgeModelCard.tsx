import { useEffect, useState } from "react";
import { BrainCircuit } from "lucide-react";
import { api } from "../services/api";
import type { ClaudeModel, JudgeModel, JudgeModelTest } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { Badge, Card, CardHead, ErrorNote, Field, Spinner } from "./ui";
import { duration } from "../lib/format";

const CLAUDE_MODELS: Array<{ value: ClaudeModel; label: string }> = [
  { value: "opus", label: "Opus: most careful, uses your plan limit fastest" },
  { value: "sonnet", label: "Sonnet: fast and smart" },
  { value: "haiku", label: "Haiku: fastest, lightest on limits" },
];

/** Choose which AI model the Master Trade Judge asks: local Ollama or Claude. */
export function JudgeModelCard() {
  const { notify } = useApp();
  const current = useApi((signal) => api.judgeModel(signal), []);
  const [provider, setProvider] = useState<JudgeModel["provider"]>("ollama");
  const [claudeModel, setClaudeModel] = useState<ClaudeModel>("opus");
  const [busy, setBusy] = useState<"save" | "test" | null>(null);
  const [test, setTest] = useState<JudgeModelTest | null>(null);

  const data = current.data;
  useEffect(() => {
    if (!data) return;
    setProvider(data.provider);
    setClaudeModel(data.claude_model);
  }, [data?.provider, data?.claude_model]);

  const save = async () => {
    setBusy("save");
    try {
      current.setData(await api.setJudgeModel({ provider, claude_model: claudeModel }));
      setTest(null);
      notify("Judge model", provider === "claude" ? `Claude ${claudeModel} selected` : "Local Ollama selected", "positive");
    } catch (cause) {
      notify("Judge model", cause instanceof Error ? cause.message : "Save failed", "negative");
    } finally {
      setBusy(null);
    }
  };

  const runTest = async () => {
    setBusy("test");
    try {
      setTest(await api.testJudgeModel());
    } catch (cause) {
      setTest({ ok: false, provider, claude_model: claudeModel, error: cause instanceof Error ? cause.message : "Test failed" });
    } finally {
      setBusy(null);
    }
  };

  const claude = data?.claude;
  const dirty = data != null && (provider !== data.provider || claudeModel !== data.claude_model);

  return (
    <Card>
      <CardHead
        title="Judge AI model"
        subtitle="Which AI reviews each trade. It can only add caution, never approve on its own."
        action={
          data ? (
            <Badge tone={data.provider === "claude" ? "info" : "neutral"}>
              {data.provider === "claude" ? `CLAUDE ${data.claude_model.toUpperCase()}` : "OLLAMA"}
            </Badge>
          ) : null
        }
      />
      <ErrorNote error={current.error} onRetry={() => void current.refresh()} />
      <div className="grid grid-2" style={{ gap: 12 }}>
        <Field label="Provider">
          <select className="select" value={provider} onChange={(event) => setProvider(event.target.value as JudgeModel["provider"])}>
            <option value="claude">Claude (your Claude plan, via the claude app)</option>
            <option value="ollama">Ollama (free, runs on this Mac)</option>
          </select>
        </Field>
        <Field label="Claude model" hint={provider === "ollama" ? "Used only when Claude is the provider." : undefined}>
          <select
            className="select"
            value={claudeModel}
            disabled={provider !== "claude"}
            onChange={(event) => setClaudeModel(event.target.value as ClaudeModel)}
          >
            {CLAUDE_MODELS.map((model) => (
              <option key={model.value} value={model.value}>{model.label}</option>
            ))}
          </select>
        </Field>
      </div>
      {provider === "claude" && claude && !claude.available ? (
        <p className="text-red" style={{ fontSize: 12, marginTop: 10 }}>
          The claude app was not found on this Mac ({claude.reason ?? "unknown error"}). The Judge will use its rules only.
        </p>
      ) : null}
      {provider === "claude" ? (
        <p className="faint" style={{ fontSize: 12, marginTop: 10 }}>
          Uses the Claude app signed in on this Mac, so no API key is needed. Each check counts toward your plan's usage
          limit. If Claude is unavailable or the limit is reached, the Judge falls back to its rules.
        </p>
      ) : null}
      <div style={{ display: "flex", gap: 8, marginTop: 12, flexWrap: "wrap" }}>
        <button className="btn btn-primary" disabled={busy !== null || !dirty} onClick={() => void save()}>
          {busy === "save" ? <Spinner /> : null} Save
        </button>
        <button className="btn" disabled={busy !== null || dirty} onClick={() => void runTest()} title={dirty ? "Save first" : undefined}>
          {busy === "test" ? <Spinner /> : <BrainCircuit size={14} />} Test connection
        </button>
      </div>
      {test ? (
        <div style={{ marginTop: 12, fontSize: 13 }}>
          {test.ok ? (
            <>
              <Badge tone="positive">CONNECTED</Badge>{" "}
              <span className="faint">answered in {duration(test.duration_ms ?? 0)} · verdict {test.decision}</span>
              <p style={{ marginTop: 6 }}>{test.reason}</p>
            </>
          ) : (
            <>
              <Badge tone="negative">FAILED</Badge> <span className="text-red">{test.error ?? "Invalid answer"}</span>
            </>
          )}
        </div>
      ) : null}
    </Card>
  );
}
