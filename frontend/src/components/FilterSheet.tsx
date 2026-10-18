import { useMemo, useState } from "react";
import { emptyFilters, type Facets, type Filters } from "../api";
import { sourceName } from "../format";
import { CloseIcon } from "../icons";

const FUELS = ["Petrol", "Diesel", "Hybrid", "Electric", "LPG"];
const GEARBOXES = ["Automatic", "Manual"];
const BODIES = ["Hatchback", "Sedan", "SUV", "Estate", "Coupe", "Convertible", "Minivan", "Pickup", "Van"];
const COLORS = ["Black", "White", "Silver", "Grey", "Blue", "Red", "Green", "Brown", "Beige", "Yellow", "Orange", "Gold"];
const DRIVES = ["4WD/AWD", "FWD", "RWD"];
const DISTRICTS = ["Nicosia", "Limassol", "Larnaca", "Paphos", "Famagusta"];
const SOURCES = ["bazaraki", "fb_marketplace", "websites", "fb_groups", "telegram", "instagram"];

type Multi = "make" | "model" | "fuel" | "gearbox" | "body" | "color" | "drivetrain" | "district" | "source";

export function activeFilterCount(f: Filters) {
  let n = 0;
  for (const k of ["make", "model", "fuel", "gearbox", "body", "color", "drivetrain", "district", "source"] as Multi[]) {
    if (f[k].length) n++;
  }
  for (const [a, b] of [["year_min", "year_max"], ["price_min", "price_max"], ["engine_min", "engine_max"]] as const) {
    if (f[a] || f[b]) n++;
  }
  if (f.km_max) n++;
  return n;
}

function Chips({ options, value, onChange, label = (s: string) => s }: {
  options: { name: string; count?: number }[]; value: string[]; onChange: (v: string[]) => void;
  label?: (s: string) => string;
}) {
  return (
    <div className="chips">
      {options.map((o) => {
        const on = value.includes(o.name);
        return (
          <button key={o.name} type="button" className={`chip ${on ? "on" : ""}`}
                  onClick={() => onChange(on ? value.filter((v) => v !== o.name) : [...value, o.name])}>
            {label(o.name)}{o.count != null && <small>{o.count}</small>}
          </button>
        );
      })}
    </div>
  );
}

function Range({ min, max, onMin, onMax, placeholder, step }: {
  min: string; max: string; onMin: (v: string) => void; onMax: (v: string) => void;
  placeholder: [string, string]; step?: string;
}) {
  return (
    <div className="range">
      <input className="field" inputMode="decimal" type="number" step={step} placeholder={placeholder[0]}
             value={min} onChange={(e) => onMin(e.target.value)} />
      <span>–</span>
      <input className="field" inputMode="decimal" type="number" step={step} placeholder={placeholder[1]}
             value={max} onChange={(e) => onMax(e.target.value)} />
    </div>
  );
}

export function FilterSheet({ value, facets, onApply, onClose }: {
  value: Filters; facets: Facets | null; onApply: (f: Filters) => void; onClose: () => void;
}) {
  const [f, setF] = useState<Filters>(value);
  const [makeQuery, setMakeQuery] = useState("");
  const set = <K extends keyof Filters>(k: K, v: Filters[K]) => setF((s) => ({ ...s, [k]: v }));

  const makes = useMemo(() => {
    const all = facets?.makes || [];
    const q = makeQuery.trim().toLowerCase();
    const shown = q ? all.filter((m) => m.name.toLowerCase().includes(q)) : all;
    // Keep selected makes visible even when filtered out by the search box.
    return [...all.filter((m) => f.make.includes(m.name) && !shown.includes(m)), ...shown];
  }, [facets, makeQuery, f.make]);

  const models = useMemo(() => {
    if (!facets || !f.make.length) return [];
    return f.make.flatMap((m) => (facets.models[m] || []).map((x) => ({ ...x, label: f.make.length > 1 ? `${m} ${x.name}` : x.name })));
  }, [facets, f.make]);

  const opts = (names: string[]) => names.map((name) => ({ name }));

  return (
    <div className="overlay" onClick={onClose}>
      <div className="sheet" onClick={(e) => e.stopPropagation()} role="dialog" aria-label="Filters">
        <div className="sheet-head">
          <h2>Filters</h2>
          <button className="icon-btn" onClick={onClose} aria-label="Close"><CloseIcon /></button>
        </div>
        <div className="sheet-body">
          <div className="group">
            <div className="group-title">Brand</div>
            <input className="field" placeholder="Search brands" value={makeQuery}
                   onChange={(e) => setMakeQuery(e.target.value)} style={{ marginBottom: 10 }} />
            <Chips options={makes.slice(0, makeQuery ? 60 : 24)} value={f.make}
                   onChange={(v) => setF((s) => ({
                     ...s, make: v,
                     model: s.model.filter((m) => v.some((mk) => (facets?.models[mk] || []).some((x) => x.name === m))),
                   }))} />
          </div>
          {models.length > 0 && (
            <div className="group">
              <div className="group-title">Model</div>
              <Chips options={models} value={f.model} onChange={(v) => set("model", v)} />
            </div>
          )}
          <div className="group">
            <div className="group-title">Price (€)</div>
            <Range min={f.price_min} max={f.price_max} onMin={(v) => set("price_min", v)} onMax={(v) => set("price_max", v)}
                   placeholder={["Min", "Max"]} step="500" />
          </div>
          <div className="group">
            <div className="group-title">Year</div>
            <Range min={f.year_min} max={f.year_max} onMin={(v) => set("year_min", v)} onMax={(v) => set("year_max", v)}
                   placeholder={["From", "To"]} />
          </div>
          <div className="group">
            <div className="group-title">Max mileage (km)</div>
            <input className="field" type="number" inputMode="numeric" step="5000" placeholder="e.g. 100000"
                   value={f.km_max} onChange={(e) => set("km_max", e.target.value)} />
          </div>
          <div className="group">
            <div className="group-title">Engine (litres)</div>
            <Range min={f.engine_min} max={f.engine_max} onMin={(v) => set("engine_min", v)} onMax={(v) => set("engine_max", v)}
                   placeholder={["Min", "Max"]} step="0.1" />
          </div>
          <div className="group"><div className="group-title">Fuel</div>
            <Chips options={opts(FUELS)} value={f.fuel} onChange={(v) => set("fuel", v)} /></div>
          <div className="group"><div className="group-title">Gearbox</div>
            <Chips options={opts(GEARBOXES)} value={f.gearbox} onChange={(v) => set("gearbox", v)} /></div>
          <div className="group"><div className="group-title">Body type</div>
            <Chips options={opts(BODIES)} value={f.body} onChange={(v) => set("body", v)} /></div>
          <div className="group"><div className="group-title">Location</div>
            <Chips options={opts(DISTRICTS)} value={f.district} onChange={(v) => set("district", v)} /></div>
          <div className="group"><div className="group-title">Colour</div>
            <Chips options={opts(COLORS)} value={f.color} onChange={(v) => set("color", v)} /></div>
          <div className="group"><div className="group-title">Drivetrain</div>
            <Chips options={opts(DRIVES)} value={f.drivetrain} onChange={(v) => set("drivetrain", v)} /></div>
          <div className="group"><div className="group-title">Source</div>
            <Chips options={opts(SOURCES)} value={f.source} onChange={(v) => set("source", v)} label={sourceName} /></div>
          <div className="group">
            <label className="switch">
              <span>
                Include listings missing info
                <div className="subtle">Social posts often don't state gearbox, colour etc. Keep them unless they clearly don't match.</div>
              </span>
              <input type="checkbox" checked={f.include_unknown} onChange={(e) => set("include_unknown", e.target.checked)} />
            </label>
          </div>
        </div>
        <div className="sheet-foot">
          <button className="btn" onClick={() => setF({ ...emptyFilters, q: f.q, sort: f.sort })}>Reset</button>
          <button className="btn primary" onClick={() => onApply(f)}>Show results</button>
        </div>
      </div>
    </div>
  );
}
