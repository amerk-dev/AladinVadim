import { useEffect, useState } from "react";
import { api } from "./api";
import Dashboard from "./components/Dashboard";
import Signals from "./components/Signals";
import NewsPanel from "./components/NewsPanel";
import Settings from "./components/Settings";

type Tab = "dashboard" | "signals" | "news" | "settings";

export default function App() {
  const [tab, setTab] = useState<Tab>("dashboard");
  const [collecting, setCollecting] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);

  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(t);
  }, [toast]);

  async function collect() {
    setCollecting(true);
    try {
      const r = await api.collect();
      setToast(`Сбор цен: ${r.collected} обновлено, ${r.failed} с ошибкой`);
      setRefreshKey((k) => k + 1);
    } catch (e: any) {
      setToast(`Ошибка: ${e.message}`);
    } finally {
      setCollecting(false);
    }
  }

  const tabs: [Tab, string][] = [
    ["dashboard", "Дашборд"],
    ["signals", "Сигналы"],
    ["news", "Новости"],
    ["settings", "Настройки"],
  ];

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <span className="logo">◆</span> Aladin
          <span className="subtitle">мониторинг конкурентов · пластиковые трубы</span>
        </div>
        <button className="btn primary" onClick={collect} disabled={collecting}>
          {collecting ? "Собираю цены…" : "⟳ Собрать цены сейчас"}
        </button>
      </header>

      <nav className="tabs">
        {tabs.map(([k, label]) => (
          <button
            key={k}
            className={`tab ${tab === k ? "active" : ""}`}
            onClick={() => setTab(k)}
          >
            {label}
          </button>
        ))}
      </nav>

      <main className="content">
        {tab === "dashboard" && <Dashboard key={`d${refreshKey}`} />}
        {tab === "signals" && <Signals key={`s${refreshKey}`} />}
        {tab === "news" && <NewsPanel />}
        {tab === "settings" && <Settings onChanged={() => setRefreshKey((k) => k + 1)} />}
      </main>

      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}
