import type { Listing } from "./api";

export const SOURCE_NAMES: Record<string, string> = {
  bazaraki: "Bazaraki",
  fb_marketplace: "Marketplace",
  fb_groups: "FB group",
  telegram: "Telegram",
  instagram: "Instagram",
  websites: "Websites",
};

export const PLATFORM_NAMES: Record<string, string> = {
  telegram: "Telegram",
  fb_group: "Facebook groups",
  instagram: "Instagram",
  website: "Car websites & dealers",
};

export function sourceName(s: string) {
  return SOURCE_NAMES[s] || s;
}

/** Label for one listing: the site's own name for car websites, otherwise the platform. */
export function listingSource(l: { source: string; channel: string | null }) {
  return l.source === "websites" && l.channel ? l.channel : sourceName(l.source);
}

export function euro(n: number | null | undefined) {
  if (n == null) return "Price on request";
  return "€" + n.toLocaleString("en-GB");
}

export function km(n: number | null | undefined) {
  if (n == null) return null;
  return n >= 1000 ? `${Math.round(n / 1000).toLocaleString("en-GB")}k km` : `${n} km`;
}

export function ago(ts: number | null | undefined) {
  if (!ts) return "";
  const s = Date.now() / 1000 - ts;
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  if (s < 86400 * 30) return `${Math.round(s / 86400)}d ago`;
  return new Date(ts * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "short" });
}

export function dateTime(ts: number) {
  return new Date(ts * 1000).toLocaleString("en-GB", {
    day: "numeric", month: "short", hour: "2-digit", minute: "2-digit",
  });
}

export function specs(l: Listing): string[] {
  return [
    l.year ? String(l.year) : null,
    km(l.mileage_km),
    l.engine_l ? `${l.engine_l.toFixed(1)}L` : null,
    l.fuel,
    l.gearbox,
  ].filter(Boolean) as string[];
}

export function carName(l: Listing) {
  if (l.make && l.model) return `${l.make} ${l.model}`;
  return l.title;
}

/** Price change relative to the first price we saw: negative = dropped. */
export function priceChange(l: Listing): number | null {
  const first = l.first_price ?? l.price_history?.[0]?.price;
  if (first == null || l.price == null || first === l.price) return null;
  return l.price - first;
}
