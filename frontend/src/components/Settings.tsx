import { useEffect, useState } from "react";
import { api } from "../api";
import type { Competitor, NewsTopic, Product, ProductLink, Region } from "../types";

export default function Settings({ onChanged }: { onChanged: () => void }) {
  const [section, setSection] = useState<
    "competitors" | "products" | "regions" | "links" | "topics"
  >("competitors");
  return (
    <div>
      <div className="subtabs">
        {[
          ["competitors", "Конкуренты"],
          ["links", "Ссылки на товары"],
          ["products", "Товары"],
          ["regions", "Регионы"],
          ["topics", "Темы новостей"],
        ].map(([k, label]) => (
          <button
            key={k}
            className={`subtab ${section === k ? "active" : ""}`}
            onClick={() => setSection(k as any)}
          >
            {label}
          </button>
        ))}
      </div>
      {section === "competitors" && <Competitors onChanged={onChanged} />}
      {section === "products" && <Products onChanged={onChanged} />}
      {section === "regions" && <Regions onChanged={onChanged} />}
      {section === "links" && <Links onChanged={onChanged} />}
      {section === "topics" && <Topics onChanged={onChanged} />}
    </div>
  );
}

/* --------------------------- News topics --------------------------- */
function Topics({ onChanged }: { onChanged: () => void }) {
  const [items, setItems] = useState<NewsTopic[]>([]);
  const [draft, setDraft] = useState("");

  const load = () => api.newsTopics().then(setItems);
  useEffect(() => {
    load();
  }, []);

  async function add() {
    const term = draft.trim();
    if (!term) return;
    await api.createNewsTopic({ term, active: true });
    setDraft("");
    await load();
    onChanged();
  }

  return (
    <div className="editor">
      <p className="hint">
        Ключевые слова и темы для поиска региональных рыночных новостей. Поиск идёт как{" "}
        <code>«&lt;Регион&gt; (тема1 OR тема2 …)»</code> по всем активным темам. Отключите тему
        галочкой, чтобы временно исключить её из поиска.
      </p>
      <div className="add-row">
        <input
          placeholder="Напр. полипропилен, стройматериалы, ЖКХ"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && add()}
        />
        <button className="btn primary" onClick={add}>
          Добавить
        </button>
      </div>
      <table className="grid">
        <thead>
          <tr>
            <th>Тема / ключевое слово</th>
            <th>Активна</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {items.map((t) => (
            <tr key={t.id}>
              <td>{t.term}</td>
              <td>
                <input
                  type="checkbox"
                  checked={t.active}
                  onChange={async (e) => {
                    await api.updateNewsTopic(t.id, { term: t.term, active: e.target.checked });
                    await load();
                    onChanged();
                  }}
                />
              </td>
              <td className="actions">
                <button
                  className="btn small danger"
                  onClick={async () => {
                    if (confirm(`Удалить тему «${t.term}»?`)) {
                      await api.deleteNewsTopic(t.id);
                      await load();
                      onChanged();
                    }
                  }}
                >
                  Удл.
                </button>
              </td>
            </tr>
          ))}
          {!items.length && (
            <tr>
              <td colSpan={3} className="muted">
                Тем пока нет — используется список по умолчанию из настроек сервера.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

/* --------------------------- Competitors --------------------------- */
function Competitors({ onChanged }: { onChanged: () => void }) {
  const [items, setItems] = useState<Competitor[]>([]);
  const [draft, setDraft] = useState({
    name: "",
    website: "",
    news_query: "",
    news_aliases: "",
    notes: "",
  });
  const [editId, setEditId] = useState<number | null>(null);
  const [edit, setEdit] = useState({
    name: "",
    website: "",
    news_query: "",
    news_aliases: "",
    notes: "",
    active: true,
  });

  const load = () => api.competitors().then(setItems);
  useEffect(() => {
    load();
  }, []);

  async function add() {
    if (!draft.name.trim()) return;
    await api.createCompetitor(draft);
    setDraft({ name: "", website: "", news_query: "", news_aliases: "", notes: "" });
    await load();
    onChanged();
  }

  return (
    <div className="editor">
      <p className="hint">
        «Запрос новостей» — поисковая фраза для новостных лент (реальные статьи). Для
        неоднозначных названий уточните её, напр. <code>Петрович стройматериалы</code>.
        Пусто — ищем по названию конкурента.
        <br />
        «Синонимы бренда» — варианты написания через запятую (<code>PRO AQUA, Про Аква,
        ПРОАКВА</code>). Статью, где не встречается ни один из них, система считает не про этого
        конкурента и не анализирует — так отсеиваются однофамильцы бренда.
      </p>
      <div className="add-row wrap">
        <input
          placeholder="Название конкурента"
          value={draft.name}
          onChange={(e) => setDraft({ ...draft, name: e.target.value })}
        />
        <input
          placeholder="https://сайт.ру"
          value={draft.website}
          onChange={(e) => setDraft({ ...draft, website: e.target.value })}
        />
        <input
          placeholder="Запрос новостей (опц.)"
          value={draft.news_query}
          onChange={(e) => setDraft({ ...draft, news_query: e.target.value })}
        />
        <input
          placeholder="Синонимы бренда через запятую (опц.)"
          value={draft.news_aliases}
          onChange={(e) => setDraft({ ...draft, news_aliases: e.target.value })}
        />
        <input
          placeholder="Заметки"
          value={draft.notes}
          onChange={(e) => setDraft({ ...draft, notes: e.target.value })}
        />
        <button className="btn primary" onClick={add}>
          Добавить
        </button>
      </div>

      <table className="grid">
        <thead>
          <tr>
            <th>Название</th>
            <th>Сайт</th>
            <th>Запрос новостей</th>
            <th>Синонимы бренда</th>
            <th>Активен</th>
            <th>Заметки</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {items.map((c) =>
            editId === c.id ? (
              <tr key={c.id}>
                <td>
                  <input value={edit.name} onChange={(e) => setEdit({ ...edit, name: e.target.value })} />
                </td>
                <td>
                  <input value={edit.website} onChange={(e) => setEdit({ ...edit, website: e.target.value })} />
                </td>
                <td>
                  <input
                    value={edit.news_query}
                    onChange={(e) => setEdit({ ...edit, news_query: e.target.value })}
                  />
                </td>
                <td>
                  <input
                    value={edit.news_aliases}
                    onChange={(e) => setEdit({ ...edit, news_aliases: e.target.value })}
                  />
                </td>
                <td>
                  <input
                    type="checkbox"
                    checked={edit.active}
                    onChange={(e) => setEdit({ ...edit, active: e.target.checked })}
                  />
                </td>
                <td>
                  <input value={edit.notes} onChange={(e) => setEdit({ ...edit, notes: e.target.value })} />
                </td>
                <td className="actions">
                  <button
                    className="btn small"
                    onClick={async () => {
                      await api.updateCompetitor(c.id, edit);
                      setEditId(null);
                      await load();
                      onChanged();
                    }}
                  >
                    Сохранить
                  </button>
                  <button className="btn small ghost" onClick={() => setEditId(null)}>
                    Отмена
                  </button>
                </td>
              </tr>
            ) : (
              <tr key={c.id}>
                <td>{c.name}</td>
                <td>
                  {c.website && (
                    <a href={c.website} target="_blank" rel="noreferrer">
                      {c.website}
                    </a>
                  )}
                </td>
                <td>{c.news_query || <span className="muted">по названию</span>}</td>
                <td>{c.news_aliases || <span className="muted">только название</span>}</td>
                <td>{c.active ? "да" : "нет"}</td>
                <td>{c.notes}</td>
                <td className="actions">
                  <button
                    className="btn small"
                    onClick={() => {
                      setEditId(c.id);
                      setEdit({
                        name: c.name,
                        website: c.website,
                        news_query: c.news_query,
                        news_aliases: c.news_aliases,
                        notes: c.notes,
                        active: c.active,
                      });
                    }}
                  >
                    Изм.
                  </button>
                  <button
                    className="btn small danger"
                    onClick={async () => {
                      if (confirm(`Удалить ${c.name}?`)) {
                        await api.deleteCompetitor(c.id);
                        await load();
                        onChanged();
                      }
                    }}
                  >
                    Удл.
                  </button>
                </td>
              </tr>
            )
          )}
        </tbody>
      </table>
    </div>
  );
}

/* ----------------------------- Products ---------------------------- */
function Products({ onChanged }: { onChanged: () => void }) {
  const [items, setItems] = useState<Product[]>([]);
  const [draft, setDraft] = useState({ name: "", sku: "", category: "", our_price: "" });

  const load = () => api.products().then(setItems);
  useEffect(() => {
    load();
  }, []);

  async function add() {
    if (!draft.name.trim()) return;
    await api.createProduct({
      name: draft.name,
      sku: draft.sku,
      category: draft.category,
      our_price: draft.our_price ? Number(draft.our_price) : null,
    });
    setDraft({ name: "", sku: "", category: "", our_price: "" });
    await load();
    onChanged();
  }

  return (
    <div className="editor">
      <div className="add-row">
        <input placeholder="Название товара" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
        <input placeholder="Артикул" value={draft.sku} onChange={(e) => setDraft({ ...draft, sku: e.target.value })} />
        <input placeholder="Категория" value={draft.category} onChange={(e) => setDraft({ ...draft, category: e.target.value })} />
        <input placeholder="Наша цена" value={draft.our_price} onChange={(e) => setDraft({ ...draft, our_price: e.target.value })} />
        <button className="btn primary" onClick={add}>
          Добавить
        </button>
      </div>
      <table className="grid">
        <thead>
          <tr>
            <th>Название</th>
            <th>Артикул</th>
            <th>Категория</th>
            <th>Наша цена</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {items.map((p) => (
            <tr key={p.id}>
              <td>{p.name}</td>
              <td>{p.sku}</td>
              <td>{p.category}</td>
              <td>{p.our_price ?? "—"}</td>
              <td className="actions">
                <button
                  className="btn small danger"
                  onClick={async () => {
                    if (confirm(`Удалить ${p.name}?`)) {
                      await api.deleteProduct(p.id);
                      await load();
                      onChanged();
                    }
                  }}
                >
                  Удл.
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ----------------------------- Regions ----------------------------- */
function Regions({ onChanged }: { onChanged: () => void }) {
  const [items, setItems] = useState<Region[]>([]);
  const [draft, setDraft] = useState({ name: "", code: "" });

  const load = () => api.regions().then(setItems);
  useEffect(() => {
    load();
  }, []);

  return (
    <div className="editor">
      <div className="add-row">
        <input placeholder="Название региона" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
        <input placeholder="Код (напр. msk)" value={draft.code} onChange={(e) => setDraft({ ...draft, code: e.target.value })} />
        <button
          className="btn primary"
          onClick={async () => {
            if (!draft.name.trim() || !draft.code.trim()) return;
            await api.createRegion(draft);
            setDraft({ name: "", code: "" });
            await load();
            onChanged();
          }}
        >
          Добавить
        </button>
      </div>
      <table className="grid">
        <thead>
          <tr>
            <th>Название</th>
            <th>Код</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {items.map((r) => (
            <tr key={r.id}>
              <td>{r.name}</td>
              <td>{r.code}</td>
              <td className="actions">
                <button
                  className="btn small danger"
                  onClick={async () => {
                    if (confirm(`Удалить ${r.name}?`)) {
                      await api.deleteRegion(r.id);
                      await load();
                      onChanged();
                    }
                  }}
                >
                  Удл.
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ------------------------------ Links ------------------------------ */
function Links({ onChanged }: { onChanged: () => void }) {
  const [links, setLinks] = useState<ProductLink[]>([]);
  const [comps, setComps] = useState<Competitor[]>([]);
  const [products, setProducts] = useState<Product[]>([]);
  const [regions, setRegions] = useState<Region[]>([]);
  const [scrapers, setScrapers] = useState<string[]>([]);
  const [filterComp, setFilterComp] = useState<number | "all">("all");
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState({
    competitor_id: 0,
    product_id: 0,
    region_id: 0,
    url: "",
    scraper_type: "generic",
    price_selector: "",
  });

  async function load() {
    const [l, c, p, r, s] = await Promise.all([
      api.links(),
      api.competitors(),
      api.products(),
      api.regions(),
      api.scrapers(),
    ]);
    setLinks(l);
    setComps(c);
    setProducts(p);
    setRegions(r);
    setScrapers(s);
    setDraft((d) => ({
      ...d,
      competitor_id: d.competitor_id || c[0]?.id || 0,
      product_id: d.product_id || p[0]?.id || 0,
      region_id: d.region_id || r[0]?.id || 0,
    }));
  }
  useEffect(() => {
    load();
  }, []);

  const cname = (id: number) => comps.find((x) => x.id === id)?.name ?? id;
  const pname = (id: number) => products.find((x) => x.id === id)?.name ?? id;
  const rname = (id: number) => regions.find((x) => x.id === id)?.name ?? id;

  const shown = links.filter((l) => filterComp === "all" || l.competitor_id === filterComp);

  return (
    <div className="editor">
      <p className="hint">
        Ссылки — это то, что отслеживается: страница товара конкурента в конкретном регионе. Цены
        берутся только отсюда, поэтому URL должен вести на реальную страницу товара. Тип парсера:{" "}
        <code>generic</code> — магазин отдаёт готовый HTML (быстро, подходит большинству);{" "}
        <code>lemana</code> — то же с селекторами под Lemana Pro; <code>browser</code> — цена
        появляется только после JS, страница рендерится в headless-браузере (медленнее в ~10 раз,
        включайте точечно). Сайты с анти-бот защитой не читаются ни одним из них.
      </p>

      <div className="add-row wrap">
        <select value={draft.competitor_id} onChange={(e) => setDraft({ ...draft, competitor_id: Number(e.target.value) })}>
          {comps.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <select value={draft.product_id} onChange={(e) => setDraft({ ...draft, product_id: Number(e.target.value) })}>
          {products.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </select>
        <select value={draft.region_id} onChange={(e) => setDraft({ ...draft, region_id: Number(e.target.value) })}>
          {regions.map((r) => (
            <option key={r.id} value={r.id}>
              {r.name}
            </option>
          ))}
        </select>
        <input
          placeholder="URL страницы товара"
          value={draft.url}
          onChange={(e) => setDraft({ ...draft, url: e.target.value })}
        />
        <select value={draft.scraper_type} onChange={(e) => setDraft({ ...draft, scraper_type: e.target.value })}>
          {scrapers.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
        <input
          placeholder="CSS-селектор (опц.)"
          value={draft.price_selector}
          onChange={(e) => setDraft({ ...draft, price_selector: e.target.value })}
        />
        <button
          className="btn primary"
          onClick={async () => {
            if (!draft.url.trim()) return;
            setError(null);
            try {
              await api.createLink({ ...draft, active: true });
            } catch (e: any) {
              // The URL and scraper type are validated server-side; without
              // this the button would just silently do nothing.
              setError(e.message);
              return;
            }
            setDraft({ ...draft, url: "", price_selector: "" });
            await load();
            onChanged();
          }}
        >
          Добавить ссылку
        </button>
      </div>

      {error && <div className="error">Не удалось добавить ссылку — {error}</div>}

      <div className="toolbar">
        <label>Фильтр:&nbsp;</label>
        <select
          value={String(filterComp)}
          onChange={(e) => setFilterComp(e.target.value === "all" ? "all" : Number(e.target.value))}
        >
          <option value="all">Все конкуренты</option>
          {comps.map((c) => (
            <option key={c.id} value={c.id}>
              {c.name}
            </option>
          ))}
        </select>
        <span className="hint">Ссылок: {shown.length}</span>
      </div>

      <table className="grid">
        <thead>
          <tr>
            <th>Конкурент</th>
            <th>Товар</th>
            <th>Регион</th>
            <th>URL</th>
            <th>Парсер</th>
            <th>Актив.</th>
            <th></th>
          </tr>
        </thead>
        <tbody>
          {shown.map((l) => (
            <tr key={l.id}>
              <td>{cname(l.competitor_id)}</td>
              <td>{pname(l.product_id)}</td>
              <td>{rname(l.region_id)}</td>
              <td className="url-cell">
                <a href={l.url} target="_blank" rel="noreferrer">
                  {l.url}
                </a>
              </td>
              <td>
                <select
                  value={l.scraper_type}
                  onChange={async (e) => {
                    await api.updateLink(l.id, { ...l, scraper_type: e.target.value });
                    await load();
                  }}
                >
                  {scrapers.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </td>
              <td>
                <input
                  type="checkbox"
                  checked={l.active}
                  onChange={async (e) => {
                    await api.updateLink(l.id, { ...l, active: e.target.checked });
                    await load();
                  }}
                />
              </td>
              <td className="actions">
                <button
                  className="btn small danger"
                  onClick={async () => {
                    await api.deleteLink(l.id);
                    await load();
                    onChanged();
                  }}
                >
                  Удл.
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
