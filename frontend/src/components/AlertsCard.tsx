import { useEffect, useState } from "react";
import { BellRing, Search } from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { Badge, Card, CardHead, ErrorNote, Field, Spinner } from "./ui";

/** Where autopilot buy/sell alerts go: dashboard (always), Mac, Telegram. */
export function AlertsCard() {
  const { notify } = useApp();
  const current = useApi((signal) => api.alertSettings(signal), []);
  const [mac, setMac] = useState(true);
  const [telegram, setTelegram] = useState(false);
  const [chatId, setChatId] = useState("");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState<"save" | "test" | "find" | null>(null);
  const [results, setResults] = useState<Record<string, string> | null>(null);

  const data = current.data;
  useEffect(() => {
    if (!data) return;
    setMac(data.mac);
    setTelegram(data.telegram);
    setChatId(data.telegram_chat_id);
  }, [data?.mac, data?.telegram, data?.telegram_chat_id]);

  const run = async (name: "save" | "test" | "find", action: () => Promise<void>) => {
    setBusy(name);
    try {
      await action();
    } catch (cause) {
      notify("Alerts", cause instanceof Error ? cause.message : "Request failed", "negative");
    } finally {
      setBusy(null);
    }
  };

  const save = () =>
    run("save", async () => {
      const body: Parameters<typeof api.updateAlerts>[0] = { mac, telegram, telegram_chat_id: chatId };
      if (token.trim()) body.telegram_token = token.trim();
      current.setData(await api.updateAlerts(body));
      setToken("");
      setResults(null);
      notify("Alerts", "Alert settings saved", "positive");
    });

  const findChat = () =>
    run("find", async () => {
      const updated = await api.findTelegramChat();
      current.setData(updated);
      setChatId(updated.telegram_chat_id);
      notify("Alerts", `Found your chat (id ${updated.telegram_chat_id})`, "positive");
    });

  const test = () =>
    run("test", async () => {
      setResults((await api.testAlerts()).results);
    });

  const dirty =
    data != null && (mac !== data.mac || telegram !== data.telegram || chatId !== data.telegram_chat_id || token.trim() !== "");

  return (
    <Card>
      <CardHead
        title="Alerts"
        subtitle="A message for every autopilot buy and sell. The dashboard always shows them."
        action={<BellRing size={16} className="faint" />}
      />
      <ErrorNote error={current.error} onRetry={() => void current.refresh()} />
      <div className="grid grid-2" style={{ gap: 12 }}>
        <Field label="Mac notification" hint={data && !data.mac_supported ? "Only available on macOS." : undefined}>
          <select className="select" value={mac ? "on" : "off"} onChange={(event) => setMac(event.target.value === "on")}>
            <option value="on">On: pop-up with sound</option>
            <option value="off">Off</option>
          </select>
        </Field>
        <Field label="Telegram">
          <select className="select" value={telegram ? "on" : "off"} onChange={(event) => setTelegram(event.target.value === "on")}>
            <option value="off">Off</option>
            <option value="on">On: message to your phone</option>
          </select>
        </Field>
        {telegram ? (
          <>
            <Field
              label="Bot token"
              hint={data?.telegram_token_set ? "A token is saved. Leave empty to keep it." : "From @BotFather in Telegram: send /newbot."}
            >
              <input
                className="input mono"
                type="password"
                autoComplete="off"
                placeholder={data?.telegram_token_set ? "•••••••• (saved)" : "123456789:AA…"}
                value={token}
                onChange={(event) => setToken(event.target.value)}
              />
            </Field>
            <Field label="Chat id" hint="Send your bot any message, save the token, then press Find.">
              <div style={{ display: "flex", gap: 6 }}>
                <input className="input mono" value={chatId} onChange={(event) => setChatId(event.target.value)} placeholder="e.g. 123456789" />
                <button
                  className="btn"
                  disabled={busy !== null || !data?.telegram_token_set || token.trim() !== ""}
                  title={!data?.telegram_token_set || token.trim() ? "Save the token first" : undefined}
                  onClick={() => void findChat()}
                >
                  {busy === "find" ? <Spinner /> : <Search size={14} />} Find
                </button>
              </div>
            </Field>
          </>
        ) : null}
      </div>
      <div style={{ display: "flex", gap: 8, marginTop: 12, flexWrap: "wrap" }}>
        <button className="btn btn-primary" disabled={busy !== null || !dirty} onClick={() => void save()}>
          {busy === "save" ? <Spinner /> : null} Save
        </button>
        <button className="btn" disabled={busy !== null || dirty} title={dirty ? "Save first" : undefined} onClick={() => void test()}>
          {busy === "test" ? <Spinner /> : <BellRing size={14} />} Send test alert
        </button>
      </div>
      {results ? (
        <div style={{ display: "flex", gap: 8, marginTop: 12, flexWrap: "wrap", fontSize: 12 }}>
          {Object.entries(results).map(([channel, outcome]) => (
            <span key={channel}>
              <Badge tone={outcome === "ok" ? "positive" : "negative"}>{channel.toUpperCase()}</Badge>{" "}
              {outcome === "ok" ? "sent" : <span className="text-red">{outcome}</span>}
            </span>
          ))}
        </div>
      ) : null}
    </Card>
  );
}
