import { useEffect, useMemo, useRef, useState } from "react";
import { Suspense } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import {
  Activity,
  Bell,
  Bot,
  Crosshair,
  BrainCircuit,
  Briefcase,
  ChevronRight,
  CircleDot,
  Cpu,
  FlaskConical,
  LayoutDashboard,
  Layers,
  LineChart,
  ListOrdered,
  Menu,
  Newspaper,
  PlayCircle,
  ScrollText,
  Search,
  ServerCog,
  Settings,
  ShieldAlert,
  Smile,
  Sparkles,
  Star,
  TrendingUp,
  Wallet,
  X,
  Zap,
} from "lucide-react";
import { api } from "../services/api";
import { useApi } from "../hooks/useApi";
import { useApp } from "../state/AppState";
import { money, pct, timeAgo } from "../lib/format";
import { Badge } from "./ui";

interface NavItem {
  to: string;
  label: string;
  icon: typeof Activity;
  end?: boolean;
}

interface NavGroup {
  label: string;
  items: NavItem[];
}

export const NAV_GROUPS: NavGroup[] = [
  {
    label: "Overview",
    items: [
      { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
      { to: "/markets", label: "Markets", icon: LineChart },
      { to: "/watchlist", label: "Watchlist", icon: Star },
    ],
  },
  {
    label: "Intelligence",
    items: [
      { to: "/analysis", label: "AI Analysis", icon: BrainCircuit },
      { to: "/technical", label: "Technical Lab", icon: Activity },
      { to: "/signals", label: "Signals", icon: Zap },
      { to: "/strategies", label: "Strategies", icon: Layers },
      { to: "/agents", label: "Agents", icon: Sparkles },
      { to: "/news", label: "News", icon: Newspaper },
      { to: "/sentiment", label: "Sentiment", icon: Smile },
    ],
  },
  {
    label: "Paper Trading",
    items: [
      { to: "/live", label: "Live", icon: Activity },
      { to: "/autopilot", label: "Autopilot", icon: Bot },
      { to: "/signal-center", label: "Signal Center", icon: Crosshair },
      { to: "/portfolio", label: "Portfolio", icon: Wallet },
      { to: "/positions", label: "Positions", icon: Briefcase },
      { to: "/orders", label: "Orders", icon: ListOrdered },
      { to: "/paper", label: "Paper Desk", icon: PlayCircle },
      { to: "/risk", label: "Risk Control", icon: ShieldAlert },
      { to: "/performance", label: "Performance", icon: TrendingUp },
    ],
  },
  {
    label: "Research",
    items: [{ to: "/backtesting", label: "Backtesting", icon: FlaskConical }],
  },
  {
    label: "System",
    items: [
      { to: "/model", label: "AI Runtime", icon: Cpu },
      { to: "/monitoring", label: "Monitoring", icon: ServerCog },
      { to: "/settings", label: "Settings", icon: Settings },
      { to: "/audit", label: "Audit Log", icon: ScrollText },
    ],
  },
];

function WsDot({ status }: { status: string }) {
  const color = status === "connected" ? "var(--green)" : status === "connecting" ? "var(--amber)" : "var(--red)";
  return (
    <span
      title={`WebSocket ${status}`}
      style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 10.5, color: "var(--muted)" }}
    >
      <span className={`dot ${status === "connected" ? "dot-green" : status === "connecting" ? "dot-amber" : "dot-red"}`} />
      <span className="mono" style={{ color }}>
        {status === "connected" ? "LIVE" : status.toUpperCase()}
      </span>
    </span>
  );
}

function Notifications({ onClose }: { onClose: () => void }) {
  const { notices, markAllRead, clearNotices } = useApp();
  useEffect(() => {
    markAllRead();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return (
    <div className="notification-panel">
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "12px 14px", borderBottom: "1px solid var(--line)" }}>
        <strong style={{ fontSize: 12 }}>Live event stream</strong>
        <div style={{ display: "flex", gap: 6 }}>
          <button className="btn btn-ghost btn-sm" onClick={clearNotices}>Clear</button>
          <button className="btn btn-ghost btn-sm" onClick={onClose}><X size={13} /></button>
        </div>
      </div>
      {notices.length === 0 ? (
        <div className="empty-state" style={{ padding: 24 }}>
          <CircleDot />
          <span>Connected. Events from analyses, signals and paper orders will appear here.</span>
        </div>
      ) : (
        notices.slice(0, 30).map((notice) => (
          <div key={notice.id} style={{ padding: "10px 14px", borderBottom: "1px solid var(--line-soft)" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 7 }}>
              <span className={`dot ${notice.tone === "positive" ? "dot-green" : notice.tone === "negative" ? "dot-red" : notice.tone === "warning" ? "dot-amber" : "dot-muted"}`} />
              <span style={{ fontSize: 11.5, fontWeight: 550, flex: 1 }}>{notice.title}</span>
              <span className="faint" style={{ fontSize: 10 }}>{timeAgo(notice.time)}</span>
            </div>
            {notice.message && <div style={{ fontSize: 10.5, color: "var(--muted)", marginTop: 3, marginLeft: 14 }}>{notice.message}</div>}
          </div>
        ))
      )}
    </div>
  );
}

function TickerStrip() {
  const { data } = useApi((signal) => api.dashboard(signal), [], { interval: 30000 });
  const rows = useMemo(() => {
    if (!data) return [];
    const seen = new Set<string>();
    return [...data.market_summary.indices, ...data.watchlist]
      .filter((row) => {
        if (!row?.symbol || seen.has(row.symbol)) return false;
        seen.add(row.symbol);
        return true;
      })
      .slice(0, 12);
  }, [data]);
  if (rows.length === 0) return null;
  return (
    <div className="ticker-strip">
      {rows.map((row) => (
        <Link key={row.symbol} to={`/analysis?symbol=${row.symbol}`} className="ticker-item">
          <strong>{row.symbol.replace("^", "")}</strong>
          <span className="mono" style={{ color: "var(--text)" }}>{money(row.price)}</span>
          <span className="mono" style={{ color: (row.change_pct ?? 0) >= 0 ? "var(--green)" : "var(--red)" }}>
            {pct(row.change_pct)}
          </span>
          {row.is_demo && <Badge tone="warning">DEMO</Badge>}
        </Link>
      ))}
    </div>
  );
}

export function Layout() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [showNotifications, setShowNotifications] = useState(false);
  const [term, setTerm] = useState("");
  const navigate = useNavigate();
  const location = useLocation();
  const { wsStatus, unread } = useApp();
  const bellRef = useRef<HTMLDivElement>(null);
  const model = useApi((signal) => api.modelStatus(signal), [], { interval: 30000 });

  useEffect(() => {
    setMobileOpen(false);
    setShowNotifications(false);
  }, [location.pathname]);

  const modelReady = Boolean(model.data?.health?.available);
  const queue = model.data?.queue_depth ?? 0;
  const currentLabel =
    NAV_GROUPS.flatMap((group) => group.items).find((item) =>
      item.end ? location.pathname === item.to : location.pathname.startsWith(item.to),
    )?.label ?? "NEXTRADE AI";

  const submitSearch = (event: React.FormEvent) => {
    event.preventDefault();
    const symbol = term.trim().toUpperCase();
    if (!symbol) return;
    navigate(`/analysis?symbol=${encodeURIComponent(symbol)}`);
    setTerm("");
  };

  return (
    <div className="app-shell">
      {mobileOpen && <div className="nav-scrim" onClick={() => setMobileOpen(false)} />}
      <aside className={`sidebar ${mobileOpen ? "open" : ""}`}>
        <div className="sidebar-glow" />
        <div className="brand">
          <div className="brand-mark">
            <svg width="22" height="22" viewBox="0 0 32 32" fill="none">
              <path d="M4 26V12l7 8V6" stroke="#38e8b0" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
              <path d="M17 26V15l6 6 5-11" stroke="#7dd3fc" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </div>
          <div>
            <div className="brand-title">NEXTRADE AI</div>
            <div className="brand-sub">Trading Intelligence</div>
          </div>
        </div>

        <nav style={{ display: "flex", flexDirection: "column", gap: 2, flex: 1 }}>
          {NAV_GROUPS.map((group) => (
            <div key={group.label} className="nav-group">
              <div className="nav-label">{group.label}</div>
              {group.items.map((item) => (
                <NavLink
                  key={item.to}
                  to={item.to}
                  end={item.end}
                  className={({ isActive }) => `nav-item ${isActive ? "active" : ""}`}
                >
                  <item.icon />
                  <span>{item.label}</span>
                  {item.to === "/signals" && (
                    <span className="mono" style={{ marginLeft: "auto", fontSize: 9.5, color: "var(--faint)" }}>
                      <ChevronRight size={12} />
                    </span>
                  )}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>

        <div className="sidebar-foot">
          <div style={{ display: "flex", alignItems: "center", gap: 6, marginBottom: 4 }}>
            <span className="dot dot-green pulse" />
            <span style={{ color: "var(--green)", fontWeight: 600 }}>PAPER SIMULATION</span>
          </div>
          No live broker. No real money. Risk checks are enforced server-side.
          <div style={{ marginTop: 8 }} className="mono">
            v1.0.0 · local-first
          </div>
        </div>
      </aside>

      <div className="main-wrap">
        <header className="topbar">
          <button className="btn btn-ghost btn-icon mobile-menu-btn" onClick={() => setMobileOpen(true)} aria-label="Menu">
            <Menu size={18} />
          </button>
          <div className="mono" style={{ fontSize: 11, letterSpacing: "0.14em", textTransform: "uppercase", color: "var(--muted)", minWidth: 118 }}>
            {currentLabel}
          </div>
          <form className="top-search" onSubmit={submitSearch}>
            <Search />
            <input
              className="input"
              placeholder="Search a ticker, e.g. NVDA, BTC-USD, ^GSPC"
              value={term}
              onChange={(event) => setTerm(event.target.value)}
            />
          </form>
          <div style={{ marginLeft: "auto", display: "flex", alignItems: "center", gap: 14 }}>
            <div
              title={`${model.data?.model ?? "model"} · queue ${queue}`}
              style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 10.5 }}
            >
              <span className={`dot ${modelReady ? "dot-green" : "dot-red"}`} />
              <span className="mono" style={{ color: "var(--muted)" }}>
                {model.data?.model ?? "ollama"}
              </span>
              {queue > 0 && <Badge tone="warning">Q{queue}</Badge>}
            </div>
            <WsDot status={wsStatus} />
            <div style={{ position: "relative" }} ref={bellRef}>
              <button
                className="btn btn-ghost btn-icon"
                onClick={() => setShowNotifications((current) => !current)}
                aria-label="Notifications"
              >
                <Bell size={16} />
                {unread > 0 && (
                  <span
                    style={{
                      position: "absolute",
                      top: 2,
                      right: 2,
                      minWidth: 14,
                      height: 14,
                      borderRadius: 99,
                      background: "var(--red)",
                      color: "#fff",
                      fontSize: 8.5,
                      display: "grid",
                      placeItems: "center",
                      padding: "0 3px",
                      fontWeight: 700,
                    }}
                  >
                    {unread > 9 ? "9+" : unread}
                  </span>
                )}
              </button>
              {showNotifications && <Notifications onClose={() => setShowNotifications(false)} />}
            </div>
          </div>
        </header>
        <TickerStrip />
        <main className="page-body">
          <Suspense
            fallback={
              <div className="card" style={{ padding: 32 }}>
                <div className="page-eyebrow">Loading</div>
                <p className="page-desc">Preparing this workspace…</p>
              </div>
            }
          >
            <Outlet />
          </Suspense>
        </main>
      </div>
    </div>
  );
}
