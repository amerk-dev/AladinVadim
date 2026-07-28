import type {
  Competitor,
  Matrix,
  NewsDigest,
  NewsItem,
  NewsTopic,
  PricePoint,
  Product,
  ProductLink,
  Region,
  Signal,
} from "./types";

type AnalyzeResult = {
  found?: number;
  irrelevant_dropped?: number;
  duplicates_folded?: number;
  analyzed: number;
  by_llm?: number;
  signals_created: number;
  analyzer: string;
  note?: string | null;
};

const BASE = (import.meta as any).env?.VITE_API_BASE || "/api";

/** Turn a FastAPI error body into something worth showing a user.
 *
 * `detail` is either a plain string (HTTPException) or a list of validation
 * errors; the raw JSON is unreadable in a toast. */
function errorMessage(status: number, statusText: string, body: string): string {
  try {
    const { detail } = JSON.parse(body);
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      const parts = detail.map((d: any) => {
        const field = Array.isArray(d.loc) ? d.loc[d.loc.length - 1] : null;
        const msg = String(d.msg ?? "").replace(/^Value error,\s*/, "");
        return field && field !== "body" ? `${field}: ${msg}` : msg;
      });
      if (parts.length) return parts.join("; ");
    }
  } catch {
    /* not JSON — fall through to the raw text */
  }
  return body ? `${status} ${statusText}: ${body}` : `${status} ${statusText}`;
}

async function req<T>(path: string, opts: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new Error(errorMessage(res.status, res.statusText, text));
  }
  if (res.status === 204) return undefined as T;
  return res.json();
}

export const api = {
  // Reads
  matrix: () => req<Matrix>("/dashboard/matrix"),
  regions: () => req<Region[]>("/regions"),
  competitors: () => req<Competitor[]>("/competitors"),
  products: () => req<Product[]>("/products"),
  links: (competitorId?: number) =>
    req<ProductLink[]>(`/links${competitorId ? `?competitor_id=${competitorId}` : ""}`),
  signals: () => req<Signal[]>("/signals?limit=100"),
  news: (competitorId?: number, minRelevance?: number) =>
    req<NewsItem[]>(
      `/news?scope=competitor${competitorId ? `&competitor_id=${competitorId}` : ""}` +
        (minRelevance != null ? `&min_relevance=${minRelevance}` : "")
    ),
  regionNews: (regionId?: number, minRelevance?: number) =>
    req<NewsItem[]>(
      `/news?scope=region${regionId ? `&region_id=${regionId}` : ""}` +
        (minRelevance != null ? `&min_relevance=${minRelevance}` : "")
    ),
  newsDigest: (scope: "competitor" | "region", id?: number) =>
    req<NewsDigest>(
      `/news/digest?scope=${scope}` +
        (id ? `&${scope === "competitor" ? "competitor_id" : "region_id"}=${id}` : "")
    ),
  newsTopics: () => req<NewsTopic[]>("/news-topics"),
  scrapers: () => req<string[]>("/meta/scrapers"),
  linkPrices: (linkId: number, limit = 60) =>
    req<PricePoint[]>(`/links/${linkId}/prices?limit=${limit}`),

  // Actions
  collect: (competitorId?: number) =>
    req<{ links: number; collected: number; failed: number; news_signals_verified?: number }>(
      `/collect${competitorId ? `?competitor_id=${competitorId}` : ""}`,
      { method: "POST" }
    ),
  analyzeNews: (competitorId: number) =>
    req<AnalyzeResult>(`/competitors/${competitorId}/analyze-news`, { method: "POST" }),
  analyzeRegionNews: (regionId: number) =>
    req<AnalyzeResult>(`/regions/${regionId}/analyze-news`, { method: "POST" }),
  clearSignals: () => req("/signals", { method: "DELETE" }),

  // News topics CRUD
  createNewsTopic: (b: Partial<NewsTopic>) =>
    req<NewsTopic>("/news-topics", { method: "POST", body: JSON.stringify(b) }),
  updateNewsTopic: (id: number, b: Partial<NewsTopic>) =>
    req<NewsTopic>(`/news-topics/${id}`, { method: "PUT", body: JSON.stringify(b) }),
  deleteNewsTopic: (id: number) => req(`/news-topics/${id}`, { method: "DELETE" }),

  // Competitor CRUD
  createCompetitor: (b: Partial<Competitor>) =>
    req<Competitor>("/competitors", { method: "POST", body: JSON.stringify(b) }),
  updateCompetitor: (id: number, b: Partial<Competitor>) =>
    req<Competitor>(`/competitors/${id}`, { method: "PUT", body: JSON.stringify(b) }),
  deleteCompetitor: (id: number) => req(`/competitors/${id}`, { method: "DELETE" }),

  // Product CRUD
  createProduct: (b: Partial<Product>) =>
    req<Product>("/products", { method: "POST", body: JSON.stringify(b) }),
  updateProduct: (id: number, b: Partial<Product>) =>
    req<Product>(`/products/${id}`, { method: "PUT", body: JSON.stringify(b) }),
  deleteProduct: (id: number) => req(`/products/${id}`, { method: "DELETE" }),

  // Region CRUD
  createRegion: (b: Partial<Region>) =>
    req<Region>("/regions", { method: "POST", body: JSON.stringify(b) }),
  deleteRegion: (id: number) => req(`/regions/${id}`, { method: "DELETE" }),

  // Link CRUD
  createLink: (b: Partial<ProductLink>) =>
    req<ProductLink>("/links", { method: "POST", body: JSON.stringify(b) }),
  updateLink: (id: number, b: Partial<ProductLink>) =>
    req<ProductLink>(`/links/${id}`, { method: "PUT", body: JSON.stringify(b) }),
  deleteLink: (id: number) => req(`/links/${id}`, { method: "DELETE" }),
};
