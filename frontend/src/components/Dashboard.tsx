import { useEffect, useMemo, useState } from "react";
import { api } from "../api";
import type { Matrix, MatrixCell, PricePoint } from "../types";

function money(v: number | null, cur = "RUB") {
  if (v == null) return "—";
  return `${v.toLocaleString("ru-RU", { maximumFractionDigits: 0 })} ₽`;
}

interface Sel {
  linkId: number;
  label: string;
}

function Cell({
  cell,
  ourPrice,
  onOpen,
}: {
  cell?: MatrixCell;
  ourPrice: number | null;
  onOpen: (linkId: number) => void;
}) {
  if (!cell || (cell.price == null && cell.in_stock)) {
    if (cell && !cell.in_stock)
      return (
        <td className="cell out" onClick={() => cell.link_id && onOpen(cell.link_id)}>
          <span className="badge red">нет в наличии</span>
        </td>
      );
    return <td className="cell empty">—</td>;
  }
  const trend = cell.trend_pct;
  const cheaperThanUs = ourPrice != null && cell.price != null && cell.price < ourPrice;
  return (
    <td
      className={`cell clickable ${cell.spike ? "spike" : ""}`}
      onClick={() => cell.link_id && onOpen(cell.link_id)}
      title="Открыть историю цены"
    >
      <div className="price">{money(cell.price, cell.currency)}</div>
      <div className="cell-meta">
        {trend != null && (
          <span className={`trend ${trend >= 0 ? "up" : "down"}`}>
            {trend >= 0 ? "▲" : "▼"} {Math.abs(trend).toFixed(0)}%
          </span>
        )}
        {cheaperThanUs && <span className="badge amber">дешевле нас</span>}
        {cell.spike && <span className="badge red">скачок</span>}
      </div>
    </td>
  );
}

function HistoryChart({ points }: { points: PricePoint[] }) {
  // Oldest -> newest for plotting.
  const series = useMemo(
    () =>
      [...points]
        .reverse()
        .filter((p) => p.ok)
        .map((p) => ({ v: p.price, t: p.collected_at, in_stock: p.in_stock })),
    [points]
  );
  const valued = series.filter((s) => s.v != null) as { v: number; t: string; in_stock: boolean }[];
  if (valued.length < 2) return <div className="muted">Недостаточно исторических данных для графика.</div>;

  const W = 720;
  const H = 220;
  const pad = { l: 48, r: 12, t: 14, b: 24 };
  const xs = valued.map((_, i) => i);
  const ys = valued.map((s) => s.v);
  const minY = Math.min(...ys);
  const maxY = Math.max(...ys);
  const avg = ys.reduce((a, b) => a + b, 0) / ys.length;
  const spanY = maxY - minY || 1;

  const px = (i: number) => pad.l + (i / (xs.length - 1)) * (W - pad.l - pad.r);
  const py = (v: number) => pad.t + (1 - (v - minY) / spanY) * (H - pad.t - pad.b);

  const path = valued.map((s, i) => `${i === 0 ? "M" : "L"} ${px(i).toFixed(1)} ${py(s.v).toFixed(1)}`).join(" ");
  const avgY = py(avg);
  const last = valued[valued.length - 1];

  // Colours come from the stylesheet so the chart follows the theme.
  const axisLabel = { fill: "var(--muted)", fontSize: 11 };

  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" style={{ maxWidth: 760 }}>
      <line
        x1={pad.l}
        y1={avgY}
        x2={W - pad.r}
        y2={avgY}
        style={{ stroke: "var(--amber)" }}
        strokeDasharray="4 4"
        strokeWidth="1"
      />
      <text x={pad.l + 4} y={avgY - 4} style={{ fill: "var(--amber)", fontSize: 11 }}>
        среднее {money(Math.round(avg))}
      </text>
      <path d={path} fill="none" style={{ stroke: "var(--accent)" }} strokeWidth="2" />
      {valued.map((s, i) => (
        <circle
          key={i}
          cx={px(i)}
          cy={py(s.v)}
          r={i === valued.length - 1 ? 3.5 : 2}
          style={{ fill: "var(--accent)" }}
        />
      ))}
      <text x={pad.l} y={H - 6} style={axisLabel}>
        {new Date(valued[0].t).toLocaleDateString("ru-RU")}
      </text>
      <text x={W - pad.r} y={H - 6} style={axisLabel} textAnchor="end">
        {new Date(last.t).toLocaleDateString("ru-RU")}
      </text>
      <text x={4} y={py(maxY) + 4} style={axisLabel}>
        {money(Math.round(maxY))}
      </text>
      <text x={4} y={py(minY) + 4} style={axisLabel}>
        {money(Math.round(minY))}
      </text>
    </svg>
  );
}

export default function Dashboard() {
  const [matrix, setMatrix] = useState<Matrix | null>(null);
  const [region, setRegion] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [sel, setSel] = useState<Sel | null>(null);
  const [points, setPoints] = useState<PricePoint[] | null>(null);

  useEffect(() => {
    api
      .matrix()
      .then((m) => {
        setMatrix(m);
        if (m.regions.length) setRegion(m.regions[0].code);
      })
      .catch((e) => setError(e.message));
  }, []);

  function openHistory(linkId: number, label: string) {
    setSel({ linkId, label });
    setPoints(null);
    api.linkPrices(linkId).then(setPoints);
  }

  if (error) return <div className="error">Ошибка загрузки: {error}</div>;
  if (!matrix) return <div className="muted">Загрузка…</div>;
  if (!matrix.rows.length)
    return <div className="muted">Нет данных. Добавьте товары и конкурентов в «Настройках».</div>;

  const region_obj = matrix.regions.find((r) => r.code === region);
  // Products and competitors are seeded, links are not — until the user adds
  // some there is nothing to scrape and every cell is empty.
  const hasLinks = matrix.rows.some((row) =>
    Object.values(row.cells).some((byComp) => Object.keys(byComp).length > 0)
  );

  return (
    <div>
      <div className="toolbar">
        <label>Регион:&nbsp;</label>
        <select value={region} onChange={(e) => setRegion(e.target.value)}>
          {matrix.regions.map((r) => (
            <option key={r.code} value={r.code}>
              {r.name}
            </option>
          ))}
        </select>
        <span className="hint">
          «{region_obj?.name}». Клик по цене — история за период. Подсветка: скачки и позиции дешевле нас.
        </span>
      </div>

      {!hasLinks && (
        <div className="notice">
          Ссылок на товары конкурентов пока нет, поэтому собирать нечего. Добавьте страницы товаров
          в «Настройки → Ссылки на товары» и нажмите «⟳ Собрать цены сейчас» — в таблице появятся
          реальные цены.
        </div>
      )}

      <div className="table-wrap">
        <table className="matrix">
          <thead>
            <tr>
              <th className="sticky">Товар</th>
              <th>Наша цена</th>
              {matrix.competitors.map((c) => (
                <th key={c.id}>{c.name}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {matrix.rows.map((row) => (
              <tr key={row.product_id}>
                <td className="sticky product">{row.product_name}</td>
                <td className="our">{money(row.our_price)}</td>
                {matrix.competitors.map((c) => (
                  <Cell
                    key={c.id}
                    cell={row.cells[region]?.[c.name]}
                    ourPrice={row.our_price}
                    onOpen={(linkId) =>
                      openHistory(linkId, `${row.product_name} · ${c.name} · ${region_obj?.name}`)
                    }
                  />
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {sel && (
        <div className="history-panel">
          <div className="history-head">
            <b>История цены:</b> {sel.label}
            <button className="btn small ghost" onClick={() => setSel(null)}>
              Закрыть
            </button>
          </div>
          {points == null ? (
            <div className="muted">Загрузка истории…</div>
          ) : (
            <HistoryChart points={points} />
          )}
        </div>
      )}
    </div>
  );
}
