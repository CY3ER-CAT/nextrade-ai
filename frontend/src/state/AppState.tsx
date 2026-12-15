import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { CheckCircle2, Info, ShieldAlert, X, XCircle } from "lucide-react";

export type Tone = "positive" | "negative" | "warning" | "info" | "neutral";

export interface Notice {
  id: string;
  title: string;
  message: string;
  tone: Tone;
  time: string;
  channel: string;
}

interface AppState {
  wsStatus: "connecting" | "connected" | "disconnected";
  notices: Notice[];
  unread: number;
  notify: (title: string, message?: string, tone?: Tone) => void;
  markAllRead: () => void;
  clearNotices: () => void;
}

const AppContext = createContext<AppState | null>(null);

let counter = 0;

function toneFromPayload(payload: Record<string, unknown>): Tone {
  if (payload.status === "FILLED" || payload.status === "approved") return "positive";
  if (payload.status === "rejected" || payload.status === "FAILED") return "negative";
  if (typeof payload.halted === "boolean") return payload.halted ? "warning" : "positive";
  if (payload.type === "signal_update") return "info";
  if (payload.type === "heartbeat") return "neutral";
  return "info";
}

const TONE_ICON = {
  positive: CheckCircle2,
  negative: XCircle,
  warning: ShieldAlert,
  info: Info,
  neutral: Info,
};

export function AppProvider({ children }: { children: ReactNode }) {
  const [wsStatus, setWsStatus] = useState<"connecting" | "connected" | "disconnected">("connecting");
  const [notices, setNotices] = useState<Notice[]>([]);
  const [toasts, setToasts] = useState<Notice[]>([]);
  const [unread, setUnread] = useState(0);
  const socketRef = useRef<WebSocket | null>(null);

  const removeToast = useCallback((id: string) => {
    setToasts((current) => current.filter((toast) => toast.id !== id));
  }, []);

  const push = useCallback(
    (title: string, message = "", tone: Tone = "info", channel = "local") => {
      const notice: Notice = {
        id: `n${++counter}`,
        title,
        message,
        tone,
        time: new Date().toISOString(),
        channel,
      };
      setNotices((current) => [notice, ...current].slice(0, 80));
      setUnread((current) => current + 1);
      setToasts((current) => [notice, ...current].slice(0, 4));
      window.setTimeout(() => removeToast(notice.id), 6000);
    },
    [removeToast],
  );

  const notify = useCallback(
    (title: string, message = "", tone: Tone = "info") => push(title, message, tone, "action"),
    [push],
  );

  useEffect(() => {
    let disposed = false;
    let retry: number | undefined;
    let socket: WebSocket | null = null;

    const connect = () => {
      if (disposed) return;
      const protocol = window.location.protocol === "https:" ? "wss" : "ws";
      const url = `${protocol}://${window.location.host}/ws/*`;
      setWsStatus("connecting");
      try {
        socket = new WebSocket(url);
      } catch {
        setWsStatus("disconnected");
        retry = window.setTimeout(connect, 5000);
        return;
      }
      socketRef.current = socket;
      socket.onopen = () => {
        if (disposed) return;
        setWsStatus("connected");
      };
      socket.onmessage = (event) => {
        let payload: Record<string, unknown> = {};
        try {
          payload = JSON.parse(event.data);
        } catch {
          return;
        }
        const type = String(payload.type ?? "event");
        if (type === "heartbeat" || type === "connected" || type === "pong") return;
        // analysis_complete already carries the signal, so the paired
        // signal_update event would create a duplicate toast.
        if (type === "signal_update") return;
        // Autopilot buys/sells arrive twice: as autopilot_* and as a readable
        // "alert" (sent for filled orders). Show the alert only.
        if (type === "autopilot_entry" || type === "autopilot_exit") return;
        // Actionable binary signals arrive as "alert"; shadow ones are not advice.
        if (type === "binary_signal") return;
        if (type === "binary_result") {
          if (payload.shadow) return;
          const result = String(payload.status ?? "");
          push(`Signal result: ${result}`, `${payload.direction ?? ""} ${payload.symbol ?? ""}`, result === "WIN" ? "positive" : result === "LOSS" ? "negative" : "info", "binary");
          return;
        }
        if (type === "alert") {
          const title = String(payload.title ?? "Alert");
          const tone = title.includes(" sold ") && String(payload.message ?? "").includes("Result: -") ? "negative" : "positive";
          push(title, String(payload.message ?? ""), tone, "alerts");
          return;
        }
        const channel = String(payload.channel ?? "stream");
        const label =
          type === "signal_update"
            ? `Signal update${payload.symbol ? ` · ${payload.symbol}` : ""}`
            : type === "analysis_complete"
              ? `Analysis complete${payload.symbol ? ` · ${payload.symbol}` : ""}`
              : type === "order"
                ? `Paper order ${String(payload.status ?? "")}${payload.symbol ? ` · ${payload.symbol}` : ""}`
                : type === "position_closed"
                  ? `Position closed${payload.symbol ? ` · ${payload.symbol}` : ""}`
                  : type === "paper_halt_changed"
                    ? payload.halted
                      ? "Paper trading halted"
                      : "Paper trading resumed"
                    : type.replace(/_/g, " ");
        const detail =
          payload.symbol && payload.status
            ? `${payload.symbol} · ${payload.status}`
            : payload.reason
              ? String(payload.reason)
              : "";
        push(label, detail, toneFromPayload(payload), channel);
      };
      socket.onclose = () => {
        if (disposed) return;
        setWsStatus("disconnected");
        retry = window.setTimeout(connect, 5000);
      };
      socket.onerror = () => {
        socket?.close();
      };
    };

    const start = window.setTimeout(connect, 0);
    return () => {
      disposed = true;
      window.clearTimeout(start);
      if (retry) window.clearTimeout(retry);
      socketRef.current = null;
      socket?.close();
    };
  }, [push]);

  const value = useMemo<AppState>(
    () => ({
      wsStatus,
      notices,
      unread,
      notify,
      markAllRead: () => setUnread(0),
      clearNotices: () => setNotices([]),
    }),
    [wsStatus, notices, unread, notify],
  );

  return (
    <AppContext.Provider value={value}>
      {children}
      <div
        style={{
          position: "fixed",
          right: 18,
          bottom: 18,
          zIndex: 90,
          display: "flex",
          flexDirection: "column",
          gap: 10,
          width: "min(360px, calc(100vw - 36px))",
        }}
      >
        {toasts.map((toast) => {
          const Icon = TONE_ICON[toast.tone];
          const color =
            toast.tone === "positive"
              ? "var(--green)"
              : toast.tone === "negative"
                ? "var(--red)"
                : toast.tone === "warning"
                  ? "var(--amber)"
                  : "var(--cyan)";
          return (
            <div
              key={toast.id}
              className="slide-up"
              style={{
                display: "flex",
                gap: 10,
                alignItems: "flex-start",
                padding: "11px 13px",
                borderRadius: 12,
                background: "#0b1421",
                border: `1px solid ${color}44`,
                boxShadow: "0 18px 40px rgba(0,0,0,.5)",
              }}
            >
              <Icon size={16} style={{ color, marginTop: 2, flexShrink: 0 }} />
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontSize: 12, fontWeight: 600 }}>{toast.title}</div>
                {toast.message && (
                  <div style={{ fontSize: 11, color: "var(--muted)", marginTop: 2, wordBreak: "break-word" }}>
                    {toast.message}
                  </div>
                )}
              </div>
              <button
                className="btn btn-ghost btn-icon btn-sm"
                onClick={() => removeToast(toast.id)}
                aria-label="Dismiss"
                style={{ width: 24, height: 24, padding: 0 }}
              >
                <X size={13} />
              </button>
            </div>
          );
        })}
      </div>
    </AppContext.Provider>
  );
}

export function useApp(): AppState {
  const context = useContext(AppContext);
  if (!context) throw new Error("useApp must be used inside AppProvider");
  return context;
}
