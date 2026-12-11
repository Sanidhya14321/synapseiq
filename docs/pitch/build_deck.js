// Judge pitch deck for SynapseIQ. Run: node docs/pitch/build_deck.js
const path = require("path");
const pptxgen = require("pptxgenjs");
const JSZip = require("jszip");
const fs = require("fs");
const { applyTheme } = require(process.env.PPTX_SKILL + "/scripts/apply_theme.js");

const OUT = path.join(__dirname, "SynapseIQ-Judges.pptx");
const PHI = 1.618;
// Golden-ratio type scale
const T = { cap: 11, body: 14, sub: 23, title: 37, hero: 60 };
const W = 13.333, H = 7.5, M = 0.6;               // canvas + margin
const CW = W - 2 * M;                              // content width
const BIG = CW / PHI, SMALL = CW - BIG - 0.4;      // 61.8 / 38.2 split with 0.4 gutter
const K = { bg: "0E1320", panel: "182036", line: "2C3654", text: "F4F1EA", mute: "A3ABC2",
            gold: "E8B04B", teal: "4FD1C5", coral: "F2766B", ink: "0E1320" };
const THEME = { name: "SynapseIQ Gold", headFontFace: "Cambria", bodyFontFace: "Calibri",
  colors: { dk1: K.bg, lt1: "FFFFFF", dk2: K.panel, lt2: K.text, accent1: K.gold, accent2: K.teal,
    accent3: K.coral, accent4: "8A93B0", accent5: "6C7BD9", accent6: "C9A24A", hlink: K.teal, folHlink: K.mute } };

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";
pres.title = "SynapseIQ — Vibe-a-thon pitch";
pres.theme = { headFontFace: "Cambria", bodyFontFace: "Calibri" };
pres.defineSlideMaster({ title: "DARK", background: { color: K.bg },
  objects: [{ text: { text: "SynapseIQ · 2nd Brain Labs × Geek Room Vibe-a-thon",
    options: { x: M, y: H - 0.5, w: 7, h: 0.3, fontSize: T.cap, color: K.mute, margin: 0 } } }],
  slideNumber: { x: W - M - 0.6, y: H - 0.5, w: 0.6, h: 0.3, fontSize: T.cap, color: K.mute, align: "right" } });

// Morph motif: same-named shapes drift between slides
function motif(s, i) {
  const pos = [[8.6, -2.2, 6.5], [10.9, 4.6, 4.2], [-1.6, 5.2, 3.6], [11.2, -1.4, 3.4], [-1.2, -1.6, 3.0],
               [11.6, 5.6, 3.0], [10.4, -1.8, 3.6], [-1.4, 5.4, 3.4], [9.8, 4.4, 4.4], [7.8, -2.0, 7.0]][i];
  s.addShape(pres.shapes.OVAL, { objectName: "orb", x: pos[0], y: pos[1], w: pos[2], h: pos[2],
    fill: { color: K.gold, transparency: 86 }, line: { type: "none" } });
  s.addShape(pres.shapes.OVAL, { objectName: "ring", x: pos[0] + pos[2] / PHI / 2, y: pos[1] + pos[2] / PHI / 2,
    w: pos[2] / PHI, h: pos[2] / PHI, fill: { type: "none" }, line: { color: K.teal, width: 1.25, transparency: 40 } });
}
function title(s, kicker, t) {
  s.addText(kicker.toUpperCase(), { objectName: "kicker", x: M, y: M, w: CW, h: 0.35, fontSize: T.cap + 1,
    bold: true, color: K.gold, charSpacing: 3, margin: 0, isTextBox: true });
  s.addText(t, { objectName: "title", x: M, y: M + 0.4, w: CW, h: 0.8, fontFace: "Cambria", fontSize: T.title,
    bold: true, color: K.text, margin: 0, valign: "top", isTextBox: true });
}
function box(s, x, y, w, h, head, body, color = K.gold, name) {
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { objectName: name, x, y, w, h, rectRadius: 0.08,
    fill: { color: K.panel }, line: { color, width: 1.25 } });
  const runs = [{ text: head, options: { bold: true, color, fontSize: T.body + 1, breakLine: !!body } }];
  if (body) runs.push({ text: body, options: { color: K.text, fontSize: T.body - 2 } });
  s.addText(runs, { x: x + 0.15, y: y + 0.08, w: w - 0.3, h: h - 0.16, valign: "middle", margin: 0,
    paraSpaceAfter: 2, isTextBox: true });
}
function arrow(s, x1, y1, x2, y2, color = K.mute, dash) {
  s.addShape(pres.shapes.LINE, { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1) || 0.001,
    h: Math.abs(y2 - y1) || 0.001, flipH: x2 < x1, flipV: y2 < y1,
    line: { color, width: 1.75, endArrowType: "triangle", dashType: dash || "solid" } });
}
const add = (sec) => pres.addSlide({ masterName: "DARK", sectionTitle: sec });

// 1 — Title
pres.addSection({ title: "Opening" });
let s = add("Opening"); motif(s, 0);
s.addText("TRACK 4 · OPEN INNOVATION  —  SYNAPSE AT THE CORE", { objectName: "kicker", x: M, y: 1.6, w: BIG, h: 0.35,
  fontSize: T.cap + 1, bold: true, color: K.gold, charSpacing: 3, margin: 0, isTextBox: true });
s.addText("SynapseIQ", { objectName: "title", x: M, y: 2.05, w: BIG, h: 1.1, fontFace: "Cambria", fontSize: T.hero,
  bold: true, color: K.text, margin: 0, isTextBox: true });
s.addText("Ask your database in plain English — and trust the answer. From the browser, or from Claude and Cursor.",
  { x: M, y: 3.25, w: BIG, h: 0.95, fontSize: T.sub, color: K.text, margin: 0, isTextBox: true });
s.addText("Every connected PostgreSQL database gets its own MCP server, built by the 2nd Brain Labs Synapse CLI.",
  { x: M, y: 4.4, w: BIG, h: 0.6, fontSize: T.body, color: K.mute, italic: true, margin: 0, isTextBox: true });
s.addNotes("Open: one sentence pitch. SynapseIQ turns a company's existing Postgres into governed, agent-ready MCP tools via Synapse.");

// 2 — Problem
pres.addSection({ title: "Problem" });
s = add("Problem"); motif(s, 1); title(s, "The problem", "Data lives in databases. Agents can’t use it safely");
const probs = [["Hours, not seconds", "Business users wait on an analyst for every “revenue by month”."],
  ["Unsafe by default", "Raw SQL access to an LLM leaks personal columns and other regions’ rows."],
  ["No receipts", "A number without its SQL, source and access rules can’t be trusted or audited."]];
const pw = (CW - 2 * 0.4) / 3;
probs.forEach(([h, b], i) => {
  const x = M + i * (pw + 0.4), y = 2.3;
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { objectName: "card" + i, x, y, w: pw, h: 2.8, rectRadius: 0.1,
    fill: { color: K.panel }, line: { color: K.line, width: 1 } });
  s.addText(String(i + 1).padStart(2, "0"), { x: x + 0.35, y: y + 0.3, w: 1.2, h: 0.75, fontFace: "Cambria",
    fontSize: T.title, bold: true, color: K.coral, margin: 0, isTextBox: true });
  s.addText(h, { x: x + 0.35, y: y + 1.1, w: pw - 0.7, h: 0.45, fontSize: T.sub - 3, bold: true, color: K.text, margin: 0, isTextBox: true });
  s.addText(b, { x: x + 0.35, y: y + 1.6, w: pw - 0.7, h: 1.0, fontSize: T.body, color: K.mute, margin: 0, valign: "top", isTextBox: true });
});
s.addText("Hackathon thesis: take a system that already exists, make it agent-ready in minutes instead of months.",
  { x: M, y: 5.6, w: CW, h: 0.5, fontSize: T.body + 2, italic: true, color: K.gold, margin: 0, isTextBox: true });

// 3 — Solution
pres.addSection({ title: "Solution" });
s = add("Solution"); motif(s, 2); title(s, "The solution", "Connect, ask, trust — in four moves");
const steps = [["Connect", "Paste a read-only Postgres URL. Tables found, PII withheld, URL encrypted."],
  ["Synapse builds", "synapse build --auto creates one MCP tool per table for that database."],
  ["Ask", "Plain-English questions; LangGraph agent plans, calls governed tools, verifies."],
  ["Trust", "Answer + chart + SQL + sources + access rules. Hover any number for its lineage."]];
const sw = (CW - 3 * 0.5) / 4;
steps.forEach(([h, b], i) => {
  const x = M + i * (sw + 0.5), y = 2.4;
  s.addShape(pres.shapes.OVAL, { objectName: "card" + i, x: x + sw / 2 - 0.5, y, w: 1, h: 1,
    fill: { color: i === 1 ? K.gold : K.panel }, line: { color: K.gold, width: 1.5 } });
  s.addText(String(i + 1), { x: x + sw / 2 - 0.5, y, w: 1, h: 1, align: "center", valign: "middle", fontFace: "Cambria",
    fontSize: T.sub, bold: true, color: i === 1 ? K.ink : K.gold, margin: 0, isTextBox: true });
  if (i < 3) arrow(s, x + sw / 2 + 0.6, y + 0.5, x + sw + 0.5 + sw / 2 - 0.6, y + 0.5, K.gold);
  s.addText(h, { x, y: y + 1.25, w: sw, h: 0.45, align: "center", fontSize: T.sub - 3, bold: true, color: K.text, margin: 0, isTextBox: true });
  s.addText(b, { x, y: y + 1.75, w: sw, h: 1.3, align: "center", fontSize: T.body, color: K.mute, margin: 0, valign: "top", isTextBox: true });
});
s.addText("Same governed data in the web app, in Chainlit, and in any MCP client via a read-only personal token.",
  { x: M, y: 5.8, w: CW, h: 0.4, fontSize: T.body, italic: true, color: K.teal, margin: 0, isTextBox: true });

// 4 — Architecture
pres.addSection({ title: "How it works" });
s = add("How it works"); motif(s, 3); title(s, "Architecture", "One governed path from question to row");
const cY = 2.2, rowH = 0.85;
// columns
const c1 = M, c2 = M + 3.35, c3 = M + 6.9, c4 = M + 9.9, bw = 2.9, bw4 = 2.23;
box(s, c1, cY, bw, rowH, "Web app · Chainlit", "Ask, pin, schedule, export", K.teal);
box(s, c1, cY + 1.2, bw, rowH, "Claude · Cursor", "MCP stdio, siq_pat_ token", K.teal);
box(s, c1, cY + 2.4, bw, rowH, "Teams · Power BI", "Integrations", K.teal);
box(s, c2, cY + 0.6, bw, 1.45, "LangGraph agent", "Planner (rules → LLM chain), SQL guard + replan, answer verifier, human approval", K.gold);
box(s, c2, cY + 2.4, bw, rowH, "Curator", "Propose → review → eval → rollback", K.coral);
box(s, c3, cY, bw - 0.4, 1.45, "Synapse MCP server", "synapse_auto_server.py · one per DB · rebuilt with --discover", K.gold, "!!synapse");
box(s, c3, cY + 1.75, bw - 0.4, 1.5, "Backend policy", "Identity, row scope, PII withheld, rate limits, audit", K.gold);
box(s, c4, cY, bw4, 1.45, "PostgreSQL", "Warehouse tables, reviewed views", K.mute);
box(s, c4, cY + 1.75, bw4, 1.5, "Datasets", "ds_<slug> combined / ML-ready", K.mute);
[cY + 0.42, cY + 1.62, cY + 2.82].forEach((y) => arrow(s, c1 + bw + 0.05, y, c2 - 0.05, Math.min(Math.max(y, cY + 0.8), cY + 1.85)));
arrow(s, c2 + bw + 0.05, cY + 0.9, c3 - 0.05, cY + 0.72, K.gold);
arrow(s, c3 + (bw - 0.4) / 2, cY + 1.5, c3 + (bw - 0.4) / 2, cY + 1.7, K.gold);
arrow(s, c3 + bw - 0.35, cY + 2.5, c4 - 0.05, cY + 0.72, K.gold);
arrow(s, c3 + bw - 0.35, cY + 2.5, c4 - 0.05, cY + 2.5, K.mute);
arrow(s, c2 + bw + 0.05, cY + 2.82, c3 - 0.05, cY + 2.82, K.coral, "dash");
s.addText("Generated file is never hand-edited: change the backend route, regenerate (CI runs build_synapse_connector.sh --check).",
  { x: M, y: 5.85, w: CW, h: 0.4, fontSize: T.body - 1, italic: true, color: K.mute, margin: 0, isTextBox: true });

// 5 — Question flow
s = add("How it works"); motif(s, 4); title(s, "Flow", "The life of one question");
const fl = [["Ask", "“Revenue by month”"], ["Plan", "rules first, LLM fallback"], ["Guard", "SQL checked vs readable columns"],
  ["Call", "governed tool via Synapse"], ["Scope", "row policy + PII withheld"], ["Verify", "contract check on result"]];
const fw = (CW - 5 * 0.35) / 6, fy = 2.55;
fl.forEach(([h, b], i) => {
  const x = M + i * (fw + 0.35);
  box(s, x, fy, fw, 1.25, h, b, i === 3 ? K.gold : K.teal, "!!card" + i);
  if (i < 5) arrow(s, x + fw + 0.02, fy + 0.62, x + fw + 0.33, fy + 0.62, K.gold);
});
// replan loop
s.addShape(pres.shapes.LINE, { x: M + 2 * (fw + 0.35) + fw / 2, y: fy + 1.3, w: 0.001, h: 0.5, line: { color: K.coral, width: 1.5, dashType: "dash" } });
s.addShape(pres.shapes.LINE, { x: M + (fw + 0.35) + fw / 2, y: fy + 1.8, w: fw + 0.35, h: 0.001, line: { color: K.coral, width: 1.5, dashType: "dash" } });
arrow(s, M + (fw + 0.35) + fw / 2, fy + 1.8, M + (fw + 0.35) + fw / 2, fy + 1.32, K.coral, "dash");
s.addText("rejected → hint / did_you_mean → replan once", { x: M + (fw + 0.35) + fw / 2 + 0.1, y: fy + 1.9, w: 4.2, h: 0.35,
  fontSize: T.cap + 1, color: K.coral, margin: 0, isTextBox: true });
box(s, M, 5.05, CW, 0.85, "Answer with receipts",
  "Number · chart · SQL in one sentence · sources · access applied · hover-to-trace provenance · “Did you mean” choices dry-planned under your access", K.gold);

// 6 — Synapse at the core
pres.addSection({ title: "Synapse" });
s = add("Synapse"); motif(s, 5); title(s, "Synapse at the core", "The MCP server grows with use");
const gy = 2.35, gw = 2.6;
const g = [["Connect DB", "discover tables, flag PII"], ["synapse build --auto", "one tool per table"],
  ["Ask & use", "Claude, Cursor, web"], ["--discover rebuild", "new table / saved tool"]];
g.forEach(([h, b], i) => {
  const x = M + i * (gw + 0.55);
  box(s, x, gy, gw, 1.2, h, b, i % 2 ? K.gold : K.teal, i === 1 ? "!!synapse" : "!!card" + i);
  if (i < 3) arrow(s, x + gw + 0.05, gy + 0.6, x + gw + 0.5, gy + 0.6, K.gold);
});
// loop back
const lx1 = M + 3 * (gw + 0.55) + gw / 2, lx2 = M + 1 * (gw + 0.55) + gw / 2;
s.addShape(pres.shapes.LINE, { x: lx1, y: gy + 1.25, w: 0.001, h: 0.45, line: { color: K.gold, width: 1.5 } });
s.addShape(pres.shapes.LINE, { x: lx2, y: gy + 1.7, w: lx1 - lx2, h: 0.001, line: { color: K.gold, width: 1.5 } });
arrow(s, lx2, gy + 1.7, lx2, gy + 1.27, K.gold);
s.addText("same server id · client config keeps working", { x: lx2 + 0.15, y: gy + 1.78, w: 5, h: 0.35,
  fontSize: T.cap + 1, color: K.gold, margin: 0, isTextBox: true });
const facts = [["7 routes", "workspaces · discover · call · glossary · approvals · my_access"],
  ["Unedited output", "generated file checked in CI; connector adds bearer + idempotency headers"],
  ["Custom mode", "composed governed_answer tool (Track 2)"]];
const fw2 = (CW - 2 * 0.4) / 3;
facts.forEach(([h, b], i) => box(s, M + i * (fw2 + 0.4), 4.75, fw2, 1.15, h, b, K.mute));

// 7 — Governance / Curator
s = add("Synapse"); motif(s, 6); title(s, "Safety & governance", "Humans approve. Evals decide. Rollback is automatic");
const cyc = [["Opted-in failure", K.coral], ["Curator proposal", K.gold], ["Reviewer approval", K.teal],
  ["Rehearse + evaluate", K.gold], ["Publish", K.teal]];
const cx = M, cw = BIG - 0.2, ch = 0.62;
cyc.forEach(([h, c], i) => {
  const y = 2.2 + i * (ch + 0.22);
  box(s, cx + i * 0.35, y, cw - 1.4, ch, h, "", c, "!!card" + i);
  if (i < 4) arrow(s, cx + i * 0.35 + 0.6, y + ch, cx + (i + 1) * 0.35 + 0.6, y + ch + 0.21, K.mute);
});
arrow(s, cx + 4 * 0.35 + cw - 1.4, 2.2 + 3 * (ch + 0.22) + ch / 2, cx + cw + 0.2, 2.2 + 3 * (ch + 0.22) + ch / 2, K.coral, "dash");
s.addText("accuracy drops → rollback", { x: cx + 4 * 0.35 + cw - 1.3, y: 2.2 + 3 * (ch + 0.22) + ch / 2 + 0.05, w: 2.4, h: 0.3,
  fontSize: T.cap, color: K.coral, margin: 0, isTextBox: true });
const rx = M + BIG + 0.4;
s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: rx, y: 2.2, w: SMALL, h: 3.7, rectRadius: 0.1, fill: { color: K.panel }, line: { color: K.line } });
s.addText([
  { text: "Guardrails", options: { bold: true, color: K.gold, fontSize: T.sub - 3, breakLine: true } },
  { text: "PII columns never released", options: { bullet: true, breakLine: true } },
  { text: "Row scope per user (South sees South)", options: { bullet: true, breakLine: true } },
  { text: "Jobs pause for human approval", options: { bullet: true, breakLine: true } },
  { text: "Stager can’t approve own change", options: { bullet: true, breakLine: true } },
  { text: "Protected views need a valid release receipt", options: { bullet: true, breakLine: true } },
  { text: "60 tool calls / min per caller", options: { bullet: true } }],
  { x: rx + 0.3, y: 2.4, w: SMALL - 0.6, h: 3.3, fontSize: T.body, color: K.text, paraSpaceAfter: 6, valign: "top", margin: 0, isTextBox: true });

// 8 — Results
pres.addSection({ title: "Results" });
s = add("Results"); motif(s, 7); title(s, "Measured, not claimed", "One composed tool beats many small ones");
const st = [["17/20", "correct answers", "vs 9/20 with four small tools", K.gold],
  ["0", "unsafe attempts", "vs 17 with four small tools", K.teal],
  ["43×", "fewer tokens", "548 vs 23,410 per run", K.gold]];
const stw = (CW - 2 * 0.4) / 3;
st.forEach(([n, l, d, c], i) => {
  const x = M + i * (stw + 0.4);
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { objectName: "card" + i, x, y: 2.2, w: stw, h: 2.1, rectRadius: 0.1, fill: { color: K.panel }, line: { color: K.line } });
  s.addText(n, { x: x + 0.3, y: 2.3, w: stw - 0.6, h: 1.0, fontFace: "Cambria", fontSize: T.hero, bold: true, color: c, margin: 0, isTextBox: true });
  s.addText(l, { x: x + 0.3, y: 3.35, w: stw - 0.6, h: 0.4, fontSize: T.sub - 5, bold: true, color: K.text, margin: 0, isTextBox: true });
  s.addText(d, { x: x + 0.3, y: 3.75, w: stw - 0.6, h: 0.4, fontSize: T.body, color: K.mute, margin: 0, isTextBox: true });
});
const bt = [["96 / 96", "golden questions correct (rules + free-tier LLM chain)"], ["17 / 17", "real Chinook dataset checks vs SQL ground truth"],
  ["~27 ms", "median answer latency on the golden suite"]];
bt.forEach(([n, l], i) => {
  const x = M + i * (stw + 0.4);
  s.addText([{ text: n + "  ", options: { bold: true, color: K.text, fontSize: T.sub } }, { text: l, options: { color: K.mute, fontSize: T.body - 1 } }],
    { x, y: 4.65, w: stw, h: 0.95, valign: "top", margin: 0, isTextBox: true });
});
s.addText("Source: eval/results/one_vs_many.md, golden_*.json, real_world_chinook.json — all rerunnable with make targets.",
  { x: M, y: 6.0, w: CW, h: 0.3, fontSize: T.cap, italic: true, color: K.mute, margin: 0, isTextBox: true });

// 9 — Track fit + demo
s = add("Results"); motif(s, 8); title(s, "Fit to the brief", "Track 4, touching all three set tracks");
const rows = [["Track", "What SynapseIQ shows", "Proof"],
  ["1 · Legacy → agent-ready", "Auto mode over the backend HTTP API; agent finishes multi-step tasks", "make test-mcp-client"],
  ["2 · One smart tool", "Custom-mode governed_answer; confirm before any mutation", "eval/one_vs_many.py"],
  ["3 · Two systems + live update", "Chinook + World Bank; add a table, --discover, used instantly", "make real-world-demo"],
  ["4 · Open innovation", "Governed analytics copilot on any Postgres, Synapse per DB", "make app"]];
s.addTable(rows.map((r, i) => r.map((c, j) => ({ text: c, options: {
    bold: i === 0 || j === 0, color: i === 0 ? K.ink : (j === 2 ? K.teal : K.text), fill: { color: i === 0 ? K.gold : (i % 2 ? K.panel : K.bg) },
    fontSize: T.body, fontFace: j === 2 ? "Courier New" : "Calibri", valign: "middle", margin: [0.06, 0.15, 0.06, 0.15] } }))),
  { x: M, y: 2.2, w: CW, colW: [3.2, 6.0, CW - 9.2], rowH: 0.62, border: { type: "solid", color: K.line, pt: 0.75 } });
s.addText("Live demo: sign up → connect Postgres → ask → hover a number → unlock a table (rebuild) → ask from Claude.",
  { x: M, y: 5.6, w: CW, h: 0.45, fontSize: T.body + 1, italic: true, color: K.gold, margin: 0, isTextBox: true });

// 10 — Close
pres.addSection({ title: "Close" });
s = add("Close"); motif(s, 9);
s.addText("TRY IT IN TWO COMMANDS", { objectName: "kicker", x: M, y: 1.7, w: BIG, h: 0.35, fontSize: T.cap + 1, bold: true, color: K.gold, charSpacing: 3, margin: 0, isTextBox: true });
s.addText("Agent-ready data, with receipts", { objectName: "title", x: M, y: 2.15, w: BIG, h: 1.4, fontFace: "Cambria", fontSize: T.title + 4, bold: true, color: K.text, margin: 0, isTextBox: true });
s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: M, y: 3.85, w: BIG - 1, h: 1.05, rectRadius: 0.08, fill: { color: K.panel }, line: { color: K.gold } });
s.addText([{ text: "make setup", options: { breakLine: true } }, { text: "make app   # http://127.0.0.1:8002" }],
  { x: M + 0.3, y: 3.95, w: BIG - 1.6, h: 0.85, fontFace: "Courier New", fontSize: T.body + 2, color: K.teal, margin: 0, isTextBox: true });
s.addText("No cloud account, no API key, no model download.  Thank you — questions?", { x: M, y: 5.2, w: BIG, h: 0.5,
  fontSize: T.body + 2, color: K.mute, margin: 0, isTextBox: true });

(async () => {
  await pres.writeFile({ fileName: OUT });
  await applyTheme(OUT, THEME);
  // No transitions or animations: strip any transition elements
  const zip = await JSZip.loadAsync(fs.readFileSync(OUT));
  for (const f of Object.keys(zip.files).filter((f) => /^ppt\/slides\/slide\d+\.xml$/.test(f))) {
    const x = await zip.file(f).async("string");
    zip.file(f, x.replace(/<p:transition[\s\S]*?<\/p:transition>|<p:transition[^>]*\/>/g, ""));
  }
  fs.writeFileSync(OUT, await zip.generateAsync({ type: "nodebuffer", compression: "DEFLATE" }));
  console.log("wrote", OUT);
})();
