import { useEffect, useState } from "react";
import { api } from "../api";
import type { Competitor, NewsDigest, NewsItem, Region } from "../types";

const SENT_LABEL: Record<string, string> = {
  positive: "позитив",
  neutral: "нейтрально",
  negative: "негатив",
};

const HORIZON_LABEL: Record<string, string> = {
  now: "эффект сейчас",
  weeks: "эффект недели",
  months: "эффект месяцы",
};

type Mode = "competitor" | "region";

/** Matches NEWS_MIN_RELEVANCE on the backend: below this nothing raises a signal. */
const MIN_RELEVANCE = 0.5;

function pressureClass(pressure: number): string {
  if (pressure >= 75) return "critical";
  if (pressure >= 50) return "warning";
  if (pressure >= 20) return "info";
  return "calm";
}

export default function NewsPanel() {
  const [mode, setMode] = useState<Mode>("competitor");
  const [comps, setComps] = useState<Competitor[]>([]);
  const [regions, setRegions] = useState<Region[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [news, setNews] = useState<NewsItem[]>([]);
  const [digest, setDigest] = useState<NewsDigest | null>(null);
  const [onlyRelevant, setOnlyRelevant] = useState(true);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState<string | null>(null);

  // Load the list for the active mode and preselect the first entry.
  useEffect(() => {
    setStatus(null);
    setNews([]);
    setDigest(null);
    setSelected(null);
    const loader = mode === "competitor" ? api.competitors() : api.regions();
    loader.then((items: Array<Competitor | Region>) => {
      if (mode === "competitor") setComps(items as Competitor[]);
      else setRegions(items as Region[]);
      if (items.length) setSelected(items[0].id);
    });
  }, [mode]);

  async function refresh(id: number) {
    const [items, d] = await Promise.all([
      mode === "competitor" ? api.news(id) : api.regionNews(id),
      api.newsDigest(mode, id),
    ]);
    setNews(items);
    setDigest(d);
  }

  useEffect(() => {
    if (selected == null) return;
    refresh(selected);
  }, [selected, mode]);

  async function analyze() {
    if (selected == null) return;
    setBusy(true);
    setStatus(null);
    try {
      const r =
        mode === "competitor"
          ? await api.analyzeNews(selected)
          : await api.analyzeRegionNews(selected);
      const parts = [
        r.found != null ? `найдено: ${r.found}` : null,
        r.duplicates_folded ? `перепечаток свёрнуто: ${r.duplicates_folded}` : null,
        r.irrelevant_dropped ? `отсеяно нерелевантных: ${r.irrelevant_dropped}` : null,
        `новых проанализировано: ${r.analyzed}`,
        r.by_llm != null && r.analyzed ? `из них моделью: ${r.by_llm}` : null,
        `создано сигналов: ${r.signals_created}`,
        `анализатор: ${r.analyzer}`,
      ].filter(Boolean);
      setStatus(`${r.note ? r.note + " " : ""}${parts.join(", ")}`);
      await refresh(selected);
    } catch (e: any) {
      setStatus(`Ошибка: ${e.message}`);
    } finally {
      setBusy(false);
    }
  }

  const options = mode === "competitor" ? comps : regions;
  const analyzeLabel =
    mode === "competitor"
      ? "🔍 Собрать и проанализировать новости конкурента"
      : "🔍 Собрать и проанализировать рыночные новости региона";

  const shown = onlyRelevant ? news.filter((n) => n.relevance >= MIN_RELEVANCE) : news;
  const hidden = news.length - shown.length;

  return (
    <div>
      <div className="subtabs">
        <button
          className={`subtab ${mode === "competitor" ? "active" : ""}`}
          onClick={() => setMode("competitor")}
        >
          По конкурентам
        </button>
        <button
          className={`subtab ${mode === "region" ? "active" : ""}`}
          onClick={() => setMode("region")}
        >
          По регионам
        </button>
      </div>

      {mode === "region" && (
        <p className="hint">
          Рыночные новости по региону (строительство, стройматериалы, ЖКХ, сырьё), которые могут
          повлиять на наш спрос и цены. Ключевые слова настраиваются в разделе «Настройки → Темы
          новостей».
        </p>
      )}

      <div className="toolbar">
        <label>{mode === "competitor" ? "Конкурент:" : "Регион:"}&nbsp;</label>
        <select
          value={selected ?? ""}
          onChange={(e) => setSelected(Number(e.target.value))}
        >
          {options.map((o) => (
            <option key={o.id} value={o.id}>
              {o.name}
            </option>
          ))}
        </select>
        <button className="btn primary" onClick={analyze} disabled={busy || selected == null}>
          {busy ? "Анализирую…" : analyzeLabel}
        </button>
        <label className="check">
          <input
            type="checkbox"
            checked={onlyRelevant}
            onChange={(e) => setOnlyRelevant(e.target.checked)}
          />
          только релевантные{hidden > 0 ? ` (скрыто ${hidden})` : ""}
        </label>
      </div>

      {status && <div className="notice">{status}</div>}

      {digest && digest.total > 0 && (
        <div className={`digest ${pressureClass(digest.pressure)}`}>
          <div className="digest-main">
            <span className="digest-value">{digest.pressure}</span>
            <span className="digest-scale">/100</span>
          </div>
          <div className="digest-body">
            <div className="digest-verdict">{digest.verdict}</div>
            <div className="digest-detail">
              Новостной фон за {digest.days} дн.: {digest.relevant} релевантных из {digest.total} —{" "}
              негатив {digest.negative}, нейтрально {digest.neutral}, позитив {digest.positive};
              сильное влияние — {digest.high_impact}.
            </div>
          </div>
        </div>
      )}

      {!news.length && (
        <div className="muted">Новостей пока нет. Нажмите «Собрать и проанализировать…».</div>
      )}

      <div className="news-list">
        {shown.map((n) => (
          <div key={n.id} className={`news-item ${n.sentiment}`}>
            <div className="news-top">
              <span className={`chip ${n.sentiment}`}>{SENT_LABEL[n.sentiment] || n.sentiment}</span>
              <span className={`chip impact-${n.impact}`}>влияние: {n.impact}</span>
              {n.relevance < MIN_RELEVANCE && (
                <span className="chip low-relevance">мало относится к делу</span>
              )}
              {n.horizon && <span className="chip">{HORIZON_LABEL[n.horizon] || n.horizon}</span>}
              <span className="news-source">{n.source}</span>
              {n.published_at && (
                <span className="news-date">
                  {new Date(n.published_at).toLocaleDateString("ru-RU")}
                </span>
              )}
              <span className="news-conf" title="уверенность анализа / релевантность">
                ✓{Math.round(n.confidence * 100)}% · рел. {Math.round(n.relevance * 100)}%
              </span>
            </div>
            <div className="news-title">{n.title}</div>
            {n.summary && n.summary !== n.title && <div className="news-summary">{n.summary}</div>}
            {n.evidence && <div className="news-evidence">«{n.evidence}»</div>}
            <div className="news-foot">
              {n.url && (
                <a className="news-link" href={n.url} target="_blank" rel="noreferrer">
                  источник ↗
                </a>
              )}
              {n.dup_count > 0 && (
                <span className="news-dups" title={n.also_sources}>
                  ещё {n.dup_count} публикац{n.dup_count === 1 ? "ия" : "ий"}
                  {n.also_sources ? `: ${n.also_sources}` : ""}
                </span>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
