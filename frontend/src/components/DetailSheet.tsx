import { useEffect, useState } from "react";
import { api, type Listing } from "../api";
import { ago, dateTime, euro, listingSource, sourceName } from "../format";
import { CloseIcon, ExternalIcon, HeartIcon, PhotoIcon } from "../icons";
import { PriceDelta } from "./ListingCard";

export function DetailSheet({ id, onClose, onSaved }: {
  id: number; onClose: () => void; onSaved: (id: number, saved: boolean) => void;
}) {
  const [l, setL] = useState<Listing | null>(null);
  const [photo, setPhoto] = useState(0);

  useEffect(() => {
    api.listing(id).then(setL).catch(() => onClose());
  }, [id]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const toggle = async () => {
    if (!l) return;
    await api.save(l.id, !l.saved);
    setL({ ...l, saved: !l.saved });
    onSaved(l.id, !l.saved);
  };

  const rows: [string, string | null][] = l ? [
    ["Brand", l.make], ["Model", l.model], ["Year", l.year ? String(l.year) : null],
    ["Mileage", l.mileage_km != null ? `${l.mileage_km.toLocaleString("en-GB")} km` : null],
    ["Engine", l.engine_l ? `${l.engine_l.toFixed(1)} L` : null], ["Fuel", l.fuel], ["Gearbox", l.gearbox],
    ["Body", l.body], ["Colour", l.color], ["Drivetrain", l.drivetrain], ["Location", l.location || l.district],
    ["Seller", l.seller],
  ] : [];

  return (
    <div className="overlay" onClick={onClose}>
      <div className="sheet wide" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Listing">
        <div className="sheet-head">
          <h2>{l ? (l.source === "websites" ? listingSource(l) : sourceName(l.source) + (l.channel ? ` · ${l.channel}` : ""))
            : "Loading…"}</h2>
          <button className="icon-btn" onClick={onClose} aria-label="Close"><CloseIcon /></button>
        </div>
        <div className="sheet-body" style={{ padding: 0 }}>
          {!l ? <div className="skeleton" style={{ margin: 16 }} /> : (
            <>
              <div style={{ position: "relative" }}>
                {l.images.length ? (
                  <div className="gallery" onScroll={(e) => {
                    const el = e.currentTarget;
                    setPhoto(Math.round(el.scrollLeft / el.clientWidth));
                  }}>
                    {l.images.map((src) => <img key={src} src={src} alt="" loading="lazy" referrerPolicy="no-referrer" />)}
                  </div>
                ) : <div className="gallery thumb-empty"><PhotoIcon size={32} /></div>}
                {l.images.length > 1 && <span className="gallery-count">{photo + 1} / {l.images.length}</span>}
              </div>
              <div className="detail-top">
                <div className="price-row">
                  <span className="price" style={{ fontSize: 26 }}>{euro(l.price)}</span>
                  <PriceDelta listing={l} />
                  {l.status !== "active" && <span className="delta up" style={{ textTransform: "capitalize" }}>{l.status}</span>}
                </div>
                <h1 className="detail-title">{l.title}</h1>
                <div className="subtle">Posted {ago(l.posted_at || l.first_seen)} · last seen {ago(l.last_seen)}</div>
              </div>
              <dl className="spec-grid">
                {rows.map(([k, v]) => (
                  <div className="spec" key={k}><dt>{k}</dt><dd>{v || <span className="subtle">—</span>}</dd></div>
                ))}
              </dl>
              {l.price_history && l.price_history.length > 1 && (
                <div className="section">
                  <h3>Price history</h3>
                  <div className="history">
                    {l.price_history.map((p) => (
                      <div className="history-row" key={p.seen_at}><span>{dateTime(p.seen_at)}</span><b>{euro(p.price)}</b></div>
                    ))}
                  </div>
                </div>
              )}
              {l.also_on && l.also_on.length > 0 && (
                <div className="section">
                  <h3>Also listed on</h3>
                  <div className="chips">
                    {l.also_on.map((o) => (
                      <a key={o.id} className="chip" href={o.url} target="_blank" rel="noreferrer">
                        {sourceName(o.source)} · {euro(o.price)}
                      </a>
                    ))}
                  </div>
                </div>
              )}
              {l.description && (
                <div className="section">
                  <h3>Description</h3>
                  <div className="desc">{l.description}</div>
                </div>
              )}
            </>
          )}
        </div>
        {l && (
          <div className="sheet-foot">
            <button className="btn" onClick={toggle}>
              <HeartIcon size={18} filled={l.saved} /> {l.saved ? "Saved" : "Save"}
            </button>
            <a className="btn primary" href={l.url} target="_blank" rel="noreferrer">
              Open on {listingSource(l)} <ExternalIcon size={16} />
            </a>
          </div>
        )}
      </div>
    </div>
  );
}
