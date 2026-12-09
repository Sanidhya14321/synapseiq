const paths = {
  overview: '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M3 10h18M10 10v11"/>',
  ask: '<path d="M21 11.5a7.5 7.5 0 0 1-7.5 7.5H7l-4 2 1.6-4.4A7.5 7.5 0 0 1 10.5 4h3a7.5 7.5 0 0 1 7.5 7.5Z"/><path d="M8 11h8m-8 4h5"/>',
  catalog: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v7c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12v7c0 1.7 3.6 3 8 3s8-1.3 8-3v-7"/>',
  models: '<path d="m12 3 9 5v8l-9 5-9-5V8zM3 8l9 5 9-5m-9 5v8m-4.5-15.5 9 5"/>',
  jobs: '<rect x="3" y="3" width="6" height="6" rx="1"/><rect x="15" y="15" width="6" height="6" rx="1"/><path d="M6 9v9h9M9 6h9v5m-2-2 2 2 2-2"/>',
  approvals: '<path d="M12 22s7-3.3 7-10V5l-7-3-7 3v7c0 6.7 7 10 7 10Z"/><path d="m9 12 2 2 4-4"/>',
  curator: '<path d="M7 3v3m10-3v3M5 6h14a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2Zm-2 5h18m-12 5 2 2 4-4"/>',
  activity: '<path d="M2 12h4l3-8 5 15 3-7h5"/>',
  integrations: '<path d="M8 3v4m8-4v4m3 0H5v4a7 7 0 0 0 14 0V7Zm-7 11v4"/>',
  chevrons: '<path d="m8 9 4-4 4 4m-8 6 4 4 4-4"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  right: '<path d="m9 6 6 6-6 6"/>',
  arrow: '<path d="M4 12h16m-6-6 6 6-6 6"/>',
  diagonal: '<path d="M7 17 17 7M7 7h10v10"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  search: '<circle cx="10" cy="10" r="6"/><path d="m15 15 5 5"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  refresh: '<path d="M20 8a8 8 0 0 0-13-3L4 8m0-5v5h5m-5 8a8 8 0 0 0 13 3l3-3m0 5v-5h-5"/>',
  send: '<path d="M12 19V5m-6 6 6-6 6 6"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  x: '<path d="m6 6 12 12M18 6 6 18"/>',
  chart: '<path d="M3 3v18h18M8 16v-4m5 4V7m5 9v-6"/>',
  table: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18m-18 5h18M10 4v16"/>',
  code: '<path d="m8 6-6 6 6 6m8-12 6 6-6 6m-3-16-2 20"/>',
  links: '<path d="m10 13 4-4m-6 7-2 2a3.5 3.5 0 0 1-5-5l5-5a3.5 3.5 0 0 1 5 0m2 8a3.5 3.5 0 0 0 5 0l5-5a3.5 3.5 0 0 0-5-5l-2 2" transform="translate(1 0) scale(.92)"/>',
  download: '<path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"/>',
  check: '<path d="m4 12 5 5L20 6"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="m10.8 12.2 9.2-9.2M17 6l3 3M14 9l2 2"/>',
  mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 11v5m0-8h.01"/>',
  filter: '<path d="M4 7h16M7 12h10m-7 5h4"/><circle cx="8" cy="7" r="1.5" fill="currentColor"/><circle cx="15" cy="12" r="1.5" fill="currentColor"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3"/>',
  signout: '<path d="M10 4H4v16h6m1-8h10m-4-4 4 4-4 4"/>',
  inbox: '<path d="m5 4-3 10v5a1 1 0 0 0 1 1h18a1 1 0 0 0 1-1v-5L19 4Zm-3 10h6l2 3h4l2-3h6"/>',
  compare: '<path d="M5 5h14m-14 7h10M5 19h14M17 9l3 3-3 3"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 21v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2"/>',
  bolt: '<path d="m13 2-9 12h7l-1 8 10-12h-7z"/>',
  circle: '<circle cx="12" cy="12" r="6"/>',
  help: '<circle cx="12" cy="12" r="9"/><path d="M9 9a3 3 0 0 1 6 0c0 2-3 2-3 4m0 3h.01"/>',
};

export function icon(name, size=18) {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${paths[name] || paths.circle}</svg>`;
}
export const esc = value => String(value ?? "").replace(/[&<>"']/g, char => ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"})[char]);
export const word = value => String(value || "").replaceAll("_", " ").replaceAll(".", " ").replace(/\b(id|sql|ml|mcp|api|utc)\b/g, c => c.toUpperCase()).replace(/^./, c => c.toUpperCase());
export const fmt = value => typeof value === "number" ? new Intl.NumberFormat(undefined, {maximumFractionDigits: 4}).format(value) : value == null ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value);
export const formatCell = (key,value) => typeof value==="number" && Number.isInteger(value) && /(?:^|_)(?:year|yr|id)$/i.test(key) ? String(value)
  : typeof value==="number" && value>=0 && value<=1 && /(?:^|_)(?:rate|probability)$/.test(key)
  ? new Intl.NumberFormat(undefined,{style:"percent",maximumFractionDigits:2}).format(value) : fmt(value);
export const num = value => new Intl.NumberFormat().format(value);
export const pct = value => value == null ? "—" : `${Math.round(value * 100)}%`;
export const short = value => { const text=String(value || ""); return text.length > 18 ? `${text.slice(0,8)}…${text.slice(-5)}` : text; };
export const prettyDate = value => {
  if (!value) return "—";
  const d = new Date(typeof value === "number" && value < 1e12 ? value*1000 : value);
  return Number.isNaN(+d) ? String(value) : new Intl.DateTimeFormat(undefined,{month:"short",day:"numeric",hour:"numeric",minute:"2-digit"}).format(d);
};
const workspaceLabels={};
export const setWorkspaceLabels = list => { for (const w of list||[]) if (w.label) workspaceLabels[w.id]=workspaceLabels[w.route_id]=w.label; };
export const labelWorkspace = value => {
  if (workspaceLabels[value]) return workspaceLabels[value];
  const text=String(value || "");
  const name=text.includes("/") ? text.split("/").filter(Boolean).at(-1) : text;
  return word(name).replaceAll("-", " ");
};
export function badge(value) {
  const text=String(value || "unknown").toLowerCase();
  const type = ["ok","success","active","available","approved","executed","published","completed","succeeded","ready","connected","ready_for_review"].includes(text) ? "green" :
    ["pending","queued","approval_required","confirm","submitting","running","evaluating","rehearsing","stale"].includes(text) ? "amber" :
    ["alert","suspended","failed","error","declined","denied","expired","rejected","rolled_back","rehearsal_failed"].includes(text) ? "red" : "neutral";
  return `<span class="badge ${type}"><i></i>${esc(word(text))}</span>`;
}
export function empty(title, detail, glyph="inbox") {
  return `<div class="empty">${icon(glyph,22)}<strong>${esc(title)}</strong><p>${esc(detail)}</p></div>`;
}
export function button(label, action, glyph, style="secondary", attr="") {
  return `<button type="button" class="btn ${style}" data-action="${action}" ${attr}>${glyph ? icon(glyph,16) : ""}<span>${esc(label)}</span></button>`;
}
export function dataTable(rows, caption="Query results", origin=null, hint="") {
  if (!rows.length) return empty("No matching rows", "Try a wider filter or a different measure.", "table");
  const columns = [...new Set(rows.slice(0,100).flatMap(Object.keys))];
  return `<div class="table-wrap"><table aria-label="${esc(caption)}"><thead><tr>${columns.map(c=>`<th scope="col"${rows.slice(0,100).every(r=>r[c]==null||typeof r[c]==="number")&&rows.some(r=>typeof r[c]==="number")?' class="numeric"':""}>${esc(word(c))}</th>`).join("")}</tr></thead><tbody>${rows.slice(0,100).map((row,i)=>`<tr>${columns.map(c=>`<td class="${typeof row[c]==="number"?"numeric":""}"${origin&&typeof row[c]==="number"?` tabindex="0" data-origin="${esc(origin(c,row,i))}" ${hint?` aria-describedby="${hint}"`:""}`:""}>${esc(formatCell(c,row[c]))}</td>`).join("")}</tr>`).join("")}</tbody></table></div>${rows.length>100?`<p class="muted inset">Showing 100 of ${num(rows.length)} rows. Export for the complete result.</p>`:""}`;
}
export function chartFor(rows) {
  if (rows.length<2 || rows.length>30) return "";
  const columns=Object.keys(rows[0]);
  const measure=columns.find(c=>rows.every(r=>typeof r[c]==="number" && Number.isFinite(r[c])));
  const dimension=columns.find(c=>rows.every(r=>typeof r[c]==="string") && new Set(rows.map(r=>r[c])).size===rows.length);
  if (!measure || !dimension) return "";
  const max=Math.max(1,...rows.map(r=>Math.abs(r[measure])));
  return `<div class="bars" aria-label="${esc(word(measure))} by ${esc(word(dimension))}">${rows.map(r=>`<div class="bar-row${Math.abs(r[measure])===max?" top":""}"><span>${esc(r[dimension])}</span><div class="bar-track"><i style="--fill:${Math.abs(r[measure])/max*100}%"></i></div><strong>${esc(formatCell(measure,r[measure]))}</strong></div>`).join("")}</div>`;
}
export const toolMeta = tool => tool?._meta || tool?.meta || {};
export const recordData = record => record?.data || record || {};

// RFC 4180 quoting; text cells a spreadsheet would treat as formulas get a leading ' (CSV injection guard).
export function toCsv(rows){
  const keys=Array.isArray(rows[0])?rows[0].map((_,i)=>`column_${i+1}`):[...new Set(rows.flatMap(r=>Object.keys(r)))];
  const cell=v=>{let t=v===null||v===undefined?"":typeof v==="object"?JSON.stringify(v):String(v);
    if(/^[=+\-@\t\r]/.test(t)&&!/^-?\d+(\.\d+)?(e[+-]?\d+)?$/i.test(t))t="'"+t;
    return /[",\r\n]/.test(t)?`"${t.replace(/"/g,'""')}"`:t;};
  const line=r=>(Array.isArray(r)?r:keys.map(k=>r[k])).map(cell).join(",");
  return [keys.map(cell).join(","),...rows.map(line)].join("\r\n")+"\r\n";
}

// Answer change attribution: a pinned answer keeps a small snapshot of what produced it, so a re-run can say
// what moved (per-row deltas) and why (definition, query, data or access), from provenance the backend already returns.
const sqlOf = result => (result?.sql_statements?.length ? result.sql_statements : result?.sql ? [result.sql] : []).join(";\n");
export function answerSnapshot(turn) {
  const result = turn?.result || {};
  const rows = Array.isArray(result.rows) ? result.rows.filter(r => r && typeof r === "object" && !Array.isArray(r)).slice(0, 50) : [];
  return {
    at: new Date().toISOString(),
    rows,
    row_count: Array.isArray(result.rows) ? result.rows.length : 0,
    sql: sqlOf(result),
    release: turn?.release?.revision || null,
    definitions: Object.fromEntries((turn?.definitions_used || []).map(d => [d.term, d.version ?? null])),
    source_run: result.source_run_id || null,
    freshness: result.freshness || null,
    sources: (result.sources || []).map(s => typeof s === "string" ? s : s.object_name || s.dataset_id).filter(Boolean).sort(),
  };
}
export function answerChange(before, turn) {
  if (!before || !turn?.result) return null;
  const after = answerSnapshot(turn);
  const sample = before.rows[0] || after.rows[0] || {};
  const keys = Object.keys(sample).filter(c => typeof sample[c] !== "number");
  const measures = Object.keys(sample).filter(c => typeof sample[c] === "number");
  const keyOf = row => keys.map(c => String(row[c])).join(" · ") || "(total)";
  const old = new Map(before.rows.map(r => [keyOf(r), r])), now = new Map(after.rows.map(r => [keyOf(r), r]));
  const deltas = [];
  for (const [key, row] of now) for (const m of measures) {
    const was = old.get(key)?.[m];
    if (typeof was === "number" && typeof row[m] === "number" && Math.abs(row[m] - was) > 1e-9) deltas.push({key, measure: m, before: was, after: row[m], change: row[m] - was});
  }
  const added = [...now.keys()].filter(k => !old.has(k)), removed = [...old.keys()].filter(k => !now.has(k));
  const reasons = [];
  if (before.release !== after.release) reasons.push({kind: "definition", text: before.release && after.release ? `Metric definition changed: reviewed release ${before.release} → ${after.release}.` : after.release ? `Now served by reviewed release ${after.release}.` : `No longer served by reviewed release ${before.release}.`});
  const terms = [...new Set([...Object.keys(before.definitions), ...Object.keys(after.definitions)])].filter(t => before.definitions[t] !== after.definitions[t]);
  if (terms.length) reasons.push({kind: "definition", text: `Glossary definition changed: ${terms.map(t => `${t} ${before.definitions[t] != null ? "v" + before.definitions[t] : "—"} → ${after.definitions[t] != null ? "v" + after.definitions[t] : "—"}`).join(", ")}.`});
  if (before.sql !== after.sql) reasons.push({kind: "query", text: "The question was answered with different SQL."});
  if (before.sources.join() !== after.sources.join()) reasons.push({kind: "access", text: "Different sources answered it: your access or the catalog changed."});
  if (before.source_run !== after.source_run || before.freshness !== after.freshness) reasons.push({kind: "data", text: "New data was loaded since you pinned it."});
  const moved = deltas.length || added.length || removed.length;
  if (moved && !reasons.length) reasons.push({kind: "data", text: "Same definition and query, so the underlying data changed."});
  if (!moved && !reasons.length) return {changed: false, since: before.at, deltas, added, removed, reasons};
  return {changed: true, since: before.at, deltas, added, removed, reasons};
}
