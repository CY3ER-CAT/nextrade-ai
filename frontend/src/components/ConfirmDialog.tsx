import type { ReactNode } from "react";
import { AlertTriangle, X } from "lucide-react";
import { Spinner } from "./ui";

export function ConfirmDialog({
  open,
  title,
  message,
  confirmLabel = "Confirm",
  tone = "primary",
  busy = false,
  onConfirm,
  onCancel,
  children,
}: {
  open: boolean;
  title: string;
  message?: ReactNode;
  confirmLabel?: string;
  tone?: "primary" | "danger";
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  children?: ReactNode;
}) {
  if (!open) return null;
  return (
    <>
      <div className="drawer-backdrop" onClick={onCancel} style={{ display: "grid", placeItems: "center", zIndex: 80 }} />
      <div
        role="dialog"
        aria-modal="true"
        className="slide-up"
        style={{
          position: "fixed",
          top: "50%",
          left: "50%",
          transform: "translate(-50%,-50%)",
          width: "min(460px, calc(100vw - 32px))",
          zIndex: 81,
          background: "linear-gradient(180deg,#0c1522,#080d15)",
          border: "1px solid var(--line)",
          borderRadius: 16,
          boxShadow: "0 30px 80px rgba(0,0,0,.6)",
          overflow: "hidden",
        }}
      >
        <div className="drawer-head">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <AlertTriangle size={16} style={{ color: tone === "danger" ? "var(--red)" : "var(--amber)" }} />
            <strong style={{ fontSize: 13 }}>{title}</strong>
          </div>
          <button className="btn btn-ghost btn-icon" onClick={onCancel} aria-label="Close"><X size={15} /></button>
        </div>
        <div style={{ padding: 18, fontSize: 12, color: "var(--muted)", lineHeight: 1.65 }}>
          {message}
          {children}
          <div style={{ display: "flex", gap: 8, justifyContent: "flex-end", marginTop: 18 }}>
            <button className="btn" onClick={onCancel} disabled={busy}>Cancel</button>
            <button className={`btn ${tone === "danger" ? "btn-danger" : "btn-primary"}`} onClick={onConfirm} disabled={busy}>
              {busy ? <Spinner /> : null} {confirmLabel}
            </button>
          </div>
        </div>
      </div>
    </>
  );
}
