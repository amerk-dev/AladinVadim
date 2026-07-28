import { useEffect, useState } from "react";
import { api } from "../api";
import type { Competitor, Product, Region, Signal } from "../types";

const KIND_LABEL: Record<string, string> = {
  price_spike: "Скачок цены",
  price_drop: "Падение цены",
  out_of_stock: "Нет в наличии",
  news: "Новость",
};

/** A news signal predicts a supply problem; later prices either bear it out or not. */
function outcomeLabel(meta: Record<string, unknown>): string | null {
  const outcome = meta.outcome as string | undefined;
  if (!outcome) return null;
  const change = meta.outcome_change_pct as number | undefined;
  const move = change != null ? ` (${change > 0 ? "+" : ""}${change}%)` : "";
  if (outcome === "confirmed") {
    return meta.outcome_out_of_stock ? "подтвердился: товар пропал" : `подтвердился ценой${move}`;
  }
  if (outcome === "not_confirmed") return `цены не подтвердили${move}`;
  return "нет данных по ценам";
}

export default function Signals() {
  const [signals, setSignals] = useState<Signal[]>([]);
  const [comps, setComps] = useState<Competitor[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [regions, setRegions] = useState<Region[]>([]);
  const [filter, setFilter] = useState<string>("all");

  async function load() {
    const [s, c, p, r] = await Promise.all([
      api.signals(),
      api.competitors(),
      api.products(),
      api.regions(),
    ]);
    setSignals(s);
    setComps(c);
    setProducts(p);
    setRegions(r);
  }

  useEffect(() => {
    load();
  }, []);

  const name = (arr: { id: number; name: string }[], id: number | null) =>
    id == null ? null : arr.find((x) => x.id === id)?.name;
  const pname = (id: number | null) =>
    id == null ? null : products.find((x) => x.id === id)?.name;

  const shown = signals.filter((s) => filter === "all" || s.kind === filter);

  return (
    <div>
      <div className="toolbar">
        <select value={filter} onChange={(e) => setFilter(e.target.value)}>
          <option value="all">Все сигналы</option>
          {Object.entries(KIND_LABEL).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
        <button
          className="btn ghost"
          onClick={async () => {
            await api.clearSignals();
            load();
          }}
        >
          Очистить
        </button>
        <span className="hint">Всего: {shown.length}</span>
      </div>

      {!shown.length && <div className="muted">Сигналов нет. Соберите цены или проанализируйте новости.</div>}

      <div className="signals">
        {shown.map((s) => (
          <div key={s.id} className={`signal ${s.severity}`}>
            <div className="signal-head">
              <span className={`sev ${s.severity}`}>{s.severity}</span>
              <span className="kind">{KIND_LABEL[s.kind] || s.kind}</span>
              <span className="when">{new Date(s.created_at).toLocaleString("ru-RU")}</span>
              {outcomeLabel(s.meta) && (
                <span className={`outcome ${s.meta.outcome}`}>{outcomeLabel(s.meta)}</span>
              )}
            </div>
            <div className="signal-title">{s.title}</div>
            <div className="signal-tags">
              {name(comps, s.competitor_id) && <span className="tag">{name(comps, s.competitor_id)}</span>}
              {pname(s.product_id) && <span className="tag">{pname(s.product_id)}</span>}
              {name(regions, s.region_id) && <span className="tag">{name(regions, s.region_id)}</span>}
            </div>
            <div className="signal-msg">{s.message}</div>
            {s.recommendation && (
              <div className="signal-rec">
                <b>Рекомендация:</b> {s.recommendation}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
