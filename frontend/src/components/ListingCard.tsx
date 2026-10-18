import type { Listing } from "../api";
import { ago, carName, euro, listingSource, priceChange, specs } from "../format";
import { HeartIcon, PhotoIcon } from "../icons";

export const SOURCE_COLORS: Record<string, string> = {
  bazaraki: "#e8a33d",
  fb_marketplace: "#4c8df6",
  fb_groups: "#7b83f0",
  telegram: "#3ea9de",
  instagram: "#e2577f",
  websites: "#3fb68b",
};

export function PriceDelta({ listing }: { listing: Listing }) {
  const d = priceChange(listing);
  if (!d) return null;
  return <span className={`delta ${d < 0 ? "down" : "up"}`}>{d < 0 ? "↓" : "↑"} {euro(Math.abs(d))}</span>;
}

export function ListingCard({ listing, onOpen, onSave }: {
  listing: Listing; onOpen: () => void; onSave: (saved: boolean) => void;
}) {
  const l = listing;
  return (
    <article className="card" onClick={onOpen}>
      <div className="thumb">
        {l.images[0] ? (
          <img src={l.images[0]} alt="" loading="lazy" referrerPolicy="no-referrer"
               onError={(e) => ((e.target as HTMLImageElement).style.display = "none")} />
        ) : (
          <div className="thumb-empty"><PhotoIcon size={28} /></div>
        )}
        <span className="chip-src">
          <span className="dot" style={{ background: SOURCE_COLORS[l.source] }} />
          {listingSource(l)}
        </span>
        <button className={`save-btn ${l.saved ? "on" : ""}`} aria-label={l.saved ? "Unsave" : "Save"}
                onClick={(e) => { e.stopPropagation(); onSave(!l.saved); }}>
          <HeartIcon size={18} filled={l.saved} />
        </button>
        {l.status !== "active" && <span className={`status-flag ${l.status}`}>{l.status}</span>}
      </div>
      <div className="card-body">
        <div className="price-row">
          <span className="price">{euro(l.price)}</span>
          <PriceDelta listing={l} />
        </div>
        <div className="car-name">{carName(l)}</div>
        <div className="specs">{specs(l).map((s) => <span key={s}>{s}</span>)}</div>
        <div className="meta">
          <span>{l.location || l.district || l.channel || ""}</span>
          <span>{ago(l.posted_at || l.first_seen)}</span>
        </div>
      </div>
    </article>
  );
}
