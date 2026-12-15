import { useEffect, useState } from "react";
import { api, type Settings, type Status } from "../api";
import { ago, dateTime, PLATFORM_NAMES, sourceName } from "../format";
import { RefreshIcon } from "../icons";
import { AccountPanel } from "./AccountPanel";

const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
// What each source costs, shown next to its switch.
const SOURCE_COST: Record<string, string> = {
  bazaraki: "Free (server browser); ~$0.003 a search if blocked",
  fb_marketplace: "Free (server browser); ~$0.003 a search, ~$1–3 a full sweep if blocked",
  websites: "Free",
  telegram: "Free",
  fb_groups: "Free with the Facebook account; otherwise ~$10–25/month",
  instagram: "Free with the Instagram account; otherwise ~$2–5/month",
};

export function StatusPage() {
  const [s, setS] = useState<Status | null>(null);
  const [sched, setSched] = useState<Status["schedule"] | null>(null);
  const [newCh, setNewCh] = useState({ platform: "telegram", handle: "" });
  const [msg, setMsg] = useState("");
  const [limit, setLimit] = useState<string | null>(null);
  const [monidKey, setMonidKey] = useState("");
  const [monidMsg, setMonidMsg] = useState("");

  const load = () => api.status().then((x) => { setS(x); setSched((cur) => cur || x.schedule); });
  useEffect(() => {
    load();
    const t = setInterval(load, 8000);
    return () => clearInterval(t);
  }, []);

  if (!s || !sched) return <div className="page"><div className="skeleton" /></div>;

  const refresh = async () => {
    const r = await api.refresh();
    setMsg(r.started ? "Search started. New listings appear as each source finishes." : "A search is already running.");
    load();
  };
  const saveSchedule = async (next: Status["schedule"]) => {
    setSched(next);
    await api.setSchedule(next);
  };
  const saveSettings = async (next: Settings) => {
    setS({ ...s, settings: await api.setSettings(next) });
  };
  const limitValue = limit ?? (s.settings.monthly_budget == null ? "" : String(s.settings.monthly_budget));
  const saveLimit = () => {
    const v = limitValue.trim();
    saveSettings({ ...s.settings, monthly_budget: v === "" ? null : Math.max(0, Number(v) || 0) });
    setLimit(null);
  };
  const addChannel = async () => {
    if (!newCh.handle.trim()) return;
    await api.addChannel(newCh.platform, newCh.handle.trim());
    setNewCh({ ...newCh, handle: "" });
    load();
  };
  const last = s.runs[0];
  const grouped = Object.entries(PLATFORM_NAMES).map(([p, name]) => ({
    p, name, items: s.channels.filter((c) => c.platform === p),
  }));

  return (
    <div className="page">
      <h1 className="page-title">Sources & runs</h1>
      <p className="subtle" style={{ marginTop: 0 }}>
        {last ? `Last search ${ago(last.started_at)}` : "No searches yet"}
        {s.running && " · searching now…"}
      </p>

      <div className="panel">
        <div className="stats">
          <div className="stat"><b>{s.monid_balance != null ? `$${s.monid_balance.toFixed(2)}` : "—"}</b><span>Monid balance</span></div>
          <div className="stat"><b>${s.month_cost.toFixed(2)}</b><span>Spent this month</span></div>
          <div className="stat"><b>{last ? `$${last.cost_usd.toFixed(3)}` : "—"}</b><span>Last search</span></div>
        </div>
        <button className="btn primary block" style={{ marginTop: 12 }} onClick={refresh} disabled={s.running}>
          {s.running ? <span className="spinner" /> : <RefreshIcon size={18} />} {s.running ? "Searching…" : "Search all sources now"}
        </button>
        {msg && <p className="subtle" style={{ marginBottom: 0 }}>{msg}</p>}
      </div>

      <div className="panel">
        <h3>App</h3>
        <p className="subtle" style={{ marginTop: 0 }}>Version {s.version || "unknown"}</p>
        <button className="btn" onClick={async () => {
          await api.update();
          setMsg("Updating from GitHub; the app restarts in a few minutes. The repo must be public while it downloads.");
        }}>Update now</button>
        {s.update_log && <pre className="subtle account-msg">{s.update_log}</pre>}
      </div>

      <div className="panel">
        <h3>Accounts</h3>
        <AccountPanel platform="telegram" connected={s.telegram_account} onChange={load} />
        <AccountPanel platform="facebook" connected={s.facebook_account} onChange={load} />
        <AccountPanel platform="instagram" connected={s.instagram_account} onChange={load} />
      </div>

      <div className="panel">
        <h3>Costs</h3>
        <div className="login-form" style={{ marginTop: 0 }}>
          <span>
            Monid key {s.monid_key ? <span className="subtle">· saved</span> : <span className="subtle">· needed for Bazaraki</span>}
          </span>
          <div style={{ display: "flex", gap: 8 }}>
            <input className="field" type="password" autoComplete="off" placeholder={s.monid_key ? "Replace key" : "monid_live_…"}
                   value={monidKey} onChange={(e) => setMonidKey(e.target.value)} />
            <button className="btn" disabled={!monidKey.trim()} onClick={async () => {
              const r = await api.setMonidKey(monidKey.trim());
              setMonidMsg(r.ok ? `Saved. Balance $${(r.balance ?? 0).toFixed(2)}` : `Saved, but Monid said: ${r.error}`);
              setMonidKey("");
              load();
            }}>Save</button>
          </div>
          {monidMsg && <span className="subtle">{monidMsg}</span>}
          <span className="subtle">From app.monid.ai → API keys. Bazaraki blocks the server's own browser, so it is read through Monid (~$0.10/day).</span>
        </div>
        <label className="switch" style={{ marginBottom: 12 }}>
          <span>Monthly limit (USD) <div className="subtle">When reached, only free sources keep searching. Empty = no limit.</div></span>
          <input className="field" style={{ width: 90 }} type="number" inputMode="decimal" step="1" min="0"
                 value={limitValue} onChange={(e) => setLimit(e.target.value)} onBlur={saveLimit}
                 onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()} />
        </label>
        {s.sources.map((name) => {
          const on = !s.settings.sources_off.includes(name);
          return (
            <label className="switch" key={name} style={{ marginTop: 10 }}>
              <span>{sourceName(name)} <div className="subtle">{SOURCE_COST[name]}</div></span>
              <input type="checkbox" checked={on} onChange={() => saveSettings({
                ...s.settings,
                sources_off: on ? [...s.settings.sources_off, name] : s.settings.sources_off.filter((x) => x !== name),
              })} />
            </label>
          );
        })}
      </div>

      <div className="panel">
        <h3>Schedule</h3>
        <label className="switch" style={{ marginBottom: 12 }}>
          <span>Automatic searches <div className="subtle">Cyprus time, up to 5 a day</div></span>
          <input type="checkbox" checked={sched.enabled} onChange={(e) => saveSchedule({ ...sched, enabled: e.target.checked })} />
        </label>
        <div className="times" style={{ marginBottom: 12 }}>
          {sched.times.map((t, i) => (
            <input key={i} className="field" type="time" value={t}
                   onChange={(e) => saveSchedule({ ...sched, times: sched.times.map((x, j) => (j === i ? e.target.value : x)) })} />
          ))}
          {sched.times.length < 5 && (
            <button className="chip" onClick={() => saveSchedule({ ...sched, times: [...sched.times, "12:00"] })}>+ Add time</button>
          )}
          {sched.times.length > 0 && (
            <button className="chip" onClick={() => saveSchedule({ ...sched, times: sched.times.slice(0, -1) })}>− Remove</button>
          )}
        </div>
        <div className="chips">
          {DAYS.map((d, i) => {
            const on = sched.days.includes(i);
            return (
              <button key={d} className={`chip ${on ? "on" : ""}`}
                      onClick={() => saveSchedule({ ...sched, days: on ? sched.days.filter((x) => x !== i) : [...sched.days, i] })}>{d}</button>
            );
          })}
        </div>
      </div>

      <div className="panel">
        <h3>Recent searches</h3>
        {s.runs.length === 0 && <p className="subtle">Nothing yet.</p>}
        {s.runs.map((r) => (
          <div className="run" key={r.id}>
            <div className="run-head">
              <span>{dateTime(r.started_at)} <span className="subtle">· {r.trigger}</span></span>
              <span className="subtle">{r.finished_at ? `$${r.cost_usd.toFixed(3)}` : "running…"}</span>
            </div>
            <div className="run-sources">
              {Object.entries(r.summary.sources || {}).map(([name, x]) => (
                <span key={name} className={x.error ? "err" : ""} title={x.error}>
                  {sourceName(name)}: {x.error ? "error" : `${x.new} new${x.price ? `, ${x.price} price changes` : ""}`}
                </span>
              ))}
            </div>
          </div>
        ))}
      </div>

      <div className="panel">
        <h3>Groups, channels & accounts</h3>
        <p className="subtle" style={{ marginTop: -4 }}>
          Found automatically every week. Sources with no car ads after 3 checks switch off.
          {!s.telegram_account && " Telegram groups need the Telegram account to be connected on the server."}
        </p>
        <div style={{ display: "flex", gap: 8, margin: "10px 0 6px" }}>
          <select className="select" value={newCh.platform} onChange={(e) => setNewCh({ ...newCh, platform: e.target.value })}>
            <option value="telegram">Telegram</option>
            <option value="fb_group">FB group</option>
            <option value="instagram">Instagram</option>
            <option value="website">Car website</option>
          </select>
          <input className="field" placeholder="Link, @name or #hashtag" value={newCh.handle}
                 onChange={(e) => setNewCh({ ...newCh, handle: e.target.value })} onKeyDown={(e) => e.key === "Enter" && addChannel()} />
          <button className="btn" onClick={addChannel}>Add</button>
        </div>
        {grouped.map((g) => (
          <div key={g.p} style={{ marginTop: 14 }}>
            <div className="group-title"><span>{g.name}</span><span>{g.items.filter((c) => c.enabled).length} on</span></div>
            {g.items.map((c) => (
              <div className="channel" key={c.handle}>
                <div className="name">
                  <div>{c.title || c.handle}</div>
                  <div className="subtle">
                    {c.kind || "—"} · {c.hits} ads found · {c.last_checked ? `checked ${ago(c.last_checked)}` : "not checked yet"}
                  </div>
                </div>
                <label className="switch">
                  <input type="checkbox" checked={!!c.enabled}
                         onChange={async (e) => { await api.toggleChannel(c.platform, c.handle, e.target.checked); load(); }} />
                </label>
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}
