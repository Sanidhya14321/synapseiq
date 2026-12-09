// Product documentation: a docs-site layout (grouped sidebar tree + article) with how-to steps,
// theme-aware SVG diagrams (architecture, data flow, flowcharts) and the HTTP calls each feature makes.
// Routes below mirror ui/web.py (/workspace/api/*), mcp_server/app.py (/v1/*), curator/app.py (/v1/*)
// and the generated Synapse server agent/synapse_auto_server.py.
import {icon, esc} from "./ui.js";

/* ---------- Diagram primitives ---------- */
// nodes: {id,x,y,w,h,label,sub,kind}  kind: actor | svc | synapse | store | decision | step | end
// edges: [from, to, label?, {dash, side}]
export function diagram({w, h, nodes, edges, title}) {
  const by = Object.fromEntries(nodes.map(n => [n.id, n]));
  const port = (n, toward) => {
    const cx = n.x + n.w / 2, cy = n.y + n.h / 2, tx = toward.x + toward.w / 2, ty = toward.y + toward.h / 2;
    const dx = tx - cx, dy = ty - cy;
    if (Math.abs(dx) * n.h > Math.abs(dy) * n.w) return [dx > 0 ? n.x + n.w : n.x, cy, "h"];
    return [cx, dy > 0 ? n.y + n.h : n.y, "v"];
  };
  const shape = n => {
    const cls = `dg-node dg-${n.kind || "svc"}`;
    const cx = n.x + n.w / 2, cy = n.y + n.h / 2;
    let body;
    if (n.kind === "decision") body = `<polygon points="${cx},${n.y} ${n.x + n.w},${cy} ${cx},${n.y + n.h} ${n.x},${cy}"/>`;
    else if (n.kind === "store") body = `<path d="M${n.x},${n.y + 8} a${n.w / 2},8 0 0 0 ${n.w},0 v${n.h - 16} a${n.w / 2},8 0 0 1 ${-n.w},0 z"/><ellipse cx="${cx}" cy="${n.y + 8}" rx="${n.w / 2}" ry="8"/>`;
    else body = `<rect x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="${n.kind === "end" ? n.h / 2 : 8}"/>`;
    const ly = n.sub ? cy - 4 : cy + 4;
    return `<g class="${cls}">${body}<text x="${cx}" y="${n.kind === "store" ? ly + 6 : ly}" class="dg-label">${esc(n.label)}</text>${n.sub ? `<text x="${cx}" y="${(n.kind === "store" ? ly + 6 : ly) + 15}" class="dg-sub">${esc(n.sub)}</text>` : ""}</g>`;
  };
  const edge = ([a, b, label, opt = {}]) => {
    const A = by[a], B = by[b];
    const [x1, y1, o1] = port(A, B), [x2, y2] = port(B, A);
    const d = o1 === "h" ? `M${x1},${y1} C${(x1 + x2) / 2},${y1} ${(x1 + x2) / 2},${y2} ${x2},${y2}` : `M${x1},${y1} C${x1},${(y1 + y2) / 2} ${x2},${(y1 + y2) / 2} ${x2},${y2}`;
    const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
    const tw = label ? label.length * 6.2 + 12 : 0;
    return `<g class="dg-edge${opt.dash ? " dash" : ""}"><path d="${d}" marker-end="url(#dg-arrow)"/>${label ? `<rect class="dg-tag" x="${mx - tw / 2}" y="${my - 9}" width="${tw}" height="18" rx="9"/><text x="${mx}" y="${my + 4}" class="dg-edge-label">${esc(label)}</text>` : ""}</g>`;
  };
  return `<figure class="diagram"><svg viewBox="0 0 ${w} ${h}" role="img" aria-label="${esc(title)}"><defs><marker id="dg-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" class="dg-head"/></marker></defs>${edges.map(edge).join("")}${nodes.map(shape).join("")}</svg><figcaption>${esc(title)}</figcaption></figure>`;
}

const httpTable = rows => `<div class="table-wrap"><table class="http"><thead><tr><th scope="col">Method</th><th scope="col">Path</th><th scope="col">What it does</th></tr></thead><tbody>${rows.map(([m, p, d]) => `<tr><td><span class="method m-${m.toLowerCase()}">${m}</span></td><td><code>${esc(p)}</code></td><td>${esc(d)}</td></tr>`).join("")}</tbody></table></div>`;
const steps = list => `<ol class="doc-steps">${list.map(s => `<li>${s}</li>`).join("")}</ol>`;
const note = (text, kind = "info") => `<aside class="callout ${kind}">${icon(kind === "warn" ? "info" : "info", 16)}<div>${text}</div></aside>`;
const who = list => `<p class="doc-meta">${list.map(r => `<span class="pill">${esc(r)}</span>`).join("")}</p>`;
const open = (view, label) => `<button type="button" class="btn secondary" data-action="nav" data-view="${view}">${icon("arrow", 16)}<span>${esc(label)}</span></button>`;

// A small, reusable "feature data flow" diagram: Browser → Web → (Agent → Synapse) → Backend → Store
function flow({title, mid = [], store = "Postgres warehouse", storeSub = "read-only role", extra}) {
  const cols = [{id: "u", label: "Browser", sub: "workspace UI", kind: "actor"}, {id: "web", label: "Web app :8002", sub: "/workspace/api", kind: "svc"}, ...mid, {id: "be", label: "Backend :8000", sub: "policy + audit", kind: "svc"}, {id: "db", label: store, sub: storeSub, kind: "store"}];
  // Up to 4 per row; longer chains wrap and run back right-to-left so labels stay legible.
  const per = 4, gap = 48, nw = 150, nh = 56, rowH = 110, w = per * nw + (per - 1) * gap + 20;
  const nodes = cols.map((c, i) => {
    const row = Math.floor(i / per), k = i % per, col = row % 2 ? per - 1 - k : k;
    return {...c, x: 10 + col * (nw + gap), y: 20 + row * rowH, w: nw, h: nh};
  });
  const edges = nodes.slice(1).map((n, i) => [nodes[i].id, n.id]);
  let h = 20 + Math.ceil(cols.length / per) * rowH - 30;
  if (extra) {
    const be = nodes.find(n => n.id === "be");
    nodes.push({...extra, x: be.x, y: h + 30, w: nw, h: nh}); edges.push(["be", extra.id, extra.edge, {dash: true}]); h += rowH;
  }
  return diagram({w, h: h + 10, nodes, edges, title});
}
const AGENT = {id: "ag", label: "Agent", sub: "LangGraph planner", kind: "svc"};
const SYN = {id: "syn", label: "Synapse server", sub: "generated MCP", kind: "synapse"};

/* ---------- Articles ---------- */
export const DOCS = [
  ["Getting started", [
    ["intro", "What is SynapseIQ", () => `
      <p class="lead">SynapseIQ lets people ask questions of company data in plain English and get answers they can trust. Every answer comes with its SQL, sources and the policy checks it passed.</p>
      <p>Tables, reviewed views and ML models are exposed as <b>governed tools</b>. Each workspace gets an MCP server generated by the <b>2nd Brain Labs Synapse CLI</b>. Every question, from this UI, the chat or an AI assistant such as Claude, goes through that server and the backend's policy layer.</p>
      ${diagram({w: 720, h: 150, title: "The idea in one line", nodes: [
        {id: "q", label: "Question", sub: "plain English", kind: "actor", x: 10, y: 45, w: 120, h: 56},
        {id: "p", label: "Planner", sub: "picks a tool", kind: "svc", x: 160, y: 45, w: 120, h: 56},
        {id: "s", label: "Synapse", sub: "governed tool call", kind: "synapse", x: 310, y: 45, w: 130, h: 56},
        {id: "b", label: "Policy checks", sub: "role · rows · cost", kind: "svc", x: 470, y: 45, w: 120, h: 56},
        {id: "a", label: "Answer", sub: "+ SQL + sources", kind: "end", x: 620, y: 45, w: 92, h: 56}],
        edges: [["q", "p"], ["p", "s"], ["s", "b"], ["b", "a"]]})}
      <h2>Who uses what</h2>
      <div class="table-wrap"><table><thead><tr><th>Role</th><th>Typical pages</th></tr></thead><tbody>
      <tr><td>Analyst</td><td>Ask Synapse, Data catalog, Knowledge, Models</td></tr>
      <tr><td>Operator</td><td>Pipelines &amp; jobs, Models</td></tr>
      <tr><td>Reviewer / approver</td><td>Approvals, Curator, Evaluation</td></tr>
      <tr><td>Owner</td><td>Data &amp; team, Datasets, Integrations</td></tr></tbody></table></div>`],
    ["signup", "Sign up and workspaces", () => `
      ${who(["Everyone"])}
      <p>The first account in a workspace owns it. Owners connect databases and invite people; everyone else gets the role they were invited with.</p>
      ${steps(["Open the app and choose <b>Create an account</b>. Use your work email and a password of at least 10 characters.",
        "You land in the <b>sample workspace</b>. It's safe to explore.",
        "Owners: open <b>Data &amp; team → Connect a database</b> and paste a read-only Postgres URL. SynapseIQ discovers the tables, withholds PII columns and builds that database's Synapse server.",
        "Switch workspaces from the selector at the top of the sidebar. Each one has its own catalog, conversations and members."])}
      ${note("Connection URLs are encrypted at rest (Fernet). SynapseIQ only ever reads your databases.")}
      <h2>Under the hood</h2>
      ${diagram({w: 760, h: 200, title: "Sign-up and connecting a database", nodes: [
        {id: "u", label: "Browser", kind: "actor", x: 10, y: 30, w: 120, h: 50},
        {id: "web", label: "Web app", sub: "/workspace/api", x: 170, y: 30, w: 130, h: 50},
        {id: "be", label: "Backend", sub: "accounts · sources", x: 350, y: 30, w: 140, h: 50},
        {id: "st", label: "State store", sub: "accounts, sources", kind: "store", x: 540, y: 22, w: 140, h: 66},
        {id: "cli", label: "Synapse CLI", sub: "npm exec, --discover", kind: "synapse", x: 350, y: 130, w: 140, h: 50},
        {id: "srv", label: "Workspace server", sub: "synapse_auto_server", kind: "synapse", x: 540, y: 130, w: 140, h: 50}],
        edges: [["u", "web", "POST /signup"], ["web", "be"], ["be", "st"], ["be", "cli", "on connect", {dash: true}], ["cli", "srv", "generates"]]})}
      ${httpTable([["GET", "/workspace/api/config", "Sign-up settings (open sign-up, allowed domains)"], ["POST", "/workspace/api/signup", "Create the account → backend POST /v1/accounts/signup"], ["GET", "/workspace/api/session", "Who you are and which workspaces you can open"], ["POST", "/workspace/api/sources", "Connect a database → backend POST /v1/sources"], ["POST", "/workspace/api/{ws}/synapse-server", "Rebuild the workspace's Synapse server"]])}`],
    ["tour", "Quick tour", () => `
      <p>The sidebar is grouped by what you're doing:</p>
      <dl class="doc-defs"><dt>Explore</dt><dd>Overview, Ask Synapse, Data catalog, Knowledge, Datasets, Models: finding and asking.</dd>
      <dt>Operations</dt><dd>Pipelines &amp; jobs, Approvals, Curator, Activity, Evaluation: work that changes things and its audit trail.</dd>
      <dt>Settings</dt><dd>Data &amp; team, Integrations, Docs.</dd></dl>
      ${note("Almost everything can also be done from the chat. Type <code>help</code> in Ask Synapse to see the commands.")}
      ${steps(["Start on <b>Overview</b> to see what the workspace holds.", "Ask a question in <b>Ask Synapse</b>; open the SQL and sources under the answer.", "Check <b>Knowledge</b> for the definitions the planner uses.", "If an answer is wrong, mark it. The Curator turns opted-in feedback into a reviewed fix."])}`],
  ]],
  ["Using SynapseIQ", [
    ["ask", "Ask Synapse", () => `
      ${who(["Everyone"])}
      <p>Ask in your own words. The answer is a sentence, or a table for comparisons, with the SQL, sources and policy checks one click away.</p>
      ${steps(["Type a question such as <i>revenue by region last quarter</i> and press <kbd>Enter</kbd> (<kbd>Shift</kbd>+<kbd>Enter</kbd> for a new line).",
        "If the question is ambiguous, pick one of the suggested clarifications.",
        "Switch between <b>Text</b> and <b>Table</b> under the composer. Hover a number to see the row it came from.",
        "Use the answer's actions: export CSV, pin, schedule, save as a tool for Claude, or mark it wrong.",
        "Past conversations are on the left. Open, rename, pin, summarise or delete them from the ⋯ menu."])}
      <h2>How a question becomes an answer</h2>
      ${diagram({w: 760, h: 330, title: "Ask: planning, Synapse call and policy flowchart", nodes: [
        {id: "s", label: "Question", kind: "end", x: 20, y: 20, w: 130, h: 44},
        {id: "r", label: "Phrase rules match?", kind: "decision", x: 190, y: 4, w: 170, h: 76},
        {id: "llm", label: "LLM planner", sub: "Gemini → Groq", x: 200, y: 120, w: 150, h: 50},
        {id: "c", label: "Clarify?", kind: "decision", x: 410, y: 4, w: 120, h: 76},
        {id: "ch", label: "Show choices", kind: "step", x: 580, y: 18, w: 150, h: 48},
        {id: "syn", label: "Synapse call", sub: "POST /v1/…/tools/{name}", kind: "synapse", x: 395, y: 120, w: 150, h: 50},
        {id: "pol", label: "Policy OK?", kind: "decision", x: 410, y: 200, w: 120, h: 76},
        {id: "rp", label: "Re-plan once", sub: "SQL guard hint", kind: "step", x: 580, y: 120, w: 150, h: 50},
        {id: "ans", label: "Answer + SQL", kind: "end", x: 580, y: 260, w: 150, h: 44},
        {id: "ap", label: "Needs approval", sub: "write / job", kind: "step", x: 200, y: 214, w: 150, h: 50}],
        edges: [["s", "r"], ["r", "c", "yes"], ["r", "llm", "no"], ["llm", "c"], ["c", "ch", "yes"], ["c", "syn", "no"], ["syn", "pol"], ["pol", "ans", "yes"], ["pol", "rp", "rejected"], ["rp", "syn", "", {dash: true}], ["pol", "ap", "write"]]})}
      ${flow({title: "Ask: data flow", mid: [AGENT, SYN]})}
      ${httpTable([["POST", "/workspace/api/{ws}/ask", "Run a question through the agent (LangGraph)"], ["GET", "/v1/workspaces/{ws}/tools", "Synapse discover: tools this caller may use"], ["POST", "/v1/workspaces/{ws}/tools/{name}", "Synapse call: run the governed tool"], ["GET", "/workspace/api/{ws}/conversations", "List your conversations"], ["GET", "/workspace/api/{ws}/threads/{id}", "Load a conversation's turns"], ["POST", "/workspace/api/{ws}/feedback", "Mark an answer right or wrong"], ["GET", "/workspace/api/{ws}/recommendations", "Suggested questions (cached 10 min)"]])}
      ${open("ask", "Open Ask Synapse")}`],
    ["catalog", "Data catalog", () => `
      ${who(["Everyone"])}
      <p>Every table and view you are allowed to read, its columns and where it came from. Columns withheld for PII don't appear.</p>
      ${steps(["Search by name or filter by schema.", "Open a dataset to see its columns, grain and lineage.", "With the right role, choose <b>Run read-only SQL</b>. The SQL guard rejects writes and unknown columns and suggests the closest readable column."])}
      ${flow({title: "Catalog: data flow", mid: [SYN]})}
      ${httpTable([["GET", "/workspace/api/{ws}/catalog", "Discovered tools for this workspace"], ["GET", "/workspace/api/{ws}/describe/{tool}", "Columns, grain and lineage for one dataset"], ["POST", "/v1/workspaces/{ws}/tools/run_readonly_sql", "Read-only SQL through the guard"]])}
      ${open("catalog", "Open Data catalog")}`],
    ["knowledge", "Knowledge", () => `
      ${who(["Everyone"])}
      <p>What the workspace knows, in one place: tables, approved definitions, verified queries, saved tools and protected columns. The planner reads the same definitions.</p>
      ${steps(["Browse the sections; select a verified query to run it.", "Propose a verified query from any good answer (<b>Save as verified</b>). It becomes a Curator proposal.", "Once a reviewer approves it, it shows up here and the planner starts reusing it for similar questions."])}
      ${flow({title: "Knowledge: data flow", mid: [SYN], extra: {id: "cur", label: "Curator :8001", sub: "proposals", kind: "svc", edge: "POST /v1/examples"}})}
      ${httpTable([["GET", "/workspace/api/{ws}/glossary", "Definitions, examples, saved tools (filtered by your access)"], ["POST", "/workspace/api/{ws}/examples", "Propose a verified query → Curator POST /v1/examples"], ["GET", "/workspace/api/{ws}/access", "What you can and can't read"]])}
      ${open("knowledge", "Open Knowledge")}`],
    ["datasets", "Datasets", () => `
      ${who(["Owners"])}
      <p>Combine tables from databases you own, upload a CSV, then export it or prepare it for machine learning. Your source databases are only read; results land in a separate derived database.</p>
      ${steps(["Choose <b>New dataset</b> and pick tables and columns from the databases you own.", "Choose <b>Join</b> (pick the key) or <b>Stack</b>. Optionally aggregate.", "Preview, name it and build. A new workspace <code>ds_&lt;name&gt;</code> appears and Synapse builds its server.", "Export as CSV, or open <b>Prepare for ML</b> to get a cleaned, encoded table and a recipe."])}
      ${note("Specs are validated on the server: you must own every input, PII is never copied, and only a fixed set of filters and aggregates is allowed. The LLM only fills in the spec.", "warn")}
      ${flow({title: "Datasets: data flow", store: "Derived Postgres", storeSub: "schema ds_<slug>", extra: {id: "cli", label: "Synapse CLI", sub: "builds server", kind: "synapse", edge: "register"}})}
      ${httpTable([["GET", "/workspace/api/datasets", "Your datasets and the sources you may combine"], ["POST", "/workspace/api/datasets/plan", "Turn a sentence into a dataset spec"], ["POST", "/workspace/api/datasets/preview", "Preview rows → /v1/datasets/preview"], ["POST", "/workspace/api/datasets", "Build it → /v1/datasets"], ["POST", "/workspace/api/datasets/csv", "Upload a CSV → /v1/datasets/csv"], ["GET", "/workspace/api/{ws}/csv", "Download as CSV"], ["POST", "/workspace/api/{ws}/prepare", "Prepare for ML"], ["DELETE", "/workspace/api/datasets/{ws}", "Delete a dataset"]])}
      ${open("datasets", "Open Datasets")}`],
    ["models", "Models", () => `
      ${who(["Analysts", "Operators"])}
      <p>Registered ML models are tools as well: score inputs and check drift. Scoring is read-only; retraining is a job that needs approval.</p>
      ${steps(["Open a model to see its inputs and current version.", "Enter inputs and choose <b>Score</b>, or ask in chat: <i>score customer 42 for churn</i>.", "Check drift; if it's high, an operator can submit a retrain job."])}
      ${flow({title: "Models: data flow", mid: [SYN], store: "Model registry", storeSub: "scoring adapter"})}
      ${httpTable([["POST", "/v1/workspaces/{ws}/tools/predict_{model}", "Score inputs through Synapse"], ["GET", "/workspace/api/{ws}/catalog", "Model tools and their metadata"]])}
      ${open("models", "Open Models")}`],
    ["jobs", "Pipelines & jobs", () => `
      ${who(["Operators"])}
      <p>Jobs such as retraining change things, so they never run straight away. Submitting one creates an approval; the job starts only after a person approves it.</p>
      ${steps(["Submit a job from the page or from chat.", "It appears as <b>waiting for approval</b>.", "After approval it runs; its status and history are listed here."])}
      ${diagram({w: 720, h: 120, title: "Job lifecycle", nodes: [
        {id: "a", label: "Submitted", kind: "end", x: 10, y: 36, w: 120, h: 44}, {id: "b", label: "Pending approval", kind: "step", x: 170, y: 36, w: 150, h: 44},
        {id: "c", label: "Approved?", kind: "decision", x: 360, y: 18, w: 120, h: 80}, {id: "d", label: "Running → done", kind: "step", x: 520, y: 8, w: 180, h: 40}, {id: "e", label: "Rejected", kind: "end", x: 520, y: 70, w: 180, h: 40}],
        edges: [["a", "b"], ["b", "c"], ["c", "d", "yes"], ["c", "e", "no"]]})}
      ${httpTable([["GET", "/workspace/api/{ws}/jobs", "Job history"], ["POST", "/v1/workspaces/{ws}/tools/{submit_job}", "Submit (returns an approval id)"]])}
      ${open("jobs", "Open Pipelines & jobs")}`],
    ["approvals", "Approvals", () => `
      ${who(["Approvers", "Owners"])}
      <p>Anything that changes data or costs compute waits here: jobs, unlocking a table, releasing a column.</p>
      ${steps(["Open a pending item to see who asked, what will run and why.", "Approve or reject, optionally with a note.", "The conversation that asked for it resumes automatically."])}
      ${note("Approval decisions are deliberately <b>not</b> exposed through the Synapse server. AI assistants can list approvals but can never approve them.", "warn")}
      ${flow({title: "Approvals: data flow"})}
      ${httpTable([["GET", "/workspace/api/{ws}/approvals", "Pending and decided approvals"], ["POST", "/workspace/api/{ws}/approvals/{id}", "Approve or reject"], ["POST", "/workspace/api/{ws}/approvals/{id}/conversation", "Resume the conversation that asked"]])}
      ${open("approvals", "Open Approvals")}`],
    ["curator", "Curator", () => `
      ${who(["Reviewers"])}
      <p>The Curator makes answers better over time. When someone marks an answer wrong (and opted in), it proposes a fix: a definition, a verified query or a view. It tests the fix, a reviewer approves it, and it rolls back automatically if accuracy drops.</p>
      ${steps(["Open a proposal and read the diff and evaluation scores.", "Protected views are rehearsed first in a disposable backend; wait for <b>ready for review</b>.", "Approve to publish. The person who staged a change can't approve it.", "Watch Evaluation; a drop in accuracy rolls the change back."])}
      ${diagram({w: 760, h: 140, title: "Curator: proposal lifecycle", nodes: [
        {id: "f", label: "Feedback", sub: "opted-in", kind: "actor", x: 10, y: 40, w: 110, h: 54}, {id: "p", label: "Proposal", x: 150, y: 40, w: 110, h: 54},
        {id: "r", label: "Rehearsal", sub: "side backend", kind: "synapse", x: 290, y: 40, w: 120, h: 54}, {id: "v", label: "Review", sub: "not the stager", x: 440, y: 40, w: 110, h: 54},
        {id: "e", label: "Evaluate", sub: "scoped suite", x: 580, y: 40, w: 80, h: 54}, {id: "pub", label: "Live", kind: "end", x: 690, y: 46, w: 60, h: 42}],
        edges: [["f", "p"], ["p", "r"], ["r", "v"], ["v", "e"], ["e", "pub"]]})}
      ${httpTable([["GET", "/workspace/api/{ws}/curator/proposals", "Proposals (every version)"], ["POST", "/workspace/api/{ws}/curator/proposals/{id}", "Decision → Curator /v1/proposals/{id}/decisions"], ["POST", "/workspace/api/{ws}/curator/proposals/{id}/rehearsals", "Rehearse a protected view"], ["GET", "/workspace/api/{ws}/curator/operations/{id}", "Progress of a background publication"], ["POST", "/workspace/api/{ws}/curator/runs", "Run an evaluation"]])}
      ${open("curator", "Open Curator")}`],
    ["activity", "Activity & audit", () => `
      ${who(["Auditors", "Owners"])}
      <p>Catalog changes and the audit trail: who asked or did what, when, and with which outcome. Every tool call through Synapse writes an audit record.</p>
      ${httpTable([["GET", "/workspace/api/{ws}/activity", "Catalog and Curator events"], ["GET", "/workspace/api/{ws}/audit", "Audit records"]])}
      ${open("activity", "Open Activity")}`],
    ["evaluation", "Evaluation", () => `
      ${who(["Everyone"])}
      <p>Measured accuracy and safety from the golden, red-team and holdout question sets, plus real-world checks against SQL ground truth. Synthetic fixture results are labelled separately from live verification.</p>
      ${httpTable([["GET", "/workspace/api/evaluations/summary", "Latest evaluation results"]])}
      ${open("evaluation", "Open Evaluation")}`],
    ["data", "Data & team", () => `
      ${who(["Owners"])}
      <p>Connect databases, see what's withheld, invite people and check each database's Synapse server.</p>
      ${steps(["<b>Connect</b>: paste a read-only Postgres URL. Discovery, PII detection and server generation run in the background.", "<b>Invite</b>: add a teammate by email with a role.", "<b>Access requests</b>: approve or decline requests to release a column. Columns whose names look sensitive can never be released.", "<b>Synapse server</b>: see its status and rebuild it after unlocking tables or saving tools."])}
      ${httpTable([["GET", "/workspace/api/sources", "Connected databases"], ["POST", "/workspace/api/sources", "Connect"], ["DELETE", "/workspace/api/sources/{ws}", "Disconnect"], ["GET/POST", "/workspace/api/{ws}/members", "List / invite members"], ["POST", "/workspace/api/{ws}/access-requests/{id}", "Decide an access request"], ["POST", "/workspace/api/{ws}/synapse-server", "Rebuild the Synapse server"]])}
      ${open("data", "Open Data & team")}`],
    ["integrations", "Integrations & MCP clients", () => `
      ${who(["Everyone"])}
      <p>Use this workspace from Claude, Cursor and other MCP clients through the same Synapse server and the same policy checks.</p>
      ${steps(["Open <b>Integrations</b> and create a personal access token (<code>siq_pat_…</code>). Tokens are read-only.", "Copy the ready-made MCP configuration for your client.", "The client starts <code>python -m agent.synapse_stdio</code>, which serves the generated Synapse server over stdio under your token."])}
      ${diagram({w: 720, h: 120, title: "External MCP client path", nodes: [
        {id: "c", label: "Claude / Cursor", kind: "actor", x: 10, y: 36, w: 140, h: 50}, {id: "s", label: "synapse_stdio", sub: "your token", kind: "synapse", x: 190, y: 36, w: 140, h: 50},
        {id: "b", label: "Backend :8000", sub: "same policy", x: 370, y: 36, w: 140, h: 50}, {id: "d", label: "Warehouse", kind: "store", x: 550, y: 28, w: 150, h: 66}],
        edges: [["c", "s", "stdio"], ["s", "b", "HTTPS"], ["b", "d"]]})}
      ${httpTable([["GET", "/workspace/api/tokens", "Your tokens"], ["POST", "/workspace/api/tokens", "Create a read-only token"], ["DELETE", "/workspace/api/tokens/{id}", "Revoke"]])}
      ${open("integrations", "Open Integrations")}`],
    ["commands", "Chat commands", () => `
      <p>The chat runs the workspace too. Commands only match exact phrasings, so data questions are never mistaken for commands. Anything that changes something asks you to confirm first.</p>
      <div class="table-wrap"><table><thead><tr><th>Type</th><th>What happens</th></tr></thead><tbody>
      <tr><td><code>help</code></td><td>List every command</td></tr><tr><td><code>knowledge</code></td><td>What this workspace knows</td></tr>
      <tr><td><code>show approvals</code></td><td>Pending approvals</td></tr><tr><td><code>my conversations</code></td><td>Your recent conversations</td></tr>
      <tr><td><code>invite name@company.com as analyst</code></td><td>Invite, after confirmation</td></tr><tr><td><code>create a token for Claude</code></td><td>Read-only MCP access</td></tr></tbody></table></div>`],
  ]],
  ["Architecture", [
    ["architecture", "System architecture", () => `
      <p>Four services on loopback (or containers), with Postgres for the warehouse and state. Every data access, whether from the UI, the chat or an external assistant, passes through a Synapse-generated MCP server and then the backend's policy layer.</p>
      ${diagram({w: 800, h: 400, title: "SynapseIQ architecture", nodes: [
        {id: "br", label: "Browser", sub: "workspace UI", kind: "actor", x: 20, y: 30, w: 140, h: 54},
        {id: "mcp", label: "Claude / Cursor", sub: "MCP client", kind: "actor", x: 20, y: 300, w: 140, h: 54},
        {id: "web", label: "Web + chat :8002", sub: "ui/serve.py", x: 220, y: 30, w: 160, h: 54},
        {id: "ag", label: "Agent", sub: "LangGraph · planner", x: 220, y: 150, w: 160, h: 54},
        {id: "syn", label: "Synapse servers", sub: "generated by Synapse CLI", kind: "synapse", x: 220, y: 290, w: 160, h: 70},
        {id: "be", label: "Backend :8000", sub: "mcp_server · policy · audit", x: 450, y: 150, w: 170, h: 54},
        {id: "cur", label: "Curator :8001", sub: "proposals · eval", x: 450, y: 30, w: 170, h: 54},
        {id: "wh", label: "Warehouse", sub: "Postgres (read-only)", kind: "store", x: 660, y: 120, w: 130, h: 80},
        {id: "st", label: "State", sub: "Postgres / SQLite", kind: "store", x: 660, y: 240, w: 130, h: 80},
        {id: "llm", label: "LLM chain", sub: "Gemini → Groq", kind: "actor", x: 450, y: 290, w: 170, h: 54}],
        edges: [["br", "web", "HTTPS"], ["web", "ag"], ["web", "cur", "/curator/*"], ["ag", "syn", "discover / call"], ["mcp", "syn", "stdio"], ["syn", "be", "HTTP /v1"], ["ag", "llm", "only if rules miss", {dash: true}], ["be", "wh", "SQL"], ["be", "st"], ["cur", "be", "evaluate"]]})}
      <h2>Components</h2>
      <dl class="doc-defs">
      <dt>Web + chat (<code>ui/serve.py</code>)</dt><dd>Serves this UI, the Chainlit chat at <code>/chat/</code> and the <code>/workspace/api</code> routes. Runs the agent in-process.</dd>
      <dt>Agent (<code>agent/</code>)</dt><dd>A LangGraph graph: plan → (clarify) → call tool → verify → answer. Rules-first planner; the LLM chain is a fallback.</dd>
      <dt>Synapse servers</dt><dd>One MCP server per workspace, generated by the 2nd Brain Labs Synapse CLI (<code>agent/synapse_auto_server.py</code>). Seven routes: workspaces, discover, call, glossary, list_approvals, get_approval, my_access.</dd>
      <dt>Backend (<code>mcp_server/</code>, <code>backend/</code>)</dt><dd>Identity, record policy, SQL guard, row and cost limits, audit. Talks to the warehouse.</dd>
      <dt>Curator (<code>curator/</code>)</dt><dd>Turns feedback into proposals, rehearses, evaluates, publishes and rolls back.</dd></dl>`],
    ["synapse", "How Synapse is used", () => `
      <p><b>2nd Brain Labs Synapse</b> is the transport for every governed read. The backend describes its routes; the Synapse CLI generates an MCP server from them. SynapseIQ never hand-edits that file.</p>
      ${diagram({w: 780, h: 230, title: "Synapse: from backend routes to a governed tool call", nodes: [
        {id: "r", label: "Backend routes", sub: "docstrings + schemas", x: 10, y: 20, w: 150, h: 56},
        {id: "cli", label: "Synapse CLI", sub: "--discover", kind: "synapse", x: 200, y: 20, w: 140, h: 56},
        {id: "gen", label: "Generated server", sub: "synapse_auto_server.py", kind: "synapse", x: 380, y: 20, w: 170, h: 56},
        {id: "con", label: "SynapseConnector", sub: "+ bearer, correlation, idempotency", x: 380, y: 140, w: 170, h: 60},
        {id: "ag", label: "Agent / stdio client", kind: "actor", x: 200, y: 144, w: 140, h: 52},
        {id: "be", label: "Backend /v1", sub: "policy + audit", x: 600, y: 140, w: 160, h: 60}],
        edges: [["r", "cli"], ["cli", "gen", "generates"], ["ag", "con", "discover / call"], ["gen", "con", "hosted by", {dash: true}], ["con", "be", "HTTP"]]})}
      ${steps(["<b>Build</b>: when a database is connected, or tables are unlocked, or a tool is saved, the backend runs the pinned Synapse CLI (<code>npm exec</code>) with <code>--discover</code>.", "<b>Host</b>: <code>agent/synapse_connector.py</code> loads the generated module and swaps its HTTP client for one that adds your bearer token, a correlation ID and an idempotency key.", "<b>Call</b>: the agent uses <code>discover</code> to list tools and <code>call</code> to run one; the backend enforces policy and writes the audit record.", "<b>Check</b>: CI runs <code>automation/build_synapse_connector.sh --check</code> so the generated file always matches the routes."])}
      ${httpTable([["GET", "/v1/workspaces", "workspaces: what the caller can open"], ["GET", "/v1/workspaces/{ws}/tools", "discover: governed tools"], ["POST", "/v1/workspaces/{ws}/tools/{name}", "call: run a tool"], ["GET", "/v1/workspaces/{ws}/glossary", "glossary"], ["GET", "/v1/workspaces/{ws}/access", "my_access"], ["GET", "/v1/workspaces/{ws}/approvals", "list_approvals (read-only)"], ["GET", "/v1/workspaces/{ws}/approvals/{id}", "get_approval (read-only)"]])}`],
    ["lifecycle", "Request lifecycle", () => `
      <p>What happens, hop by hop, when you press Enter in Ask Synapse.</p>
      <ol class="seq">
        <li><span class="pill">Browser → Web</span><code>POST /workspace/api/{ws}/ask</code> with the question, thread id, run id and correlation id.</li>
        <li><span class="pill">Agent</span>Loads thread state, checks <code>unlockable</code> tables, plans: rules first, LLM chain only if needed.</li>
        <li><span class="pill">Agent → Synapse → Backend</span><code>GET /v1/workspaces/{ws}/tools</code> (discover), then <code>POST /v1/workspaces/{ws}/tools/{name}</code> (call).</li>
        <li><span class="pill">Backend</span>Authenticates the bearer, applies role, row scope and withheld columns, guards the SQL, checks the cost estimate (EXPLAIN), runs it, writes the audit record.</li>
        <li><span class="pill">Warehouse</span>Executes read-only SQL; reviewed views are expanded per query.</li>
        <li><span class="pill">Agent</span>Verifies the result against the tool contract; re-plans once if the SQL guard rejected it with a hint.</li>
        <li><span class="pill">Web → Browser</span>Answer, rows, SQL, sources, policy checks. The browser writes the sentence locally (no model call).</li>
      </ol>
      ${note("Rate limits: 60 tool calls and 120 discoveries per minute per user. Over the limit returns HTTP 429.", "warn")}`],
    ["storage", "Data & storage", () => `
      <p>SynapseIQ keeps your data where it is and only reads it.</p>
      ${diagram({w: 760, h: 170, title: "Where data lives", nodes: [
        {id: "be", label: "Backend", x: 20, y: 50, w: 130, h: 56},
        {id: "wh", label: "Your databases", sub: "read-only roles", kind: "store", x: 210, y: 10, w: 150, h: 70},
        {id: "dv", label: "Derived DB", sub: "datasets ds_*", kind: "store", x: 210, y: 92, w: 150, h: 70},
        {id: "st", label: "State", sub: "catalog · audit · sources", kind: "store", x: 420, y: 50, w: 160, h: 70},
        {id: "ch", label: "Chat journal", sub: "threads · conversations", kind: "store", x: 610, y: 50, w: 140, h: 70}],
        edges: [["be", "wh", "SELECT"], ["be", "dv", "build"], ["be", "st"]]})}
      <dl class="doc-defs"><dt>Warehouse</dt><dd>Your Postgres databases, reached through <code>SYNAPSEIQ_WAREHOUSE_URL</code> or per-workspace sources (URLs encrypted).</dd>
      <dt>Derived database</dt><dd><code>SYNAPSEIQ_DERIVED_URL</code>; one schema per dataset.</dd>
      <dt>State</dt><dd>Catalog records, proposals, audit, accounts, sources, access requests, saved tools.</dd>
      <dt>Chat journal</dt><dd>Conversation threads and the conversation index, scoped to owner and workspace.</dd></dl>
      ${note("PII columns are withheld from catalogs, value profiles and datasets. The text scrubber never touches UUIDs.")}`],
    ["api", "HTTP API reference", () => `
      <p>The browser only talks to <code>/workspace/api</code>; that layer forwards to the backend (<code>/v1</code>) and Curator (<code>/v1</code>) with your identity.</p>
      <h2>Workspace API (web :8002)</h2>
      ${httpTable([["GET", "/workspace/api/session", "Current user and workspaces"], ["GET", "/workspace/api/{ws}/catalog", "Catalog"], ["GET", "/workspace/api/{ws}/glossary", "Knowledge"], ["POST", "/workspace/api/{ws}/ask", "Ask a question"], ["GET", "/workspace/api/{ws}/conversations", "Conversations"], ["GET", "/workspace/api/{ws}/approvals", "Approvals"], ["POST", "/workspace/api/{ws}/approvals/{id}", "Decide"], ["GET", "/workspace/api/{ws}/jobs", "Jobs"], ["GET", "/workspace/api/{ws}/audit", "Audit"], ["GET", "/workspace/api/{ws}/activity", "Activity"], ["GET", "/workspace/api/{ws}/curator/{collection}", "Curator data"], ["GET", "/workspace/api/datasets", "Datasets"], ["GET", "/workspace/api/sources", "Sources"], ["GET", "/workspace/api/tokens", "Tokens"]])}
      <h2>Backend (:8000)</h2>
      ${httpTable([["GET", "/v1/workspaces/{ws}/tools", "Discover"], ["POST", "/v1/workspaces/{ws}/tools/{name}", "Call a tool"], ["GET", "/v1/workspaces/{ws}/access", "Access"], ["POST", "/v1/accounts/signup", "Sign up"], ["POST", "/v1/sources", "Connect a database"], ["POST", "/v1/datasets", "Build a dataset"], ["POST", "/v1/tokens", "Create a token"], ["GET", "/ready", "Readiness"]])}
      <h2>Curator (:8001)</h2>
      ${httpTable([["GET", "/v1/proposals", "Proposals"], ["POST", "/v1/proposals/{id}/decisions", "Decide"], ["POST", "/v1/proposals/{id}/rehearsals", "Rehearse"], ["POST", "/v1/runs", "Run evaluation"], ["GET", "/v1/operations/{id}", "Operation progress"], ["POST", "/v1/examples", "Propose a verified query"]])}`],
  ]],
];

const flat = DOCS.flatMap(([group, items]) => items.map(([id, title, body]) => ({id, title, body, group})));

export function docsView(s) {
  const current = flat.find(d => d.id === s.doc) || flat[0];
  const i = flat.indexOf(current), prev = flat[i - 1], next = flat[i + 1];
  const q = (s.docQuery || "").toLowerCase();
  const tree = DOCS.map(([group, items]) => {
    const shown = items.filter(([, title]) => !q || title.toLowerCase().includes(q));
    if (!shown.length) return "";
    return `<details class="doc-group" open><summary>${esc(group)}${icon("chevrons", 13)}</summary><ul>${shown.map(([id, title]) => `<li><button type="button" class="doc-link${id === current.id ? " current" : ""}" data-action="doc" data-doc="${id}"${id === current.id ? ' aria-current="page"' : ""}>${esc(title)}</button></li>`).join("")}</ul></details>`;
  }).join("");
  const pager = `<nav class="doc-pager" aria-label="Docs pages">${prev ? `<button type="button" class="doc-next prev" data-action="doc" data-doc="${prev.id}"><small>Previous</small><span>${esc(prev.title)}</span></button>` : "<span></span>"}${next ? `<button type="button" class="doc-next" data-action="doc" data-doc="${next.id}"><small>Next</small><span>${esc(next.title)}</span></button>` : ""}</nav>`;
  return `<div class="docs"><aside class="doc-nav" aria-label="Documentation"><label class="search doc-search">${icon("search", 16)}<input id="doc-search" type="search" placeholder="Search docs" value="${esc(s.docQuery || "")}" aria-label="Search docs"></label>${tree || '<p class="muted">No matching pages.</p>'}</aside>
  <article class="doc-article"><p class="doc-crumb">${esc(current.group)}</p><h1>${esc(current.title)}</h1>${current.body()}${pager}</article></div>`;
}
export const docIds = flat.map(d => d.id);
