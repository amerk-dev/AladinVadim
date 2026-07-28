export interface Region {
  id: number;
  name: string;
  code: string;
}

export interface Competitor {
  id: number;
  name: string;
  website: string;
  news_query: string;
  news_aliases: string;
  active: boolean;
  notes: string;
  created_at: string;
}

export interface Product {
  id: number;
  name: string;
  sku: string;
  category: string;
  our_price: number | null;
}

export interface ProductLink {
  id: number;
  competitor_id: number;
  product_id: number;
  region_id: number;
  url: string;
  scraper_type: string;
  price_selector: string;
  active: boolean;
}

export interface MatrixCell {
  link_id: number | null;
  price: number | null;
  currency: string;
  in_stock: boolean;
  trend_pct: number | null;
  spike: boolean;
  collected_at: string | null;
}

export interface MatrixRow {
  product_id: number;
  product_name: string;
  our_price: number | null;
  cells: Record<string, Record<string, MatrixCell>>;
}

export interface Matrix {
  regions: Region[];
  competitors: Competitor[];
  rows: MatrixRow[];
}

export interface Signal {
  id: number;
  competitor_id: number | null;
  product_id: number | null;
  region_id: number | null;
  kind: string;
  severity: string;
  title: string;
  message: string;
  recommendation: string;
  meta: Record<string, unknown>;
  created_at: string;
}

export interface PricePoint {
  id: number;
  link_id: number;
  price: number | null;
  currency: string;
  in_stock: boolean;
  ok: boolean;
  error: string;
  collected_at: string;
}

export interface NewsItem {
  id: number;
  competitor_id: number | null;
  region_id: number | null;
  scope: string; // "competitor" | "region"
  title: string;
  url: string;
  source: string;
  published_at: string | null;
  summary: string;
  sentiment: string;
  impact: string;
  relevance: number;   // 0..1 — below the threshold it never raises a signal
  confidence: number;  // 0..1 — the analyzer's own certainty
  horizon: string;     // now | weeks | months
  evidence: string;    // quote from the article backing the verdict
  dup_count: number;   // how many other outlets ran the same story
  also_sources: string;
  created_at: string;
}

/** Rolling news background — one article is noise, a fortnight is a trend. */
export interface NewsDigest {
  scope: string;
  days: number;
  total: number;
  relevant: number;
  positive: number;
  neutral: number;
  negative: number;
  high_impact: number;
  supply_signals: number;
  pressure: number; // 0..100
  verdict: string;
}

export interface NewsTopic {
  id: number;
  term: string;
  active: boolean;
}
