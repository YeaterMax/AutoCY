import { useState } from "react";
import { api, type LoginState } from "../api";

type Platform = "telegram" | "facebook" | "instagram";

const INTRO: Record<Platform, string> = {
  telegram: "Searches every Telegram channel and group, including groups, for free. Use a spare account.",
  facebook: "Reads Facebook groups for free. Use a spare account, never your main one: Facebook may lock it.",
  instagram: "Reads Instagram car hashtags and sellers for free. Use a spare account, never your main one.",
};

const NAMES: Record<Platform, string> = { telegram: "Telegram", facebook: "Facebook", instagram: "Instagram" };

export function AccountPanel({ platform, connected, onChange }: {
  platform: Platform; connected: boolean; onChange: () => void;
}) {
  const [form, setForm] = useState<Record<string, string>>({});
  const [st, setSt] = useState<LoginState | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });

  const step = async (body: Record<string, string>) => {
    setBusy(true);
    try {
      const r = await api.accountStep(platform, body);
      setSt(r);
      if (r.state === "ok") { setForm({}); onChange(); }
    } catch (e) {
      setSt({ state: "error", message: String(e) });
    } finally {
      setBusy(false);
    }
  };
  const name = NAMES[platform];
  const state = st?.state;

  if (connected && state !== "code" && state !== "password") {
    return (
      <div className="account">
        <div className="name"><b>{name}</b> <span className="subtle">· connected</span></div>
        {st?.message && <p className="subtle">{st.message}</p>}
        <button className="btn" onClick={async () => { await api.accountLogout(platform); setSt(null); onChange(); }}>
          Disconnect
        </button>
      </div>
    );
  }

  return (
    <div className="account">
      <div className="name"><b>{name}</b> <span className="subtle">· not connected</span></div>
      <p className="subtle">{INTRO[platform]}</p>
      {(!state || state === "error" || state === "keys" || state === "cancelled" || state === "puzzle") && (
        platform === "instagram" ? (
          <div className="login-form">
            <ol className="subtle">
              <li>On a computer, in Chrome, log in to instagram.com with the <b>spare</b> account.</li>
              <li>Press <b>F12</b> (Mac: <b>⌥⌘I</b>) → <b>Network</b> tab → reload the page.</li>
              <li>Click the top row (<b>www.instagram.com</b>) → <b>Headers</b> → under Request Headers, right-click <b>cookie</b> → <b>Copy value</b>.</li>
              <li>Paste it below and tap Connect. Close that tab afterwards, but don't log out there.</li>
            </ol>
            <textarea className="field" rows={3} placeholder="Paste the cookie value here" autoComplete="off" spellCheck={false}
                      value={form.cookies || ""} onChange={(e) => setForm({ ...form, cookies: e.target.value })} />
            <button className="btn primary" disabled={busy || !form.cookies}
                    onClick={() => step({ step: "cookies", cookies: form.cookies })}>
              {busy ? <span className="spinner" /> : "Connect"}
            </button>
          </div>
        ) : platform === "telegram" ? (
          <div className="login-form">
            <input className="field" placeholder="Phone number, e.g. +357 99 123456" inputMode="tel" value={form.phone || ""} onChange={set("phone")} />
            <p className="subtle">
              App keys, needed once: log in at <a href="https://my.telegram.org" target="_blank" rel="noreferrer">my.telegram.org</a> →
              API development tools → create any app.
            </p>
            <input className="field" placeholder="api_id (skip if entered before)" inputMode="numeric" value={form.api_id || ""} onChange={set("api_id")} />
            <input className="field" placeholder="api_hash (skip if entered before)" value={form.api_hash || ""} onChange={set("api_hash")} />
            <button className="btn primary" disabled={busy || !form.phone}
                    onClick={() => step({ step: "start", phone: form.phone, api_id: form.api_id || "", api_hash: form.api_hash || "" })}>
              {busy ? <span className="spinner" /> : "Send login code"}
            </button>
          </div>
        ) : (
          <div className="login-form">
            <input className="field" placeholder="Email or phone" autoComplete="off" value={form.email || ""} onChange={set("email")} />
            <input className="field" type="password" placeholder="Password" autoComplete="new-password" value={form.password || ""} onChange={set("password")} />
            <button className="btn primary" disabled={busy || !form.email || !form.password}
                    onClick={() => step({ step: "start", email: form.email, password: form.password })}>
              {busy ? <span className="spinner" /> : "Log in"}
            </button>
            <p className="subtle">The server's browser logs in once and keeps the session. The password isn't stored.</p>
            <details className="cookie-login" open={state === "puzzle"}>
              <summary>Facebook shows a puzzle or sends no code? Use your browser's login instead</summary>
              <ol className="subtle">
                <li>On a computer, in Chrome, log in to facebook.com with the <b>spare</b> account (log in again if it was logged out).</li>
                <li>Press <b>F12</b> (Mac: <b>⌥⌘I</b>) → <b>Network</b> tab → reload the page.</li>
                <li>Click the top row (<b>www.facebook.com</b>) → <b>Headers</b> → under Request Headers, right-click <b>cookie</b> → <b>Copy value</b>.</li>
                <li>Paste it below and tap Connect. Close that tab afterwards, but don't log out there.</li>
              </ol>
              <textarea className="field" rows={3} placeholder="Paste the cookie value here" autoComplete="off" spellCheck={false}
                        value={form.cookies || ""} onChange={(e) => setForm({ ...form, cookies: e.target.value })} />
              <details className="subtle">
                <summary>Or just c_user and xs (less reliable)</summary>
                <input className="field" placeholder="c_user (a number)" autoComplete="off" spellCheck={false}
                       value={form.c_user || ""} onChange={set("c_user")} />
                <input className="field" placeholder="xs" autoComplete="off" spellCheck={false}
                       value={form.xs || ""} onChange={set("xs")} />
              </details>
              <button className="btn primary" disabled={busy || !((form.c_user && form.xs) || form.cookies)}
                      onClick={() => step({ step: "cookies", cookies: form.cookies
                        ? form.cookies : `c_user=${(form.c_user || "").trim()}; xs=${(form.xs || "").trim()}` })}>
                {busy ? <span className="spinner" /> : "Connect"}
              </button>
            </details>
          </div>
        )
      )}
      {(state === "code" || state === "password") && (
        <div className="login-form">
          <input className="field" type={state === "password" ? "password" : "text"} inputMode={state === "code" ? "numeric" : undefined}
                 placeholder={state === "code" ? "Code" : "Two-step verification password"} autoComplete="one-time-code"
                 value={form[state] || ""} onChange={set(state)} />
          <button className="btn primary" disabled={busy || !form[state]}
                  onClick={() => step(state === "code" ? { step: "code", code: form.code } : { step: "password", password: form.password })}>
            {busy ? <span className="spinner" /> : "Continue"}
          </button>
        </div>
      )}
      {(state === "approve" || state === "unknown") && (
        <div className="login-form">
          <button className="btn primary" disabled={busy} onClick={() => step({ step: "check" })}>
            {busy ? <span className="spinner" /> : state === "approve" ? "I approved it, continue" : "Check again"}
          </button>
          <button className="btn" disabled={busy} onClick={() => step({ step: "code", code: form.code || "" })} hidden={!form.code}>Send code</button>
          <input className="field" placeholder="Or enter a code here" value={form.code || ""} onChange={set("code")} />
        </div>
      )}
      {st?.message && state !== "ok" && <p className="subtle account-msg">{st.message}</p>}
      {state && !["error", "keys", "cancelled", "ok", "puzzle"].includes(state) && (
        <button className="btn" onClick={() => { step({ step: "cancel" }); setForm({}); }}>Cancel</button>
      )}
    </div>
  );
}
