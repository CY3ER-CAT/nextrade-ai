import { lazy } from "react";
import { Link, Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
const Dashboard = lazy(() => import("./pages/Dashboard").then((m) => ({ default: m.Dashboard })));
const Markets = lazy(() => import("./pages/Markets").then((m) => ({ default: m.Markets })));
const Watchlist = lazy(() => import("./pages/Watchlist").then((m) => ({ default: m.Watchlist })));
const Analysis = lazy(() => import("./pages/Analysis").then((m) => ({ default: m.Analysis })));
const Technical = lazy(() => import("./pages/Technical").then((m) => ({ default: m.Technical })));
const Signals = lazy(() => import("./pages/Signals").then((m) => ({ default: m.Signals })));
const Strategies = lazy(() => import("./pages/Strategies").then((m) => ({ default: m.Strategies })));
const Agents = lazy(() => import("./pages/Agents").then((m) => ({ default: m.Agents })));
const Portfolio = lazy(() => import("./pages/Portfolio").then((m) => ({ default: m.Portfolio })));
const Positions = lazy(() => import("./pages/Positions").then((m) => ({ default: m.Positions })));
const Orders = lazy(() => import("./pages/Orders").then((m) => ({ default: m.Orders })));
const Autopilot = lazy(() => import("./pages/Autopilot").then((m) => ({ default: m.Autopilot })));
const Live = lazy(() => import("./pages/Live").then((m) => ({ default: m.Live })));
const SignalCenter = lazy(() => import("./pages/SignalCenter").then((m) => ({ default: m.SignalCenter })));
const PaperDesk = lazy(() => import("./pages/PaperDesk").then((m) => ({ default: m.PaperDesk })));
const Risk = lazy(() => import("./pages/Risk").then((m) => ({ default: m.Risk })));
const Backtesting = lazy(() => import("./pages/Backtesting").then((m) => ({ default: m.Backtesting })));
const Performance = lazy(() => import("./pages/Performance").then((m) => ({ default: m.Performance })));
const News = lazy(() => import("./pages/News").then((m) => ({ default: m.News })));
const Sentiment = lazy(() => import("./pages/Sentiment").then((m) => ({ default: m.Sentiment })));
const Model = lazy(() => import("./pages/Model").then((m) => ({ default: m.Model })));
const Monitoring = lazy(() => import("./pages/Monitoring").then((m) => ({ default: m.Monitoring })));
const SettingsPage = lazy(() => import("./pages/Settings").then((m) => ({ default: m.SettingsPage })));
const Audit = lazy(() => import("./pages/Audit").then((m) => ({ default: m.Audit })));

function NotFound() {
  return (
    <div className="card" style={{ padding: 40, textAlign: "center" }}>
      <div className="page-eyebrow">404</div>
      <h1 className="page-title">Page not found</h1>
      <p className="page-desc" style={{ margin: "8px auto 18px" }}>
        That route does not exist in the terminal.
      </p>
      <Link className="btn btn-primary" to="/">Return to dashboard</Link>
    </div>
  );
}

export function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="markets" element={<Markets />} />
        <Route path="watchlist" element={<Watchlist />} />
        <Route path="analysis" element={<Analysis />} />
        <Route path="technical" element={<Technical />} />
        <Route path="signals" element={<Signals />} />
        <Route path="strategies" element={<Strategies />} />
        <Route path="agents" element={<Agents />} />
        <Route path="portfolio" element={<Portfolio />} />
        <Route path="positions" element={<Positions />} />
        <Route path="orders" element={<Orders />} />
        <Route path="live" element={<Live />} />
        <Route path="signal-center" element={<SignalCenter />} />
        <Route path="autopilot" element={<Autopilot />} />
        <Route path="paper" element={<PaperDesk />} />
        <Route path="risk" element={<Risk />} />
        <Route path="backtesting" element={<Backtesting />} />
        <Route path="performance" element={<Performance />} />
        <Route path="news" element={<News />} />
        <Route path="sentiment" element={<Sentiment />} />
        <Route path="model" element={<Model />} />
        <Route path="monitoring" element={<Monitoring />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="audit" element={<Audit />} />
        <Route path="*" element={<NotFound />} />
      </Route>
    </Routes>
  );
}
