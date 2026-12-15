export type Listing = {
  id: number;
  source: string;
  source_id: string;
  url: string;
  title: string;
  description: string;
  price: number | null;
  make: string | null;
  model: string | null;
  year: number | null;
  mileage_km: number | null;
  engine_l: number | null;
  fuel: string | null;
  gearbox: string | null;
  body: string | null;
  color: string | null;
  drivetrain: string | null;
  district: string | null;
  location: string | null;
  images: string[];
  seller: string | null;
  channel: string | null;
  posted_at: number | null;
  first_seen: number;
  last_seen: number;
  status: "active" | "sold" | "pending" | "removed";
  saved: boolean;
  first_price?: number | null;
  price_history?: { price: number; seen_at: number }[];
  also_on?: { id: number; source: string; url: string; price: number | null }[];
};

export type Facets = {
  total: number;
  makes: { name: string; count: number }[];
  models: Record<string, { name: string; count: number }[]>;
  fuel: string[];
  gearbox: string[];
  body: string[];
  color: string[];
  drivetrain: string[];
  district: string[];
  source: string[];
};

export type Filters = {
  q: string;
  make: string[];
  model: string[];
  fuel: string[];
  gearbox: string[];
  body: string[];
  color: string[];
  drivetrain: string[];
  district: string[];
  source: string[];
  year_min: string;
  year_max: string;
  price_min: string;
  price_max: string;
  km_max: string;
  engine_min: string;
  engine_max: string;
  include_unknown: boolean;
  sort: string;
};

export const emptyFilters: Filters = {
  q: "", make: [], model: [], fuel: [], gearbox: [], body: [], color: [], drivetrain: [], district: [], source: [],
  year_min: "", year_max: "", price_min: "", price_max: "", km_max: "", engine_min: "", engine_max: "",
  include_unknown: true, sort: "newest",
};

export type Channel = {
  platform: string; handle: string; title: string; kind: string; enabled: number;
  last_checked: number | null; hits: number; checks: number;
};

export type Run = {
  id: number; started_at: number; finished_at: number | null; trigger: string; status: string; cost_usd: number;
  summary: {
    sources?: Record<string, { found: number; new: number; price: number; status: number; error?: string; seconds?: number }>;
    saved?: { checked: number; price: number; status: number };
    notes?: string[];
  };
};

export type Status = {
  running: boolean;
  runs: Run[];
  monid_balance: number | null;
  month_cost: number;
  schedule: { times: string[]; days: number[]; enabled: boolean };
  channels: Channel[];
  telegram_account: boolean;
  facebook_account: boolean;
  instagram_account: boolean;
  monid_key: boolean;
  version: string;
  update_log: string;
  sources: string[];
  settings: Settings;
};

export type Settings = { monthly_budget: number | null; sources_off: string[] };

export type LiveSource = { state: "running" | "done" | "error"; found?: number; new?: number; sold?: number; error?: string };
export type LiveJob = { id: string; done: boolean; sources: Record<string, LiveSource>; cost_usd: number; notes: string[] };

export type LoginState = { state: string; message?: string };

export class AuthError extends Error {}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, {
    ...init,
    credentials: "same-origin",
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
  });
  if (r.status === 401) throw new AuthError("login required");
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
}

export function filtersToQuery(f: Filters, offset = 0): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(f)) {
    if (Array.isArray(v)) {
      if (v.length) p.set(k, v.join(","));
    } else if (typeof v === "boolean") {
      p.set(k, v ? "1" : "0");
    } else if (v) {
      p.set(k, v);
    }
  }
  p.set("limit", "40");
  p.set("offset", String(offset));
  return p.toString();
}

export const api = {
  login: (password: string) => req("/api/login", { method: "POST", body: JSON.stringify({ password }) }),
  me: () => req("/api/me"),
  listings: (f: Filters, offset = 0) =>
    req<{ total: number; items: Listing[] }>(`/api/listings?${filtersToQuery(f, offset)}`),
  listing: (id: number) => req<Listing>(`/api/listings/${id}`),
  live: (f: Filters) => req<LiveJob>(`/api/live?${filtersToQuery(f)}`, { method: "POST" }),
  liveStatus: (id: string) => req<LiveJob>(`/api/live/${id}`),
  save: (id: number, saved: boolean) =>
    req(`/api/listings/${id}/save`, { method: "POST", body: JSON.stringify({ saved }) }),
  saved: () => req<{ items: Listing[] }>("/api/saved"),
  facets: () => req<Facets>("/api/facets"),
  status: () => req<Status>("/api/status"),
  refresh: () => req<{ started: boolean; reason?: string }>("/api/refresh", { method: "POST" }),
  setSchedule: (s: Status["schedule"]) => req("/api/schedule", { method: "PUT", body: JSON.stringify(s) }),
  accountStep: (platform: "telegram" | "facebook" | "instagram", body: Record<string, string>) =>
    req<LoginState>(`/api/accounts/${platform}`, { method: "POST", body: JSON.stringify(body) }),
  accountLogout: (platform: "telegram" | "facebook" | "instagram") => req(`/api/accounts/${platform}`, { method: "DELETE" }),
  update: () => req("/api/update", { method: "POST" }),
  setMonidKey: (key: string) =>
    req<{ ok: boolean; balance?: number; error?: string }>("/api/monid", { method: "PUT", body: JSON.stringify({ key }) }),
  setSettings: (s: Settings) => req<Settings>("/api/settings", { method: "PUT", body: JSON.stringify(s) }),
  addChannel: (platform: string, handle: string) =>
    req("/api/channels", { method: "POST", body: JSON.stringify({ platform, handle }) }),
  toggleChannel: (platform: string, handle: string, enabled: boolean) =>
    req("/api/channels", { method: "PATCH", body: JSON.stringify({ platform, handle, enabled }) }),
};
