// Workspace commands typed into Ask Synapse: everything the dashboard does, one sentence away.
// Only whole, explicit phrasings match, so a data question ("show orders pending approval by region") still goes
// to the governed planner. Anything that changes something returns confirm: true and runs only after a click.

const PAGES = {
  overview: "overview", home: "overview", dashboard: "overview", catalog: "catalog", "data catalog": "catalog",
  datasets: "catalog", tables: "catalog", models: "models", "model registry": "models", jobs: "jobs",
  pipelines: "jobs", "pipelines & jobs": "jobs", "approvals page": "approvals", curator: "curator",
  activity: "activity", audit: "activity", "audit trail": "activity", evaluation: "evaluation", metrics: "evaluation",
  "data & team": "data", "data and team": "data", team: "data", settings: "data", databases: "data",
  integrations: "integrations", datasets: "datasets", "my datasets": "datasets", knowledge: "knowledge", "knowledge base": "knowledge", glossary: "knowledge",
};
const THIS = "(?:this|that|it|the last(?: answer| result)?|last(?: answer| result)?|the answer|the result)";
const rules = [
  ["help", /^(?:help|commands|what can you do|what can i (?:do|ask)(?: here)?|show (?:me )?(?:the )?commands)$/],
  ["knowledge", /^(?:knowledge(?: base)?|workspace knowledge|what do you know(?: about (?:this|the|my) (?:workspace|database|data))?|show (?:me )?(?:the )?(?:knowledge(?: base)?|glossary|definitions)|what (?:tables|data) (?:do (?:we|i) have|is (?:there|available)))$/],
  ["approvals", /^(?:(?:show|list|open|any) )?(?:me )?(?:my |the )?(?:pending )?approvals$|^what(?:'s| is) (?:waiting|pending)(?: for (?:me|my approval|review))?$/],
  ["protected", /^(?:what(?:'s| is) protected|privacy|(?:show|list) (?:me )?(?:the )?(?:protected|personal|withheld|hidden) (?:columns|data|fields)|what (?:can't|can ?not) (?:i|you) see)$/],
  ["access", /^(?:what can i see|my access|show my access|what are my permissions)$/],
  ["members", /^(?:who has access|(?:show|list) (?:me )?(?:the )?(?:team|members|people))$/],
  ["invite", /^invite (\S+@\S+?)(?: as (?:an? )?(analyst|owner))?$/],
  ["export", new RegExp(`^(?:export|download) ${THIS}?\\s*(?:as |to )?(?:a )?csv$|^(?:export|download) ${THIS}$`)],
  ["save-tool", new RegExp(`^save ${THIS}? ?as a(?:n mcp)? tool$`)],
  ["schedule", new RegExp(`^schedule ${THIS}(?: (daily|weekly|hourly))?$`)],
  ["pin", new RegExp(`^pin ${THIS}(?: to (?:the )?overview)?$`)],
  ["style", /^(?:answer|show answers|reply|respond)(?: me)? (?:as|in) (text|tables?|paragraphs?|sentences?)$/],
  ["summarize", /^(?:summari[sz]e|summary)(?: (?:this|the|our|my) (?:chat|conversation))?$/],
  ["download-conversation", /^(?:download|export|save) (?:this |the |our )?(?:chat|conversation)(?: as markdown)?$/],
  ["new", /^(?:new|start (?:a )?new|clear(?: the)?) (?:chat|conversation)$/],
  ["conversations", /^(?:(?:show|list) )?(?:me )?(?:my )?(?:past |previous |old )?(?:conversations|chats|chat history)$/],
  ["jobs", /^(?:show|list) (?:me )?(?:my |the |recent )?jobs$/],
  ["token", /^(?:create|make|get|give me) (?:an? )?(?:access token|token|mcp config(?:uration)?)(?: for (?:claude|cursor|my ai tool))?$|^(?:connect|use (?:this|it) (?:from|in)) (?:claude|cursor)$/],
  ["datasets", /^(?:show|list) (?:me )?(?:my |the )?datasets$|^my datasets$/],
  ["upload", /^(?:upload|import|add|load) (?:a |my |the )?(?:csv|spreadsheet|csv file)(?: file)?(?: as a (?:new )?dataset)?$/],
  ["download-table", /^(?:download|export) (?:the |this )?(?:whole |full |entire )?(?:dataset|table|data)(?: as (?:a )?csv)?$/],
  ["prepare", /^(?:pre-?process|prepare|clean(?: up)?|get|make)\b.*\b(?:ml|machine learning|model|training|ml[- ]ready|features?)\b.*$|^(?:pre-?process|clean)(?: (?:this|the|my|whole|entire) ?(?:dataset|data|table|database)?)+$/],
  ["dataset", /^(?:combine|merge|blend|union|join|stack)\s+.+\b(?:with|and|from|on|into|across)\b.+$|^(?:create|build|make|start) (?:a |me a )?(?:new )?(?:dataset|database|table|data ?set)\b.*$/],
  ["go", /^(?:go to|open|take me to|show) (?:the )?(.+?)(?: page)?$/],
];

/** A typed command, or null for an ordinary data question. */
export function parseCommand(text) {
  const raw = String(text || "").trim();
  const slash = raw.startsWith("/") && !raw.startsWith("/tool ");
  const q = raw.replace(/^\//, "").replace(/^(?:please|can you|could you|pls)\s+/i, "").replace(/[?.!\s]+$/, "")
    .replace(/\s+/g, " ").toLowerCase();
  if (!q || raw.startsWith("/tool ")) return null;
  for (const [kind, pattern] of rules) {
    const m = q.match(pattern);
    if (!m) continue;
    if (kind === "go") {
      const page = PAGES[m[1]];
      if (page) return {kind, page};
      continue;
    }
    if (kind === "invite") return {kind, email: m[1], role: m[2] || "analyst", confirm: true};
    if (kind === "schedule") return {kind, cadence: m[1] || "weekly"};
    if (kind === "style") return {kind, style: /^tab/.test(m[1]) ? "table" : "text"};
    if (kind === "save-tool") return {kind, confirm: true};
    if (kind === "dataset" || kind === "prepare") return {kind, text: raw.replace(/^\//, "")};
    return {kind};
  }
  return slash ? {kind: "unknown", text: raw} : null;
}

export const COMMANDS = [
  ["Find out", [["knowledge", "What this workspace knows: tables, definitions, verified queries, saved tools"],
    ["what can I see", "Your role, row scope and withheld columns"], ["what's protected", "Personal columns hidden from everyone"],
    ["show approvals", "Requests waiting for a decision, with Approve and Decline"], ["show jobs", "Recent jobs and their status"],
    ["who has access", "Members of this workspace"], ["show my conversations", "Past conversations"]]],
  ["Act on the last answer", [["export as csv", "Download the rows"], ["save as a tool", "Add it to this database's Synapse MCP server"],
    ["pin this", "Keep it on the overview"], ["schedule this weekly", "Re-run it as you, on a schedule"],
    ["answer as table", "Or: answer as text"]]],
  ["Build datasets", [["combine customer from Chinook with population from World Bank", "Join or stack tables from databases you own into a new dataset"],
    ["prepare this dataset for ML predicting lifetime value", "Clean, fill, scale and split it into a new _ml table"],
    ["upload a csv", "A spreadsheet becomes a dataset with a primary key"], ["download the table as csv", "Every non-personal column"],
    ["show my datasets", "What you've built and where it came from"]]],
  ["Conversation", [["summarize", "What was asked and found"], ["download conversation", "Markdown with tables"], ["new conversation", "Start fresh"]]],
  ["Workspace", [["invite name@company.com as analyst", "Asks you to confirm first"], ["create a token for Claude", "Read-only MCP access"],
    ["go to approvals", "Or any page: catalog, models, activity, evaluation, integrations…"]]],
];
