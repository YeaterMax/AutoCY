import { useCallback, useEffect, useRef, useState } from "react";
import { api, AuthError, emptyFilters, type Facets, type Filters, type Listing, type LiveJob } from "./api";
import { activeFilterCount, FilterSheet } from "./components/FilterSheet";
import { DetailSheet } from "./components/DetailSheet";
import { ListingCard } from "./components/ListingCard";
import { StatusPage } from "./components/StatusPage";
import { sourceName } from "./format";
import { CarIcon, FilterIcon, HeartIcon, PulseIcon, SearchIcon } from "./icons";

type Tab = "search" | "saved" | "status";
const FILTERS_KEY = "autocy.filters";

function loadFilters(): Filters {
  try {
    return { ...emptyFilters, ...JSON.parse(localStorage.getItem(FILTERS_KEY) || "{}") };
  } catch {
    return emptyFilters;
  }
}

function Login({ onDone }: { onDone: () => void }) {
  const [pw, setPw] = useState("");
  const [err, setErr] = useState("");
  return (
    <div className="login">
      <form onSubmit={async (e) => {
        e.preventDefault();
        try { await api.login(pw); onDone(); } catch { setErr("Wrong password"); }
      }}>
        <img src="/icon.svg" alt="" width={64} height={64} style={{ margin: "0 auto", borderRadius: 16 }} />
        <h1 className="page-title">AutoCY</h1>
        <input className="field" type="password" autoFocus placeholder="Password" value={pw} onChange={(e) => setPw(e.target.value)} />
        {err && <div className="err">{err}</div>}
        <button className="btn primary block">Sign in</button>
      </form>
    </div>
  );
}

function LiveStrip({ job }: { job: LiveJob | null }) {
  if (!job || !Object.keys(job.sources).length) return null;
  const problems = [
    ...Object.entries(job.sources).filter(([, s]) => s.error).map(([name, s]) => `${sourceName(name)}: ${s.error}`),
    ...(job.notes || []),
  ];
  return (
    <div className="live">
      <div className="live-row">
        {!job.done && <span className="spinner small" />}
        <span>{job.done ? "Checked live:" : "Checking live:"}</span>
        {Object.entries(job.sources).map(([name, s]) => (
          <span key={name} className={`live-src ${s.state}`}>
            {sourceName(name)}{" "}
            {s.state === "running" ? "…" : s.state === "error" ? "✕" : s.new ? `+${s.new}` : "✓"}
          </span>
        ))}
        {job.done && job.cost_usd > 0 && <span>${job.cost_usd.toFixed(3)}</span>}
      </div>
      {problems.map((p) => <div key={p} className="live-note">{p}</div>)}
    </div>
  );
}

function ListingGrid({ items, loading, onOpen, onSave }: {
  items: Listing[]; loading: boolean; onOpen: (id: number) => void; onSave: (l: Listing, saved: boolean) => void;
}) {
  if (loading && !items.length) {
    return <div className="grid">{Array.from({ length: 6 }, (_, i) => <div key={i} className="skeleton" />)}</div>;
  }
  return (
    <div className="grid">
      {items.map((l) => <ListingCard key={l.id} listing={l} onOpen={() => onOpen(l.id)} onSave={(s) => onSave(l, s)} />)}
    </div>
  );
}

export default function App() {
  const [authed, setAuthed] = useState<boolean | null>(null);
  const [tab, setTab] = useState<Tab>("search");
  const [filters, setFilters] = useState<Filters>(loadFilters);
  const [query, setQuery] = useState(filters.q);
  const [facets, setFacets] = useState<Facets | null>(null);
  const [items, setItems] = useState<Listing[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [saved, setSaved] = useState<Listing[]>([]);
  const [showFilters, setShowFilters] = useState(false);
  const [openId, setOpenId] = useState<number | null>(null);
  const reqId = useRef(0);
  const [liveJob, setLiveJob] = useState<LiveJob | null>(null);
  const liveId = useRef(0);
  const filtersRef = useRef(filters);
  filtersRef.current = filters;

  const guard = useCallback((e: unknown) => {
    if (e instanceof AuthError) setAuthed(false);
    else console.error(e);
  }, []);

  useEffect(() => { api.me().then(() => setAuthed(true)).catch((e) => (e instanceof AuthError ? setAuthed(false) : setAuthed(true))); }, []);

  const search = useCallback(async (f: Filters, offset = 0) => {
    const id = ++reqId.current;
    setLoading(true);
    try {
      const r = await api.listings(f, offset);
      if (id !== reqId.current) return;
      setItems((cur) => (offset ? [...cur, ...r.items] : r.items));
      setTotal(r.total);
    } catch (e) { guard(e); } finally { if (id === reqId.current) setLoading(false); }
  }, [guard]);

  useEffect(() => {
    if (!authed) return;
    try { localStorage.setItem(FILTERS_KEY, JSON.stringify(filters)); } catch { /* private mode */ }
    search(filters);
  }, [filters, authed, search]);

  // Ask the platforms for these filters right now; reload the list each time a platform answers.
  useEffect(() => {
    if (!authed) return;
    const id = ++liveId.current;
    let timer: ReturnType<typeof setTimeout>;
    const poll = (job: LiveJob, finished: number) => {
      if (id !== liveId.current) return;
      setLiveJob(job);
      const nowFinished = Object.values(job.sources).filter((s) => s.state !== "running").length;
      if (nowFinished > finished) search(filtersRef.current);
      if (!job.done) timer = setTimeout(() => api.liveStatus(job.id).then((j) => poll(j, nowFinished)).catch(guard), 1500);
    };
    timer = setTimeout(() => api.live(filters).then((j) => poll(j, 0)).catch(guard), 700);
    return () => clearTimeout(timer);
  }, [filters.make, filters.model, filters.district, filters.source, filters.price_min, filters.price_max,
      filters.q, authed]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => { if (authed) api.facets().then(setFacets).catch(guard); }, [authed, guard]);
  useEffect(() => { if (authed && tab === "saved") api.saved().then((r) => setSaved(r.items)).catch(guard); }, [authed, tab, guard]);

  // Debounce the free-text search box.
  useEffect(() => {
    if (query === filters.q) return;
    const t = setTimeout(() => setFilters((f) => ({ ...f, q: query })), 350);
    return () => clearTimeout(t);
  }, [query, filters.q]);

  const onSave = async (l: Listing, s: boolean) => {
    try {
      await api.save(l.id, s);
      markSaved(l.id, s);
    } catch (e) { guard(e); }
  };
  const markSaved = (id: number, s: boolean) => {
    setItems((cur) => cur.map((x) => (x.id === id ? { ...x, saved: s } : x)));
    setSaved((cur) => (s ? cur : cur.filter((x) => x.id !== id)));
  };

  if (authed === null) return null;
  if (!authed) return <Login onDone={() => setAuthed(true)} />;
  const nFilters = activeFilterCount(filters);

  return (
    <div className="app">
      <header className="topbar">
        <div className="topbar-row">
          {tab === "search" ? (
            <>
              <label className="search">
                <SearchIcon size={18} />
                <input type="search" placeholder="Search cars, e.g. Yaris hybrid" value={query} onChange={(e) => setQuery(e.target.value)} />
              </label>
              <button className="icon-btn" onClick={() => setShowFilters(true)} aria-label="Filters">
                <FilterIcon />
                {nFilters > 0 && <span className="badge">{nFilters}</span>}
              </button>
            </>
          ) : (
            <div className="brand"><img className="brand-mark" src="/icon.svg" alt="" />AutoCY</div>
          )}
        </div>
      </header>

      {tab === "search" && (
        <main className="page">
          <div className="toolbar">
            <span className="subtle">{loading && !items.length ? "Searching…" : `${total.toLocaleString("en-GB")} cars`}</span>
            <select className="select" value={filters.sort} onChange={(e) => setFilters({ ...filters, sort: e.target.value })}>
              <option value="newest">Newest</option>
              <option value="price_asc">Price: low to high</option>
              <option value="price_desc">Price: high to low</option>
              <option value="km_asc">Lowest mileage</option>
              <option value="year_desc">Newest year</option>
            </select>
          </div>
          <LiveStrip job={liveJob} />
          <ListingGrid items={items} loading={loading} onOpen={setOpenId} onSave={onSave} />
          {!loading && items.length === 0 && !(liveJob && !liveJob.done) && (
            <div className="empty">
              <CarIcon size={36} />
              <h3>No cars match</h3>
              <p>{facets?.total ? "Try fewer filters." : "Nothing collected yet. Start a search from the Sources tab."}</p>
            </div>
          )}
          {items.length < total && (
            <button className="btn load-more" onClick={() => search(filters, items.length)} disabled={loading}>
              {loading ? <span className="spinner" /> : "Show more"}
            </button>
          )}
        </main>
      )}

      {tab === "saved" && (
        <main className="page">
          <h1 className="page-title">Saved</h1>
          <p className="subtle" style={{ marginTop: 0, marginBottom: 14 }}>
            Price changes and sold status update with every search.
          </p>
          <ListingGrid items={saved} loading={false} onOpen={setOpenId} onSave={onSave} />
          {saved.length === 0 && (
            <div className="empty"><HeartIcon size={36} /><h3>Nothing saved yet</h3><p>Tap the heart on any listing to keep it here.</p></div>
          )}
        </main>
      )}

      {tab === "status" && <StatusPage />}

      <nav className="tabbar">
        <button className={`tab ${tab === "search" ? "active" : ""}`} onClick={() => setTab("search")}><SearchIcon size={22} />Search</button>
        <button className={`tab ${tab === "saved" ? "active" : ""}`} onClick={() => setTab("saved")}><HeartIcon size={22} />Saved</button>
        <button className={`tab ${tab === "status" ? "active" : ""}`} onClick={() => setTab("status")}><PulseIcon size={22} />Sources</button>
      </nav>

      {showFilters && (
        <FilterSheet value={filters} facets={facets} onClose={() => setShowFilters(false)}
                     onApply={(f) => { setFilters(f); setShowFilters(false); }} />
      )}
      {openId != null && <DetailSheet id={openId} onClose={() => setOpenId(null)} onSaved={markSaved} />}
    </div>
  );
}
