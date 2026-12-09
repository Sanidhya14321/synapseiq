import {narrate, summarize} from "./narrate.js";
import {docsView} from "./docs.js";
import {COMMANDS} from "./commands.js";
import {icon, esc, word, fmt, num, pct, short, prettyDate, badge, empty, button, dataTable, chartFor, toolMeta, recordData, labelWorkspace, formatCell} from "./ui.js";

export const views = {
  overview:["Overview","overview"], ask:["Ask Synapse","ask"], catalog:["Data catalog","catalog"],
  models:["Models","models"], jobs:["Pipelines & jobs","jobs"], approvals:["Approvals","approvals"],
  knowledge:["Knowledge","catalog"], datasets:["Datasets","table"], guide:["Docs","help"], docs:["Docs","help"], curator:["Curator","curator"], activity:["Activity","activity"], evaluation:["Evaluation","check"], data:["Data & team","catalog"], integrations:["Integrations","integrations"],
};
export const roles = (s, ...wanted) => wanted.some(role=>s.workspace?.roles?.includes(role));
const packNames=["retail","bfsi"];

export function datasets(s) {
  return s.tools.filter(t=>t.name.startsWith("describe_") && toolMeta(t).source).map(t=>{
    const m=toolMeta(t);
    return {...t, meta:m, schema:m.source.split(".")[0], query:s.tools.find(q=>q.name.startsWith("query_") && toolMeta(q).source===m.source)};
  });
}
export function models(s) {
  return s.tools.filter(t=>t.name.startsWith("predict_") && toolMeta(t).model_id).map(t=>({...t,meta:toolMeta(t)}));
}
const pending = s => s.approvals.filter(a=>a.status==="pending");
const canCurate = s => roles(s,"curator","reviewer","approver");
const canReview = s => roles(s,"reviewer","approver");

// A connected database has no models or jobs: those pages only appear where there is something on them.
export function dbOnly(s) {
  return !models(s).length&&!(s.jobs||[]).length&&!pending(s).length&&!(s.tools||[]).some(t=>/submit|retrain|score|drift|pipeline/i.test(t.name));
}
export function nav(s) {
  const groups = [["Explore",["overview","ask","catalog","knowledge","datasets","models"]],["Operations",["jobs","approvals","curator","activity","evaluation"]],["Settings",["data","integrations","docs"]]];
  return groups.map(([title,keys])=>`<section class="nav-section"><div>${title}</div>${keys.filter(key=>(key!=="curator"||canCurate(s))&&!(dbOnly(s)&&["models","jobs"].includes(key)&&s.view!==key)).map(key=>{
    const [label,glyph]=views[key];
    return `<button type="button" class="nav-link ${s.view===key?"selected":""}" data-action="nav" data-view="${key}" ${s.view===key?'aria-current="page"':""}>${icon(glyph)}<span>${label}</span>${key==="approvals"&&pending(s).length?`<b aria-hidden="true">${pending(s).length}</b>`:""}</button>`;
  }).join("")}</section>`).join("");
}

// Tabs keep long pages short: one section at a time, remembered per page.
export function tabs(s, id, list) {
  const current=s.tabs?.[id]&&list.some(t=>t[0]===s.tabs[id])?s.tabs[id]:list[0][0];
  return `<div class="tabs" role="tablist" aria-label="${esc(id)}">${list.map(([key,label,,count])=>`<button type="button" role="tab" aria-selected="${key===current}" data-action="tab" data-tabs="${esc(id)}" data-tab="${esc(key)}">${esc(label)}${count!=null?` <span class="kb-count">${num(count)}</span>`:""}</button>`).join("")}</div>${list.find(t=>t[0]===current)[2]}`;
}
function heading(title, subtitle, actions="") {
  return `<div class="page-heading"><div><h1>${esc(title)}</h1>${subtitle?`<p>${esc(subtitle)}</p>`:""}</div>${actions?`<div class="page-actions">${actions}</div>`:""}</div>`;
}
function panel(title, subtitle, body, actions="", css="") {
  return `<section class="panel ${css}"><header class="panel-head"><div><h2>${esc(title)}</h2>${subtitle?`<p>${esc(subtitle)}</p>`:""}</div>${actions}</header>${body}</section>`;
}
const go = (label, target, glyph="arrow", style="secondary") => button(label,"nav",glyph,style,`data-view="${target}"`);

function assets(items) {
  if (!items.length) return empty("No datasets in this view","Catalog entries appear when your workspace discovers authorized data.","catalog");
  return `<div class="table-wrap"><table aria-label="Datasets"><thead><tr><th scope="col">Dataset</th><th scope="col">Schema</th><th scope="col">Columns</th><th scope="col"><span class="sr-only">Details</span></th></tr></thead><tbody>${items.map(item=>`<tr><td><button class="asset-link" data-action="asset" data-tool="${esc(item.name)}"><i>${icon("table",17)}</i><span><strong>${esc(item.meta.source.split(".").at(-1))}</strong><small>${esc(item.meta.row_grain?word(item.meta.row_grain):item.meta.untrusted_catalog_description||"Synapse dataset")}</small></span></button></td><td><code>${esc(item.schema)}</code></td><td class="numeric">${item.query?.inputSchema?.properties?.columns?.items?.enum?.length ?? "—"}</td><td><button class="icon-btn subtle" aria-label="Describe ${esc(item.meta.source)}" data-action="asset" data-tool="${esc(item.name)}">${icon("diagonal",16)}</button></td></tr>`).join("")}</tbody></table></div>`;
}

function eventItems(s) {
  const items = [...(s.activity?.catalog?.events||[]),...(s.activity?.curator?.records||[])];
  return items.sort((a,b)=>(b.created_at||0)-(a.created_at||0));
}
function events(s, count) {
  const entries=eventItems(s).slice(0,count);
  if (!entries.length) return empty("You’re up to date","Catalog changes, drift, and Curator runs appear here.","activity");
  return `<div class="events">${entries.map(item=>{
    const d=recordData(item);
    const event=d.event_type||d.type||"Catalog updated";
    const glyph=event.includes("drift")?"activity":event.includes("curator")?"curator":event.includes("automation")?"jobs":"catalog";
    const names={"automation.digest":"Insight digest","automation.anomaly":"Anomaly check","model.drift":"Model drift detected","curator.published":"Curator proposal published","curator.rolled_back":"Curator proposal rolled back","curator.proposed":"Curator proposals ready"};
    const title=d.title||d.message||names[event]||word(event);
    const subject=d.object_id||d.dataset_id||d.model_id||d.changes?.map(row=>row.object_id).filter(Boolean).join(", ")||"";
    const digest=event==="automation.digest" ? [
      d.catalog_events!=null ? `${d.catalog_events} catalog events` : "",
      typeof d.latest_accuracy==="number" ? `${pct(d.latest_accuracy)} execution accuracy` : "",
    ].filter(Boolean).join(" · ") : "";
    return `<div class="event"><span class="event-icon ${glyph}">${icon(glyph,16)}</span><div><strong>${esc(title)}</strong>${subject||digest?`<p>${esc(subject||digest)}</p>`:""}</div><time>${esc(prettyDate(item.created_at||d.occurred_at))}</time></div>`;
  }).join("")}</div>`;
}

function reportItem(r) {
  const run=r.last_run||{};
  const state=r.status!=="active"?r.status:run.status==="ok"?(run.triggered?"alert":"ok"):run.status||"pending";
  const alert=r.alert?`Alert when ${esc(r.alert.column)} ${{gte:"≥",lte:"≤",gt:">",lt:"<"}[r.alert.op]} ${esc(fmt(r.alert.threshold))}`:"No alert";
  const observed=run.observed!=null?` · observed ${esc(fmt(run.observed))}`:"";
  return `<li class="report-item"><div><strong>${esc(r.question)}</strong><small>${esc(word(r.frequency))} · ${alert}${observed}${run.ran_at?` · last run ${esc(prettyDate(new Date(run.ran_at*1000).toISOString()))}`:""}${run.error_code?` · ${esc(word(run.error_code))}`:""}</small></div>${badge(state)}<button class="icon-btn subtle" aria-label="Remove scheduled report ${esc(r.question)}" data-action="unsubscribe" data-id="${esc(r.id)}">${icon("x",14)}</button></li>`;
}
export function overview(s) {
  const items=datasets(s);
  const entries=models(s);
  const counts=Object.entries(items.reduce((acc,row)=>(acc[row.schema]=(acc[row.schema]||0)+1,acc),{}));
  const dbonly=dbOnly(s);
  const withheld=Object.values(s.access?.withheld_personal_columns||{}).reduce((a,c)=>a+c.length,0);
  const metrics=dbonly?[
    ["Datasets",items.length,"catalog","Browse the catalog","catalog"],
    ["Conversations",(s.conversations||[]).length,"ask","Ask a question","ask"],
    ["Personal columns withheld",withheld,"approvals","What's protected","data"],
    ["Tools for AI assistants",s.tools.length,"integrations","Use from Claude or Cursor","integrations"],
  ]:[
    ["Datasets",items.length,"catalog","Catalog","catalog"],
    ["Registered models",entries.length,"models","Model registry","models"],
    ["Pending approvals",pending(s).length,"approvals","Approval queue","approvals"],
    ["Jobs recorded",s.jobs.length,"jobs","Job history","jobs"],
  ];
  const src=(s.sources?.sources||[]).find(x=>x.workspace===s.workspace?.id);
  const recent=(s.conversations||[]).slice(0,4);
  const glance=(src||recent.length)?`<div class="overview-grid glance">${src?panel(src.dataset?"This dataset":"This database",src.dataset?"Built by you from other databases; only you can see it until you share it.":"Read-only. Personal columns are withheld for everyone.",
      `<dl class="detail-list pad">${[["Tables shared",items.length],["Personal columns withheld",withheld],["Synapse MCP tools",s.tools.length],["Saved tools",(src.saved_tools||[]).length]].map(([k,v])=>`<div><dt>${k}</dt><dd>${num(v)}</dd></div>`).join("")}</dl><div class="button-row pad">${go("Ask about it","ask","ask","primary")}${go("Knowledge","knowledge","catalog","secondary")}${go("Merge or prepare for ML","datasets","table","secondary")}</div>`):""}${recent.length?panel("Pick up where you left off","Your recent conversations here.",
      `<ul class="recent-convs">${recent.map(c=>`<li><button type="button" class="link-row" data-action="open-conversation" data-thread="${esc(c.thread_id)}">${icon("ask",15)}<span>${esc(c.title)}</span><small>${num(c.questions||c.turns||0)} question${(c.questions||c.turns||0)===1?"":"s"}</small></button></li>`).join("")}</ul>`):""}</div>`:"";
  return heading("Workspace overview", "What this workspace holds, and where to go next.", button("Refresh","refresh","refresh"))
    + checklist(s)
    + `<section class="hero"><div class="hero-copy"><h2>Ask your data.</h2><p>Plain-language questions, answered from approved datasets with the SQL, sources and policy checks attached.</p></div><div class="hero-cta">${go("Start a query","ask","arrow","primary")}<small>Served through 2nd Brain Labs Synapse</small></div></section>`
    + `<div class="stats">${metrics.map(([title,value,glyph,link,target],idx)=>`<button class="stat" data-action="nav" data-view="${target}"><div class="stat-top"><span class="metric-icon tone-${idx}">${icon(glyph,17)}</span>${icon("diagonal",15)}</div><div class="stat-value">${idx===3&&!dbOnly&&!roles(s,"operator","auditor")?"—":num(value)}</div><div class="stat-label">${title}</div><small>${link}</small></button>`).join("")}</div>`
    + glance
    + `<div class="overview-grid">${panel("Available datasets","Review schemas and source metadata.",assets(items.slice(0,5)),go("View catalog","catalog","arrow","text-btn"))}<div class="side-panels">${s.subscriptions?.length?panel("Scheduled reports","Run as you, with your current access.",`<ul class="report-list">${s.subscriptions.map(reportItem).join("")}</ul>`):""}${s.pins?.length?panel("Pinned answers","Re-run under your current access.",`<ul class="pin-list">${s.pins.map(p=>`<li><button class="text-link" data-action="run-pin" data-question="${esc(p.question)}">${icon("refresh",14)} ${esc(p.question)}</button><button class="icon-btn subtle" aria-label="Unpin ${esc(p.question)}" data-action="unpin" data-question="${esc(p.question)}">${icon("x",14)}</button></li>`).join("")}</ul>`):""}${panel("Catalog by schema","Authorized datasets only.",counts.length?`<div class="schema-chart">${counts.map(([schema,n],i)=>`<div class="schema-row"><span class="schema-label"><i class="tone-${i%4}"></i>${esc(schema)}</span><strong>${n}</strong><div class="bar-track"><i class="tone-${i%4}" style="--fill:${n/Math.max(items.length,1)*100}%"></i></div></div>`).join("")}</div>`:empty("Catalog is empty","New assets will appear here.","catalog"))}${panel("Recent activity","Workspace changes and alerts.",events(s,4),go("Activity","activity","arrow","text-btn"))}</div></div>`;
}

function toolbar(id, placeholder, filters="") {
  return `<div class="toolbar"><label class="search-box">${icon("search",17)}<input id="${id}" type="search" placeholder="${placeholder}" aria-label="${placeholder}"></label>${filters}</div>`;
}
export function catalog(s) {
  const items=datasets(s);
  const schemas=[...new Set(items.map(x=>x.schema))];
  return heading("Data catalog","Browse authorized Synapse datasets, inspect schemas, and follow data lineage.",(s.tools.some(t=>t.name==="run_readonly_sql")?button("Run read-only SQL","tool","code","secondary",`data-tool="run_readonly_sql"`):"")+button("Refresh catalog","refresh","refresh"))
    + panel("Datasets",`${num(items.length)} in this workspace`,
      toolbar("asset-search","Search datasets",`<select id="schema-filter" aria-label="Filter by schema"><option value="">All schemas</option>${schemas.map(n=>`<option value="${esc(n)}">${esc(n)}</option>`).join("")}</select>`)+`<div id="asset-list">${assets(items)}</div>`)
    + panel("Business glossary","Approved definitions used by the planner.",s.glossary.length?dataTable(s.glossary.map(x=>({term:x.term,definition:x.definition,source:x.object_name})),"Glossary"):empty("No glossary entries","Curator proposals can add definitions for this workspace.","catalog"));
}
export function filterAssets(s, query, schema) {
  return assets(datasets(s).filter(x=>(!schema||x.schema===schema)&&`${x.meta.source} ${x.meta.untrusted_catalog_description||""}`.toLowerCase().includes(query.toLowerCase())));
}

export function modelView(s) {
  const items=models(s);
  return heading("Models","Inspect registered versions, score inputs, and run drift checks.",button("Refresh models","refresh","refresh"))
    + (items.length?`<div class="model-grid">${items.map(item=>{
      const drift=s.tools.find(t=>t.name.startsWith("check_drift_")&&toolMeta(t).model_id===item.meta.model_id);
      const modes=item.inputSchema.properties||{};
      return `<section class="panel model"><div class="model-top"><span class="metric-icon tone-1">${icon("models",25)}</span>${badge("registered")}</div><h2>${esc(word(item.meta.model_id))}</h2><p>${esc(item.description)}</p><dl><div><dt>Version</dt><dd><code>${esc(item.meta.model_version)}</code></dd></div><div><dt>Input modes</dt><dd>${modes.table_ref?"Inline and batch":"Inline rows"}</dd></div></dl><div class="button-row">${button("Run prediction","tool","bolt","primary",`data-tool="${esc(item.name)}"`)}${drift?button("Check drift","tool","activity","secondary",`data-tool="${esc(drift.name)}"`):""}</div></section>`;
    }).join("")}</div>`:empty("No models in this workspace","Connected databases answer questions without models. When your team registers a model (for example a churn or return-risk score), it appears here and you can score it from Ask Synapse.","models"));
}

export function jobs(s) {
  const actionable=s.tools.filter(t=>["submit_spark_job","run_pipeline","author_pipeline","write_back"].includes(t.name));
  const names={submit_spark_job:"Spark job",run_pipeline:"Run pipeline",author_pipeline:"Author pipeline",write_back:"Write back"};
  const rows=s.jobs.slice().reverse().map(r=>{
    const d=recordData(r); const id=d.job_id||r.id; 
    return `<tr><td>${esc(word(d.operation))}</td><td>${badge(d.status)}</td><td><code title="${esc(id)}">${esc(short(id))}</code></td><td>${esc(prettyDate(r.created_at))}</td><td>${button("Check status","job-status","refresh","text-btn",`data-job="${esc(id)}"`)}</td></tr>`;
  }).join("");
  return heading("Pipelines & jobs","Run approved workloads and track their execution and output.",button("Refresh","refresh","refresh"))
    + panel("Workload actions","The approval queue records decisions before execution.",actionable.length?`<div class="action-grid">${actionable.map(t=>`<button class="action-tile" data-action="tool" data-tool="${esc(t.name)}">${icon("jobs",22)}<strong>${names[t.name]}</strong><small>${esc(t.description)}</small>${icon("arrow",16)}</button>`).join("")}</div>`:empty("No workloads to run here","Jobs such as model retraining or drift checks appear when this workspace has them and your role is Operator. Read-only questions never need a job: use Ask Synapse.","jobs"))
    + panel("Job history","Jobs visible to your current workspace role.",rows?`<div class="table-wrap"><table aria-label="Job history"><thead><tr><th scope="col">Operation</th><th scope="col">Status</th><th scope="col">Job ID</th><th scope="col">Updated</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead><tbody>${rows}</tbody></table></div>`:empty("No jobs yet","When someone requests a job, it waits in Approvals for a reviewer. Once approved, it runs and its status and output appear here.","jobs"));
}

export function approvals(s) {
  const rows=s.approvals.map(a=>`<tr><td><strong>${esc(word(a.operation||a.action))}</strong><small class="cell-note">${esc(a.actor)} · ${esc(short(a.approval_id))}</small></td><td>${badge(a.status)}</td><td>${a.estimate?.cost_usd!==undefined?`$${esc(fmt(a.estimate.cost_usd))}`:"—"}${a.estimate?.seconds!==undefined?` <small>· ${esc(a.estimate.seconds)} s</small>`:""}</td><td>${esc(prettyDate(a.expires_at))}</td><td><div class="button-row">
    ${a.status==="pending"&&roles(s,"approver")?button("Review","inspect-approval","approvals","secondary",`data-id="${esc(a.approval_id)}"`):""}
    ${["approved","declined","pending"].includes(a.status)&&a.actor===s.session.actor?button("Open conversation","resume-approval","ask","text-btn",`data-id="${esc(a.approval_id)}"`):""}
  </div></td></tr>`).join("");
  return heading("Approvals","Review pending requests and track recorded decisions.",button("Refresh queue","refresh","refresh"))
    + panel("Approval queue",`${num(pending(s).length)} pending`,rows?`<div class="table-wrap"><table aria-label="Approval queue"><thead><tr><th scope="col">Request</th><th scope="col">Status</th><th scope="col">Estimate</th><th scope="col">Expires</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead><tbody>${rows}</tbody></table></div>`:empty("Nothing waiting for you","Anything that changes data or costs compute (retraining, scoring jobs, unlocking a table, releasing a column) lands here for a human decision before it runs.","approvals"));
}

function proposalRows(s) {
  if (!s.proposals.length) return empty("No proposals yet","Run Curator after submitting corrections, or stage a semantic pack.","curator");
  return `<div class="list-stack">${s.proposals.slice().reverse().map(item=>{
    const d=recordData(item);
    return `<div class="list-card"><div><span class="label">${esc(word(d.type||"proposal"))}</span><h3>${esc(word(d.key||d.title||"Proposal"))}</h3>${d.summary?`<p>${esc(d.summary)}</p>`:""}</div><div class="button-row">${badge(d.status)}${button("Details","inspect-proposal","diagonal","secondary",`data-id="${esc(item.id)}"`)}</div></div>`;
  }).join("")}</div>`;
}
function evaluationRows(s) {
  const rows=s.evaluations.slice().reverse().map(item=>{
    const d=recordData(item);
    return {stage:word(d.stage),accuracy:pct(d.accuracy),correct:d.correct,total:d.total,guard_mode:d.guard_mode,measured:prettyDate(d.measured_at||item.created_at)};
  });
  return rows.length?dataTable(rows,"Evaluation history"):empty("No evaluations yet","Candidate and rollback evaluations appear after a proposal is reviewed.","chart");
}
export function curator(s) {
  const names={proposals:"Proposals",evaluations:"Evaluation history",packs:"Semantic packs",automation:"Automation"};
  let content="";
  const tab=s.curatorTab;
  if (tab==="proposals") content=proposalRows(s);
  if (tab==="evaluations") content=evaluationRows(s);
  if (tab==="packs") content=`<div class="list-stack">${packNames.map(name=>`<div class="list-card"><div><span class="label">Semantic pack</span><h3>${name==="bfsi"?"Banking & financial services":"Retail analytics"}</h3><p>Download the pack or stage its definitions for review.</p></div><div class="button-row">${button("Download","pack-download","download","secondary",`data-name="${name}"`)}${button("Stage for review","pack-stage","plus","primary",`data-name="${name}"`)}</div></div>`).join("")}</div>`;
  if (tab==="automation") content=`<div class="list-stack">${[["digest","Insight digest","Summarize workspace activity and the latest recorded evaluation."],["anomaly","Anomaly check","Run configured warehouse rules and publish any findings to activity."]].map(([id,title,description])=>`<div class="list-card"><div><h3>${title}</h3><p>${description}</p></div>${button("Run now","schedule","bolt","secondary",`data-workflow="${id}"`)}</div>`).join("")}</div>`;
  return heading("Curator","Review semantic changes, check evaluation results, and manage workspace automation.",
      canCurate(s)?button("Run Curator","curator-run","bolt","primary"):"")
    + `<ol class="process" aria-label="How the Curator works"><li><b>Feedback</b><span>Answer marked wrong</span></li><li><b>Proposal</b><span>Definition, query or view</span></li><li><b>Test</b><span>Scored on the eval set</span></li><li><b>Review</b><span>Approve; auto-rollback</span></li></ol>`
    + (canCurate(s)?`<section class="panel"><div class="tabs in-panel" aria-label="Curator sections">${Object.entries(names).map(([id,label])=>`<button type="button" data-action="curator-tab" data-tab="${id}" aria-pressed="${id===tab}">${label}</button>`).join("")}</div>${content}</section>`:empty("Curator access required","This workspace role does not have review access.","approvals"));
}
const money=c=>c==null?"—":(c/100).toFixed(2);
const centsText=m=>m&&Object.keys(m).length?Object.entries(m).sort().map(([k,v])=>`${k} ${money(v)}`).join(", "):"no rows";
function rehearsalPanel(d) {
  const r=d.rehearsal;
  if(!r)return d.type==="view"&&d.status==="pending"?`<p class="rehearsal-note">Protected views are rehearsed privately against an independent oracle before a different reviewer can approve them.</p>`:"";
  const rows=(r.cases||[]).map(c=>({case:c.case_id+(c.control?" (control)":""),role:c.role,seed:c.seed,expected:centsText(c.expected_cents),observed:c.observed_cents?centsText(c.observed_cents):"—",result:c.correct?"pass":(c.reason||"fail")}));
  return `<div class="rehearsal"><p><strong>Rehearsal ${esc(r.status)}</strong> — ${r.passed_cases??0}/${r.total_cases??0} cases through ${esc(r.generator?.server||"the generated server")}; base ${esc(r.base_revision||"")}; suite ${esc((r.suite_sha256||"").slice(0,12))}</p>${d.blocked_reason?`<p class="blocked-reason">${esc(d.blocked_reason)}</p>`:""}${d.submitted_by?`<p><small>Staged by ${esc(d.submitted_by)}; a different reviewer must approve.</small></p>`:""}${rows.length?dataTable(rows,"Rehearsal cases"):""}</div>`;
}
export function proposalDetail(s, item) {
  const d=recordData(item);
  const view=d.type==="view",reviewable=d.status==="pending"&&!view||d.status==="ready_for_review";
  const canRehearse=view&&["pending","rehearsal_failed","stale","ready_for_review"].includes(d.status);
  return `<div class="dialog-info">${badge(d.status)}<p>${esc(d.summary||d.rationale||d.type||"Semantic proposal")}</p>${rehearsalPanel(d)}<pre>${esc(JSON.stringify(d.definition||d, null, 2))}</pre></div><div class="dialog-actions">
    ${canReview(s)&&canRehearse?button(d.status==="pending"?"Rehearse":"Rehearse again","proposal-rehearse","refresh","secondary",`data-id="${esc(item.id)}"`):""}
    ${canReview(s)&&(reviewable||canRehearse)?button("Reject","proposal-decision","x","secondary",`data-id="${esc(item.id)}" data-decision="reject"`):""}
    ${canReview(s)&&reviewable?button("Approve","proposal-decision","check","primary",`data-id="${esc(item.id)}" data-decision="approve"`):""}
    ${canReview(s)&&d.status==="published"?button("Roll back","proposal-decision","refresh","secondary",`data-id="${esc(item.id)}" data-decision="rollback"`):""}
  </div>`;
}
export function activityView(s) {
  const people=Object.fromEntries((s.members?.members||[]).map(m=>[m.id,m.email]));
  const who=id=>id===s.session.actor?"You":people[id]||(String(id||"").startsWith("svc-")||String(id||"").startsWith("dev-")?word(String(id).replace(/^(svc|dev)-/,""))+" (service)":id);
  const audit=roles(s,"auditor");
  const auditRows=s.audit.slice().reverse().map(row=>{
    const d=recordData(row); return {action:word(d.action||d.operation),actor:who(row.actor),outcome:d.outcome,correlation:row.correlation_id,time:prettyDate(row.created_at)};
  });
  return heading("Activity","Follow ingestion, model drift, Curator changes, and audit records.",button("Refresh","refresh","refresh"))
    + panel("Workspace activity","Catalog and automation events from your authorized workspace.",events(s,100))
    + (audit?panel("Audit trail","Actors, outcomes, and correlation identifiers.",
      auditRows.length?dataTable(auditRows,"Audit trail"):empty("No audit records yet","Every question, tool call and decision is recorded here with who did it and when. Ask a question to see your first record.","activity")):"");
}
function mcpConfig(client, token) {
  return JSON.stringify({mcpServers:{synapseiq:{command:client.command,args:client.args,
    env:{PYTHONPATH:client.pythonpath,SYNAPSEIQ_BACKEND_URL:client.backend_url,SYNAPSEIQ_TOKEN:token}}}},null,2);
}
// Personal access tokens + ready-to-paste MCP client config for the 2nd Brain Labs Synapse-generated server.
function aiTools(s) {
  const t=s.tokens||{tokens:[]},fresh=s.newToken;
  const live=t.tokens.filter(x=>!x.revoked&&x.expires_at*1000>Date.now());
  const setup=fresh?`<div class="token-reveal" role="region" aria-label="New access token"><p><b>Copy this token now.</b> It is shown once and stored only as a hash.</p><pre>${esc(fresh.token)}</pre>
    <h3>Claude Desktop, Cursor, Windsurf</h3><p class="muted">Add to the client's MCP settings file (<code>claude_desktop_config.json</code>, <code>.cursor/mcp.json</code>), then restart it.</p><pre aria-label="MCP client configuration">${esc(mcpConfig(fresh.client,fresh.token))}</pre>
    <h3>Claude Code</h3><pre>${esc(`claude mcp add synapseiq -e PYTHONPATH=${fresh.client.pythonpath} -e SYNAPSEIQ_BACKEND_URL=${fresh.client.backend_url} -e SYNAPSEIQ_TOKEN=${fresh.token} -- ${fresh.client.command} -m agent.synapse_stdio`)}</pre>
    <div class="button-row">${button("Copy configuration","copy-config","copy","primary")}${button("Done","dismiss-token","check","secondary")}</div></div>`:"";
  const rows=live.length?`<div class="table-wrap"><table aria-label="Access tokens"><thead><tr><th scope="col">Name</th><th scope="col">Ends with</th><th scope="col">Expires</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead><tbody>${live.map(x=>`<tr><td>${esc(x.name)}</td><td><code>…${esc(x.hint)}</code></td><td>${esc(prettyDate(x.expires_at*1000))}</td><td>${button("Revoke","revoke-token","x","text-btn",`data-id="${esc(x.id)}" aria-label="Revoke ${esc(x.name)}"`)}</td></tr>`).join("")}</tbody></table></div>`:"";
  return `<section class="panel ai-tools"><div class="panel-head"><div><h2>Use SynapseIQ in your AI tools</h2><p>Claude, Cursor and any MCP client get your governed tools through the 2nd Brain Labs Synapse-generated server, with your row scope and PII rules. Tokens are read-only: they can't approve or run jobs.</p></div></div>
    <div class="dialog-body">${setup||`<form id="token-form" class="token-form"><label>Token name<input name="name" required maxlength="60" placeholder="Claude Desktop on my laptop" value="Claude Desktop"></label><label>Expires in<select name="days"><option value="7">7 days</option><option value="30" selected>30 days</option><option value="90">90 days</option></select></label>${button("Create token","make-token","plus","primary",'type="submit"')}</form>`}${rows}</div></section>`;
}
// Connect a database from the browser, and share the workspace with teammates.
function connectForm(first) {
  return `<form id="source-form" class="source-form"><label>Name<input name="name" required minlength="2" maxlength="40" placeholder="Sales database" aria-label="Data source name"></label>
    <label class="wide">Connection URL<input name="url" required type="password" autocomplete="off" spellcheck="false" placeholder="postgresql://reader:password@db.example.com:5432/sales" aria-label="Connection URL"></label>
    <details class="wide"><summary>Advanced</summary><label>Schemas (optional, comma-separated)<input name="schemas" placeholder="public, sales" pattern="[A-Za-z0-9_, ]*"></label></details>
    <div class="wide button-row">${button(first?"Connect and start asking":"Connect database","connect-source","plus","primary",'type="submit"')}</div></form>
    <ul class="connect-notes"><li>${icon("check",14)} Ask whoever runs your database for a <b>read-only</b> PostgreSQL URL (Supabase, Neon, RDS, Cloud SQL and self-hosted all work).</li><li>${icon("check",14)} SynapseIQ only reads, inside read-only transactions. Columns that look personal (email, phone, names, addresses) are withheld automatically.</li><li>${icon("check",14)} The URL is encrypted and never shown again. You become the owner and can invite your team.</li></ul>`;
}
export function welcome(s) {
  return heading(`Welcome${s.session.name?`, ${s.session.name.split(" ")[0]}`:""}.`,"Connect a database to start asking questions in plain English. Or ask a teammate to invite you to theirs.")
    + panel("Connect your data","Takes about a minute.",`<div class="dialog-body">${connectForm(true)}</div>`,"","connect-panel");
}
function synapseCell(x,client={}) {
  const v=x.synapse;
  if(!v) return `<small class="muted">Not built</small>`;
  if(v.status==="building") return `<small>Synapse is building…</small>`;
  if(v.status!=="ready") return `<small class="warn-text">${esc(v.error||"Build unavailable")}</small>${button("Retry","rebuild-server","refresh","text-btn",`data-id="${esc(x.workspace)}"`)}`;
  const change=v.added?.length?` <span class="definition-chip">new: ${v.added.map(esc).join(", ")}</span>`:"";
  const config=JSON.stringify({mcpServers:{[`synapseiq-${x.workspace}`]:{command:client.command||"python",args:["-m","agent.synapse_stdio","--server",v.path],env:{PYTHONPATH:client.pythonpath||"",SYNAPSEIQ_BACKEND_URL:client.backend_url||"",SYNAPSEIQ_TOKEN:"<personal access token from Integrations>"}}}},null,1);
  return `<small title="${esc(v.command||"")}">${v.tools.length} tools: ${v.tools.map(t=>`<code>${esc(t)}</code>`).join(" ")}${change}<br>Built in ${v.seconds}s by Synapse CLI${v.rebuild?" (--discover)":""}</small><br>${button("Rebuild","rebuild-server","refresh","text-btn",`data-id="${esc(x.workspace)}" aria-label="Rebuild the Synapse server for ${esc(x.name)}"`)}${button("Copy MCP config","copy-text","copy","text-btn",`data-text="${esc(config)}"`)}`;
}
function sourceRows(s) {
  const list=s.sources?.sources||[];
  if(!list.length) return `<p class="muted pad">No databases connected yet.</p>`;
  return `<div class="table-wrap"><table aria-label="Connected databases"><thead><tr><th scope="col">Name</th><th scope="col">Database</th><th scope="col">Tables</th><th scope="col">Synapse MCP server</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead><tbody>${list.map(x=>`<tr><td><strong>${esc(x.name)}</strong>${x.writable?`<small class="warn-text">This login can write. A read-only login is safer.</small>`:""}</td><td><code>${esc(x.database)}</code></td><td class="numeric">${x.tables}</td><td>${synapseCell(x,s.sources?.client)}</td><td>${button("Disconnect","disconnect-source","x","text-btn",`data-id="${esc(x.workspace)}" aria-label="Disconnect ${esc(x.name)}"`)}</td></tr>`).join("")}</tbody></table></div>`;
}
function team(s) {
  if(!roles(s,"reviewer")) return panel("Team",`You're an analyst in ${labelWorkspace(s.workspace.id)}.`,`<p class="muted pad">Workspace owners invite people and choose who can approve changes.</p>`);
  const list=s.members?.members||[], link=`${location.origin}/`;
  return panel(`Team for ${labelWorkspace(s.workspace.id)}`,"Invite people by email. They get access as soon as they sign up with that address.",
    `<div class="dialog-body"><form id="invite-form" class="token-form"><label>Email<input name="email" type="email" required placeholder="colleague@company.com" aria-label="Invite email"></label><label>Role<select name="role" aria-label="Invite role"><option value="analyst">Analyst: ask and explore</option><option value="owner">Owner: also approve and invite</option></select></label>${button("Invite","invite","plus","primary",'type="submit"')}</form>
    <p class="muted">Send them this link to sign up: <code>${esc(link)}</code> ${button("Copy link","copy-link","copy","text-btn",`data-link="${esc(link)}"`)}</p>
    ${list.length?`<div class="table-wrap"><table aria-label="Members"><thead><tr><th scope="col">Email</th><th scope="col">Role</th><th scope="col">Added</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead><tbody>${list.map(m=>`<tr><td>${esc(m.email)}</td><td>${badge(m.role)}</td><td>${esc(prettyDate(m.added_at*1000))}</td><td>${m.id===s.session.actor?"You":button("Remove","remove-member","x","text-btn",`data-id="${esc(m.id)}" aria-label="Remove ${esc(m.email)}"`)}</td></tr>`).join("")}</tbody></table></div>`:""}</div>`);
}
function protectedPanel(s) {
  const a=s.access; if(!a||!a.roles) return "";
  const owner=roles(s,"reviewer"), requests=a.requests||[];
  const pending=new Set(requests.filter(r=>r.status==="pending").map(r=>`${r.table}.${r.column}`));
  const withheld=Object.entries(a.withheld_personal_columns||{}).flatMap(([t,cols])=>cols.map(c=>[t,c]));
  const rows=withheld.map(([t,c])=>`<tr><td><code>${esc(t)}</code></td><td><code>${esc(c)}</code></td><td>${pending.has(`${t}.${c}`)?`<span class="definition-chip">Requested</span>`:owner?`<small class="muted">Withheld</small>`:button("Request access","request-column","key","text-btn",`data-table="${esc(t)}" data-column="${esc(c)}"`)}</td></tr>`).join("");
  const asks=requests.filter(r=>r.status==="pending"&&owner&&!r.mine).map(r=>`<tr><td>${esc(r.email)}</td><td><code>${esc(r.table)}.${esc(r.column)}</code></td><td>${esc(r.reason)}</td><td>${button("Release","decide-request","check","text-btn",`data-id="${esc(r.id)}" data-decision="approved"`)}${button("Decline","decide-request","x","text-btn",`data-id="${esc(r.id)}" data-decision="declined"`)}</td></tr>`).join("");
  return panel("What's protected",owner?"You own this database. Personal columns are never returned to anyone, including you.":"You can ask questions and explore. Personal columns are never returned.",
    `<div class="table-wrap"><table aria-label="Withheld columns"><thead><tr><th scope="col">Table</th><th scope="col">Withheld column</th><th scope="col"><span class="sr-only">Actions</span></th></tr></thead><tbody>${rows||`<tr><td colspan="3" class="muted">No personal columns in this workspace.</td></tr>`}</tbody></table></div>`
    +(asks?`<h3 class="pad">Access requests</h3><div class="table-wrap"><table aria-label="Access requests"><thead><tr><th scope="col">From</th><th scope="col">Column</th><th scope="col">Reason</th><th scope="col"><span class="sr-only">Decision</span></th></tr></thead><tbody>${asks}</tbody></table></div>`:"")
    +`<p class="muted pad"><small>Names like email, phone and address are always withheld. Other matches (for example a <code>card</code> column on a task board) can be released by an owner; Synapse then rebuilds this workspace's MCP server.</small></p>`);
}
function synapseActivity(s) {
  const src=(s.sources?.sources||[]).find(x=>x.workspace===s.workspace?.id);
  if(!src) return `<section class="panel">${empty("No Synapse server for this workspace","Each database you connect gets its own server generated by the 2nd Brain Labs Synapse CLI. Builds and saved tools appear here.","integrations")}<div class="empty-actions">${button("Connect a database","tab","plus","primary",'data-tabs="data" data-tab="databases"')}</div></section>`;
  const when=t=>prettyDate(new Date(t*1000).toISOString());
  const rows=(src.synapse_activity||[]).map(a=>`<li><b>${a.status==="ready"?(a.rebuild?"Rebuilt with <code>--discover</code>":"Built"):"Build failed"}</b> · ${a.status==="ready"?`${a.tools} tools in ${a.seconds}s`:esc(a.error||"")}${a.added?.length?` · <span class="up">+ ${a.added.map(esc).join(", ")}</span>`:""}${a.removed?.length?` · <span class="down">− ${a.removed.map(esc).join(", ")}</span>`:""} <small class="muted">${esc(when(a.at))}</small></li>`).join("");
  const saved=(src.saved_tools||[]).map(t=>`<li><code>${esc(t.slug)}</code> ${esc(t.question)} ${roles(s,"reviewer")?button("Remove","remove-tool","x","text-btn",`data-slug="${esc(t.slug)}" aria-label="Remove saved tool ${esc(t.slug)}"`):""}</li>`).join("");
  return panel("Synapse activity",`What the 2nd Brain Labs Synapse CLI built for ${esc(src.name)}. Builds run locally (synapse build --local), so they don't appear on the 2nd Brain Labs dashboard; every question still goes through this generated server (see “Via 2nd Brain Labs Synapse” on each answer).`,
    `<div class="dialog-body"><ul class="activity-log">${rows||"<li class=\"muted\">No builds yet.</li>"}</ul>`
    +`<h3>Saved tools</h3>${saved?`<ul class="activity-log">${saved}</ul>`:`<p class="muted">On any answer, <b>Save as a tool</b> adds it to this server as a named tool for Claude or Cursor.</p>`}</div>`);
}
export function dataTeam(s) {
  const mine=(s.sources?.sources||[]);
  const here=mine.find(x=>x.workspace===s.workspace?.id);
  return heading("Data & team","Connect databases, see what's protected, share access, and see the tools Synapse built.")
    + tabs(s,"data",[
      ["databases","Databases",panel("Your databases","Each database is its own workspace. Only you see this list.",sourceRows(s))+panel("Connect a database","Paste a read-only PostgreSQL URL.",`<div class="dialog-body">${connectForm(false)}</div>`),mine.length],
      ["tools","Synapse server & saved tools",synapseActivity(s),here?(here.saved_tools||[]).length:null],
      ["protected","What's protected",protectedPanel(s)],
      ["team","Team",team(s)],
    ]);
}
// First-run checklist on the overview for workspace owners.
export function checklist(s) {
  if(!s.accountsMode||!roles(s,"reviewer")||s.checklistHidden) return "";
  const steps=[
    ["Connect your data",(s.sources?.sources||[]).length>0,"data","Connect a database"],
    ["Ask your first question",!!s.asked||(s.conversations||[]).length>0,"ask","Ask a question"],
    ["Invite a teammate",(s.members?.members||[]).some(m=>m.id!==s.session.actor),"data","Invite"],
    ["Use it from Claude or Cursor",(s.tokens?.tokens||[]).length>0,"integrations","Create a token"],
  ];
  const done=steps.filter(x=>x[1]).length;
  if(done===steps.length) return "";
  return `<section class="panel checklist" aria-label="Get started"><header class="panel-head"><div><h2>Get started</h2><p>${done} of ${steps.length} done</p></div>${button("Hide","hide-checklist","x","text-btn")}</header><ol>${steps.map(([label,ok,view,cta])=>`<li class="${ok?"done":""}"><span class="tick">${icon(ok?"check":"right",14)}</span><span>${label}</span>${ok?"":button(cta,"nav","arrow","text-btn",`data-view="${view}"`)}</li>`).join("")}</ol></section>`;
}
export function integrations(s) {
  const {teams,servicenow,powerbi}=s.session.integrations;
  const list=[
    ["teams","Microsoft Teams",teams,"Use the installed Teams bot to ask questions or review delegated actions.",teams?"Bot is ready in the connected tenant.":"The Teams bot requires tenant configuration."],
    ["powerbi","Power BI",powerbi,"Export a verified query result as a Power BI project directly from any tabular answer.",powerbi?"Hosted publishing is configured for the delivery service.":"Power BI project export is available. Hosted publishing requires configuration."],
    ["servicenow","ServiceNow",servicenow,"Reconcile a decision from the authoritative ServiceNow approval record.",servicenow?"Reviewers can submit a record ID.":"ServiceNow requires a configured approval table."],
  ];
  return heading("Integrations","Use SynapseIQ from your AI tools, and see which other channels are configured.")
    + aiTools(s)
    + `<div class="integration-stack">${list.map(([id,name,connected,description,detail])=>`<section class="panel link-card"><div class="integration-icon ${id}">${icon(id==="powerbi"?"chart":id==="teams"?"ask":"approvals",24)}</div><div><h2>${name}</h2><p>${description}</p><small>${detail}</small></div><div class="integration-actions">${badge(connected?"connected":"not configured")}${id==="powerbi"?go("Ask a question","ask","arrow","text-btn"):id==="servicenow"&&connected&&roles(s,"approver")?button("Reconcile decision","servicenow","refresh"):""}</div></section>`).join("")}</div>`;
}

export function approvalDetail(a) {
  return `<div class="dialog-info">${badge(a.status)}<dl class="detail-list"><div><dt>Requested by</dt><dd>${esc(a.actor)}</dd></div><div><dt>Approval ID</dt><dd><code>${esc(a.approval_id)}</code></dd></div><div><dt>Expires</dt><dd>${esc(prettyDate(a.expires_at))}</dd></div>${a.estimate?`<div><dt>Estimate</dt><dd>$${esc(fmt(a.estimate.cost_usd))} · ${esc(fmt(a.estimate.seconds))} s</dd></div>`:""}<div><dt>Datasets</dt><dd>${esc(a.dataset_ids?.join(", ")||"—")}</dd></div></dl></div><div class="dialog-actions">${button("Decline","queue-decision","x","secondary",`data-id="${esc(a.approval_id)}" data-decision="declined"`)}${button("Approve","queue-decision","check","primary",`data-id="${esc(a.approval_id)}" data-decision="approved"`)}</div>`;
}

// A verified query must be one read-only statement that reproduces the answer.
function singleSql(result) {
  const sql=result.sql_statements?.length?result.sql_statements:result.sql?[result.sql]:[];
  return sql.length===1&&/^\s*select\b/i.test(sql[0])?sql[0]:"";
}
function changePanel(change) {
  if (!change) return "";
  if (!change.changed) return `<p class="answer-change same">${icon("approvals",14)} Unchanged since you pinned it ${esc(prettyDate(change.since))}.</p>`;
  const rate=m=>/(?:^|_)(?:rate|probability)$/.test(m),show=(m,n)=>formatCell(m,n),signed=(m,n)=>(n>0?"+":"")+(rate(m)?`${(n*100).toFixed(1)} pts`:fmt(n));
  const rows=change.deltas.slice(0,6).map(d=>`<tr><td>${esc(d.key)}</td><td>${esc(word(d.measure))}</td><td class="numeric">${esc(show(d.measure,d.before))}</td><td class="numeric">${esc(show(d.measure,d.after))}</td><td class="numeric ${d.change>0?"up":"down"}">${esc(signed(d.measure,d.change))}</td></tr>`).join("");
  const rowsNote=[change.added.length?`New: ${change.added.slice(0,4).map(esc).join(", ")}`:"",change.removed.length?`No longer shown: ${change.removed.slice(0,4).map(esc).join(", ")}`:""].filter(Boolean).join(" · ");
  return `<section class="answer-change" aria-label="What changed since pinned"><h3>Changed since you pinned it ${esc(prettyDate(change.since))}</h3><ul>${change.reasons.map(x=>`<li data-kind="${esc(x.kind)}"><b>${esc({definition:"Definition",query:"Query",data:"Data",access:"Access"}[x.kind]||x.kind)}</b> ${esc(x.text)}</li>`).join("")}</ul>${rows?`<div class="table-wrap"><table aria-label="Changed values"><thead><tr><th scope="col">Row</th><th scope="col">Measure</th><th scope="col" class="numeric">Was</th><th scope="col" class="numeric">Now</th><th scope="col" class="numeric">Change</th></tr></thead><tbody>${rows}</tbody></table></div>`:""}${rowsNote?`<p class="muted">${rowsNote}</p>`:""}</section>`;
}
function trace(turn, result) {
  const sources=result.sources||[];
  const details=[
    ["Source run",result.source_run_id],["Refreshed",result.freshness?prettyDate(result.freshness):null],
    ["Estimated scan",result.estimate?.rows_scanned!=null?`${num(result.estimate.rows_scanned)} rows${result.estimate.full_scans?.length?` · full scan of ${result.estimate.full_scans.join(", ")}`:""}`:null],["Model version",result.model_version],["Job ID",result.job_id],["Output",result.output_ref],["Correlation",turn.correlation_id],
  ].filter(([,v])=>v);
  const sql=result.sql_statements?.length?result.sql_statements:result.sql?[result.sql]:[];
  const sourceRows=sources.map(x=>typeof x==="string"?{source:x}:{source:x.object_name||x.dataset_id,run:x.source_run_id,freshness:x.freshness?prettyDate(x.freshness):undefined});
  const releaseChip=turn.release?`<span class="definition-chip release-chip" title="Proposal ${esc(turn.release.proposal_id||"")} · rehearsal ${esc(turn.release.rehearsal_id||"")}">Reviewed release ${esc(turn.release.revision||"")}</span>`:"";
  const calls=(turn.transport_trace||[]).length;
  const transportChip=turn.transport==="synapse"&&calls?`<span class="definition-chip" title="${esc((turn.transport_trace||[]).map(t=>`${t.generated_tool}${t.target_tool?" → "+t.target_tool:""}: ${t.status}`).join("\n"))}">Via 2nd Brain Labs Synapse · ${calls} call${calls>1?"s":""}</span>`:"";
  const policy=result.policy;
  const policyChips=policy?[
    ...Object.entries(policy.row_scope||{}).map(([c,val])=>`<span class="definition-chip policy-chip" title="Your access is limited to these rows. Other rows were not read.">Only ${esc(word(c))} = ${esc(val)}</span>`),
    policy.withheld_columns?.length?`<span class="definition-chip" title="${esc(policy.withheld_columns.join("\n"))}">${policy.withheld_columns.length} personal column${policy.withheld_columns.length>1?"s":""} withheld</span>`:"",
    policy.limit_reached?`<span class="definition-chip policy-chip" title="More rows may exist. Narrow the question or export.">Capped at ${num(policy.row_limit)} rows</span>`:"",
  ].filter(Boolean):[];
  const policyRow=policy?`<div class="definitions-used" aria-label="Access applied"><small>Access applied</small>${policyChips.length?policyChips.join(""):`<span class="definition-chip">Full workspace access</span>`}</div>`:"";
  const understood=turn.interpreted?`<p class="understood">${icon("ask",14)} Understood as: <b>${esc(turn.interpreted)}</b></p>`:"";
  const rows=result.rows||[];
  const firstLabel=rows.length>1?Object.entries(rows[0]).find(([k,v])=>typeof v==="string"&&!/^\d{4}-/.test(v)&&!k.startsWith("_")):null;
  const follow=turn.status==="success"&&rows.length>1&&!turn.local?[
    rows.length>5?"Top 5":null, firstLabel?`Only ${firstLabel[1]}`:null, "By year instead","By month instead"].filter(q=>q&&!(turn.interpreted||turn.question||"").toLowerCase().includes(q.toLowerCase().replace(/ instead$/,"").replace(/^only /,"for "))):[];
  const followRow=follow.length?`<div class="followups" aria-label="Follow-up questions"><small>Follow up</small>${follow.map(q=>`<button type="button" class="chip" data-action="followup" data-question="${esc(q)}">${esc(q)}</button>`).join("")}</div>`:"";
  return `<div class="trace">${understood}${followRow}${policyRow}${releaseChip||transportChip?`<div class="definitions-used"><small>Served by</small>${releaseChip}${transportChip}</div>`:""}${turn.definitions_used?.length?`<div class="definitions-used"><small>Definitions used</small>${turn.definitions_used.map(d=>`<span class="definition-chip" title="${esc(d.definition)}">${esc(d.term)}${d.version?` <b>v${esc(d.version)}</b>`:""}</span>`).join("")}</div>`:""}${turn.sql_explanation?.length?`<p class="sql-explanation">${icon("ask",14)} ${turn.sql_explanation.map(esc).join(" ")}</p>`:""}${sql.length?`<details><summary>${icon("code",15)} SQL statements</summary><pre>${esc(sql.join("\n\n"))}</pre></details>`:""}${details.length||sources.length||result.lineage?`<details><summary>${icon("links",15)} Sources, lineage & audit</summary>${details.length?`<dl class="detail-list">${details.map(([k,v])=>`<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>`:""}${sources.length?dataTable(sourceRows,"Answer sources"):""}${result.lineage?`<pre>${esc(JSON.stringify(result.lineage,null,2))}</pre>`:""}</details>`:""}</div>`;
}
// Where one number came from: the measure, the tool and its source, the Synapse call, scope and policy.
function provenance(turn) {
  const r=turn.result||{}, args=turn.plan?.arguments||{};
  const metric=c=>(args.metrics||[]).find(m=>m.alias===c);
  const src=(r.sources||[]).map(x=>typeof x==="string"?x:x.object_name||x.dataset_id).filter(Boolean).join(", ");
  const call=(turn.transport_trace||[]).find(t=>t.generated_tool==="call");
  const scope=Object.entries(r.policy?.row_scope||{}).map(([k,v])=>`${k} = ${v}`).join(", ");
  return (c,row,i)=>{
    const m=metric(c), keys=Object.entries(row).filter(([k,v])=>k!==c&&typeof v!=="number").map(([k,v])=>`${k} = ${v}`).join(", ");
    return [`${word(c)}${m?`: ${m.op}${m.column?` of ${m.column}`:""}`:""}${keys?` where ${keys}`:""}`,
      `Row ${i+1} of ${(r.rows||[]).length} from ${turn.tool}${src?` over ${src}`:""}`,
      call?`Via Synapse ${call.generated_tool} → ${call.target_tool} (${call.status})`:"",
      scope?`Only rows where ${scope}`:"", r.source_run_id?`Source run ${r.source_run_id}`:"",
      turn.correlation_id?`Correlation ${turn.correlation_id}`:""].filter(Boolean).join("\n");
  };
}
export function resultBody(turn, style="table") {
  const r=turn.result||{};
  const rows=r.rows||r.predictions;
  if (Array.isArray(rows) && style==="text" && turn.status==="success") {
    return `<p class="answer-text narrative">${esc(narrate(turn))}</p><details class="as-table"><summary>${icon("table",15)} Show the table${rows.length>1?" and chart":""} (${num(rows.length)} row${rows.length===1?"":"s"})</summary>${resultBody(turn,"table")}</details>`;
  }
  if (Array.isArray(rows)) {
    return (chartFor(rows)||"")+dataTable(rows,"Query results",turn.tool?provenance(turn):null,`origin-${esc(turn.question_id||"x")}`)
      +(turn.tool&&rows.some(r=>Object.values(r).some(v=>typeof v==="number"))?`<p id="origin-${esc(turn.question_id||"x")}" class="${turn._origin?"origin-box":"muted"} inset" aria-live="polite">${turn._origin?esc(turn._origin):"<small>Hover or focus a number to see where it came from.</small>"}</p>`:"");
  }
  const columns=r.columns||r.dataset?.columns;
  if (Array.isArray(columns)) return dataTable(columns.map(c=>typeof c==="string"?{column:c}:{column:c.name,type:c.type||c.data_type,description:c.description}),"Dataset schema");
  if (r.job_id||r.status||r.psi||r.pipeline||r.drift_detected!==undefined) {
    return `<dl class="detail-list">${Object.entries(r).filter(([key])=>["status","job_id","operation","drift_detected","drift_score","psi","output_ref","pipeline","source_run_id","failure_code"].includes(key)).map(([k,v])=>`<div><dt>${esc(word(k))}</dt><dd>${esc(fmt(v))}</dd></div>`).join("")}</dl>`;
  }
  return `<p class="answer-text">${esc(turn.answer||word(turn.status))}</p>`;
}
// One place for what this workspace knows: tables, definitions, verified queries, saved tools, protections.
export function knowledgeHtml(k, s) {
  if(!k) return '<div class="loading">Gathering what this workspace knows…</div>';
  const items=datasets(s);
  const withheld=Object.entries(k.access?.withheld_personal_columns||{});
  const section=(title,count,body,hint)=>`<section class="kb-section"><h3>${esc(title)} <span class="kb-count">${num(count)}</span></h3>${count?body:`<p class="muted">${hint}</p>`}</section>`;
  return `<div class="kb">${k.access?.summary?`<p class="kb-summary">${esc(k.access.summary)}</p>`:""}`
    + section("Tables",items.length,`<ul class="kb-chips">${items.map(d=>`<li><button data-action="choose" data-question="Describe ${esc(d.meta.source)}" title="${esc(d.description||"")}"><code>${esc(d.meta.source)}</code></button></li>`).join("")}</ul>`,"No tables are shared with you yet.")
    + section("Business definitions",(k.glossary||[]).length,`<dl class="kb-defs">${(k.glossary||[]).slice(0,30).map(g=>`<div><dt>${esc(g.term)}</dt><dd>${esc(g.definition||"")}${g.object_name?` <code>${esc(g.object_name)}</code>`:""}</dd></div>`).join("")}</dl>`,"No approved definitions yet. Correct an answer or stage a semantic pack and a reviewer can approve one.")
    + section("Verified queries",(k.examples||[]).length,`<ul class="kb-list">${(k.examples||[]).slice(0,20).map(e=>`<li><button class="link-btn" data-action="choose" data-question="${esc(e.question)}">${esc(e.question)}</button> <small class="muted">${esc((e.tables||[]).join(", "))}</small></li>`).join("")}</ul>`,"None yet. On any good answer choose More → Save as verified query; once approved, the planner reuses it.")
    + section("Saved tools",(k.saved||[]).length,`<ul class="kb-list">${(k.saved||[]).map(t=>`<li><code>${esc(t.slug)}</code> <span class="muted">${esc(t.question||"")}</span></li>`).join("")}</ul>`,"None yet. Save as a tool on an answer adds it to this database's MCP server.")
    + section("Personal data withheld",withheld.reduce((a,[,c])=>a+c.length,0),`<ul class="kb-list">${withheld.map(([t,c])=>`<li><code>${esc(t)}</code>: ${c.map(esc).join(", ")}</li>`).join("")}</ul>`,"No personal columns detected.")
    + (k.access?.needs_approval?.length?section("Needs a human approval",k.access.needs_approval.length,`<p>${k.access.needs_approval.map(x=>`<span class="definition-chip">${esc(word(x))}</span>`).join(" ")}</p>`,""):"")
    + `</div>`;
}
// Datasets: plan / built / prepare cards (used in chat and on the Datasets page) ------------------------------------
export function datasetPlanHtml(entry) {
  const {spec,preview,planner}=entry.data, p=preview.plan;
  const joins=(preview.joins||[]).map(j=>`<li>${j.matched===j.total?icon("check",14):"⚠"} <b>${num(j.matched)} of ${num(j.total)}</b> rows of ${esc(j.left)} found a match in ${esc(j.right)} <small class="muted">(${esc(j.on)})</small></li>${j.repeated_keys?`<li class="form-error">⚠ ${num(j.repeated_keys)} key value${j.repeated_keys>1?"s":""} repeat in ${esc(j.right)} (up to ${num(j.max_repeat)} rows each), so matching rows are repeated. Summarise that table per key, or filter it (for example one year), to keep one row each.</li>`:""}`).join("");
  return `<p>${esc(p.combine==="union"?"Stack":"Combine")} ${p.inputs.length} input${p.inputs.length===1?"":"s"} into a new dataset. Your databases stay untouched: SynapseIQ only reads them, and personal columns are never copied.</p>
    <div class="dataset-name" data-entry="${esc(entry.id)}"><label>Dataset name <input name="name" value="${esc(p.name)}" maxlength="40" required></label></div>
    <ol class="ds-steps">${p.inputs.map(i=>`<li><b>${esc(i.source)}</b> <span class="muted">as ${esc(i.alias)}</span><br><small>${esc(i.detail)}</small></li>`).join("")}</ol>
    <p><b>Columns</b> ${[p.key.type==="surrogate"?`<span class="definition-chip">${esc(p.key.name)} · new primary key</span>`:""].concat(p.columns.map(c=>`<span class="definition-chip">${esc(c)}${p.key.type==="natural"&&p.key.columns.includes(c)?" · primary key":""}</span>`)).join(" ")}</p>
    ${preview.key_switch?`<p class="key-switch">${icon("check",14)} Matched on <code>${esc(preview.key_switch.to)}</code> instead of <code>${esc(preview.key_switch.from)}</code>: ${num(preview.key_switch.after)} of ${num(preview.key_switch.total)} rows match, not ${num(preview.key_switch.before)}.</p>`:""}
    ${joins?`<ul class="kb-list ds-joins">${joins}</ul>${(preview.joins||[]).some(j=>j.matched<j.total)?'<p class="muted">Rows without a match are kept with empty values (it\'s a left join). Preparing the dataset for ML fills them and flags them.</p>':""}`:""}
    ${preview.key_issue?`<p class="form-error">${esc(preview.key_issue)}</p>`:""}
    <p class="muted">${num(preview.row_count)} rows${preview.sampled?" (estimated from the first 50,000 rows of each input)":""}. First rows:</p>
    ${preview.rows.length?dataTable(preview.rows,"Dataset preview"):"<p>No rows: check the join keys and filters.</p>"}
    <details class="as-table"><summary>${icon("code",14)} ${planner==="builder"?"The plan you built (checked by the server, which writes the SQL)":`The plan ${planner==="llm"?"the model":"keyword rules"} wrote (checked by the server; no SQL from the model)`}</summary><pre class="spec">${esc(JSON.stringify(spec,null,2))}</pre></details>
    <div class="button-row">${button("Create dataset","dataset-create","plus","primary",`data-entry="${esc(entry.id)}"`)}${button("Cancel","cmd-cancel","x","secondary",`data-entry="${esc(entry.id)}"`)}</div>`;
}
export function datasetBuiltHtml(made){
  const d=made.dataset||{};
  return `<p><b>${esc(made.name)}</b> is ready: ${num(d.rows)} rows in <code>${esc(d.schema)}.${esc(d.table)}</code>, owned by you. 2nd Brain Labs Synapse is building its own MCP server now, so it's queryable here and from Claude or Cursor in a few seconds.</p>
    <div class="button-row">${button("Open and ask about it","dataset-open","ask","primary",`data-workspace="${esc(made.workspace)}"`)}${button("Prepare for ML","dataset-prepare","bolt","secondary",`data-workspace="${esc(made.workspace)}"`)}${button("Download CSV","table-csv","download","secondary",`data-workspace="${esc(made.workspace)}" data-table="${esc(d.schema)}.${esc(d.table)}"`)}</div>`;
}
export function prepPlanHtml(entry){
  const {profile,recipe,options}=entry.data;
  const label={keep_key:"Key",target:"Target",drop:"Drop",numeric:"Number",category:"Category",boolean:"Yes/no",date:"Date"};
  return `<p>${num(profile.rows)} rows in <code>${esc(profile.table)}</code>.${recipe.target?` Predicting <b>${esc(recipe.target)}</b>.`:options?.asked?``:` No target set: say “predicting &lt;column&gt;” to keep one aside.`}${options?.exclude?.length?` Leaving out ${options.exclude.map(esc).join(", ")}.`:""} Nothing changes until you apply it; the original table stays as it is.</p>
    ${options?.asked&&!recipe.target?`<p class="form-error">There's no column called “${esc(options.asked)}”. Which one should the model predict?</p><div class="follow-ups">${profile.columns.filter(c=>["smallint","integer","bigint","numeric","real","double precision","boolean"].includes(c.type)&&!c.primary_key&&!/_id$/.test(c.name)).map(c=>`<button data-action="choose" data-question="prepare this dataset for ML predicting ${esc(c.name.replace(/_/g," "))}">${esc(c.name)}</button>`).join("")}</div>`:""}
    ${!recipe.target&&!options?.asked?`<div class="followups prep-targets"><small>What should the model predict? (optional)</small>${profile.columns.filter(c=>!c.primary_key&&!/_id$/.test(c.name)&&c.missing<0.5*profile.rows&&(["smallint","integer","bigint","numeric","real","double precision","boolean"].includes(c.type)||(c.distinct>1&&c.distinct<=20))).slice(0,8).map(c=>`<button type="button" class="chip" data-action="choose" data-question="prepare this dataset for ML predicting ${esc(c.name.replace(/_/g," "))}">${esc(c.name)}</button>`).join("")}</div>`:""}
    <div class="table-wrap"><table aria-label="Preparation plan"><thead><tr><th>Column</th><th>Treatment</th><th>Why</th></tr></thead><tbody>${recipe.columns.map(c=>`<tr><td><code>${esc(c.name)}</code></td><td>${badge(label[c.action]||c.action)}</td><td>${esc(c.why)}</td></tr>`).join("")}</tbody></table></div>
    <ul class="kb-list">${recipe.steps.map(x=>`<li>${esc(x)}</li>`).join("")}</ul>
    <div class="button-row">${button(`Create ${profile.table.split(".").pop()}_ml`,"prep-apply","bolt","primary",`data-entry="${esc(entry.id)}"`)}${button("Cancel","cmd-cancel","x","secondary",`data-entry="${esc(entry.id)}"`)}</div>`;
}
export function prepDoneHtml(out, workspace){
  return `<p>Wrote <code>${esc(out.table)}</code>: ${num(out.rows_after)} rows (${num(out.rows_before)} before de-duplication), <b>${num(out.features.length)}</b> features, split ${num(out.train)} train / ${num(out.test)} test. Synapse rebuilt the MCP server, so the new table is a tool too.</p>
    ${out.dropped.length?`<p class="muted">Left out: ${out.dropped.map(d=>`${esc(d.name)} (${esc(d.why.replace(/\.$/,""))})`).join("; ")}.</p>`:""}
    <details class="as-table"><summary>${icon("table",14)} Feature columns</summary><p>${out.features.map(f=>`<span class="definition-chip">${esc(f)}</span>`).join(" ")}</p></details>
    <div class="button-row">${button("Download ML-ready CSV","table-csv","download","primary",`data-workspace="${esc(workspace)}" data-table="${esc(out.table)}"`)}${button("Download recipe (Python)","recipe-download","code","secondary",`data-workspace="${esc(workspace)}" data-table="${esc(out.table)}"`)}${button("Open and ask about it","dataset-open","ask","secondary",`data-workspace="${esc(workspace)}"`)}</div>`;
}
// Visual merge builder: pick tables -> columns -> how to combine -> preview -> what next.
export function builderHtml(s){
  const b=s.builder||{step:1,picks:[]}, src=s.datasets?.sources||[];
  const steps=["Pick tables","Pick columns","How to combine","Preview & create"];
  const head=`<ol class="stepper">${steps.map((t,i)=>`<li class="${b.step===i+1?"current":b.step>i+1?"done":""}">${i+1}. ${esc(t)}</li>`).join("")}</ol>`;
  const key=p=>`${p.workspace}|${p.table}`;
  const nav=(back,next,label="Next")=>`<div class="button-row builder-nav">${back?button("Back","b-step","arrow","secondary",`data-step="${b.step-1}"`):""}${next?button(label,"b-step","arrow","primary",`data-step="${b.step+1}" ${next===true?"":"disabled"}`):""}</div>`;
  if(!src.length) return empty("No databases to combine yet","Connect a database or upload a CSV, then come back to merge tables.","catalog")+`<div class="empty-actions">${button("Connect a database","nav","plus","primary",'data-view="data"')}</div>`;
  if(b.step===1){
    const done=s.builderDone?`<div class="builder-done"><h3>${icon("check",16)} ${esc(s.builderDone.name)} is ready. What next?</h3>${datasetBuiltHtml(s.builderDone)}</div>`:"";
    const groups=[...new Set(src.map(x=>x.workspace))];
    return done+head+`<p class="muted">Choose 1–5 tables from databases you own. Pick two or more to merge them.</p><div class="pick-grid">${groups.map(ws=>{const rows=src.filter(x=>x.workspace===ws);return `<fieldset class="pick-db"><legend>${icon("catalog",15)} ${esc(rows[0].label)}</legend>${rows.map(x=>{const on=b.picks.some(p=>key(p)===key(x));return `<label class="pick${on?" on":""}"><input type="checkbox" data-action="b-pick" data-ws="${esc(x.workspace)}" data-table="${esc(x.table)}" ${on?"checked":""} ${!on&&b.picks.length>=5?"disabled":""}><span><code>${esc(x.table)}</code><small>${num(x.columns.length)} columns${x.withheld.length?` · ${num(x.withheld.length)} withheld`:""}</small></span></label>`;}).join("")}</fieldset>`;}).join("")}</div>`+nav(false,b.picks.length?true:"off");
  }
  if(b.step===2){
    return head+`<p class="muted">Keep the columns you need. For a table with many rows per key (orders, invoices), summarise it per key so the result keeps one row per entity.</p>`+b.picks.map((p,i)=>{const meta=src.find(x=>key(x)===key(p))||{columns:[]};const nums=meta.columns.filter(c=>["integer","bigint","smallint","numeric","real","double precision"].includes(c.type));return `<section class="pick-cols"><h3>${esc(meta.label)} · <code>${esc(p.table)}</code> <small class="muted">as ${esc(p.alias)}</small></h3>
      <label class="agg-toggle"><input type="checkbox" data-b="agg" data-i="${i}" ${p.agg?"checked":""}> Summarise per key instead of copying rows</label>
      ${p.agg?`<div class="agg-row"><label>One row per<select data-b="agg_by" data-i="${i}">${meta.columns.map(c=>`<option ${p.agg.by===c.name?"selected":""}>${esc(c.name)}</option>`).join("")}</select></label><label>Calculate<select data-b="agg_op" data-i="${i}">${["sum","count","avg","min","max","count_distinct"].map(o=>`<option value="${o}" ${p.agg.op===o?"selected":""}>${o.replace("_"," ")}</option>`).join("")}</select></label><label>of<select data-b="agg_col" data-i="${i}">${(p.agg.op==="count"?[{name:""}]:[]).concat(p.agg.op==="count_distinct"?meta.columns:nums).map(c=>`<option value="${esc(c.name)}" ${p.agg.col===c.name?"selected":""}>${esc(c.name||"rows")}</option>`).join("")}</select></label><label>Name it<input data-b="agg_as" data-i="${i}" value="${esc(p.agg.as||"")}" maxlength="60"></label></div>`
      :`<div class="col-chips">${meta.columns.map(c=>`<label class="chip-check"><input type="checkbox" data-b="col" data-i="${i}" value="${esc(c.name)}" ${p.columns.includes(c.name)?"checked":""}> ${esc(c.name)} <small>${esc(c.type.split(" ")[0])}</small></label>`).join("")}${meta.withheld.length?`<span class="muted small">Withheld, never copied: ${meta.withheld.map(esc).join(", ")}</span>`:""}</div>`}</section>`;}).join("")+nav(true,b.picks.every(p=>p.agg||p.columns.length)?true:"off");
  }
  const out=p=>p.agg?[p.agg.by,p.agg.as||`${p.agg.op}_${p.agg.col||"rows"}`]:p.columns;
  if(b.step===3){
    const multi=b.picks.length>1;
    return head+(multi?`<div class="segmented big" role="radiogroup" aria-label="Combine">${[["join","Join side by side (match rows on a key)"],["union","Stack rows (same kind of table)"]].map(([v,l])=>`<button type="button" role="radio" aria-checked="${b.combine===v}" data-action="b-set" data-k="combine" data-v="${v}">${l}</button>`).join("")}</div>`:`<p class="muted">One table: it's copied into a new dataset you own, ready to export or prepare for ML.</p>`)
      +(multi&&b.combine==="join"?b.picks.slice(1).map((p,j)=>{const i=j+1;const left=b.picks.slice(0,i).flatMap(q=>out(q).map(c=>`${q.alias}.${c}`));const right=out(p);const jn=p.join||{};return `<div class="join-row"><b>${esc(p.alias)}</b><select data-b="how" data-i="${i}">${[["left","keep all rows of the first table"],["inner","only rows that match"],["full","all rows of both"]].map(([v,l])=>`<option value="${v}" ${jn.how===v?"selected":""}>${l}</option>`).join("")}</select> where <select data-b="left" data-i="${i}">${left.map(c=>`<option ${jn.left===c?"selected":""}>${esc(c)}</option>`).join("")}</select> = <select data-b="right" data-i="${i}">${right.map(c=>`<option ${jn.right===c?"selected":""}>${esc(c)}</option>`).join("")}</select></div>`;}).join(""):"")
      +(multi&&b.combine==="union"?`<p class="muted">Columns with the same name are stacked; a <code>source</code> column says where each row came from.</p>`:"")
      +`<fieldset class="key-choice"><legend>Primary key</legend><label><input type="radio" name="bkey" data-b="key" value="surrogate" ${b.key!=="natural"?"checked":""}> A new id column (1, 2, 3…)</label><label><input type="radio" name="bkey" data-b="key" value="natural" ${b.key==="natural"?"checked":""}> An existing column <select data-b="key_col">${b.picks.flatMap(out).map(c=>`<option ${b.key_col===c?"selected":""}>${esc(c)}</option>`).join("")}</select></label></fieldset>`
      +nav(true,true,"Preview");
  }
  return head+`<div class="builder-name">${button("Refresh preview","b-preview","refresh","secondary")}</div><div id="builder-preview">${b.preview?b.previewHtml:b.error?`<p class="form-error">${esc(b.error)}</p>`:'<p class="muted">Building the preview…</p>'}</div>`+nav(true,false);
}
export function datasetsView(s){
  const list=s.datasets?.datasets||[];
  const rows=list.map(d=>`<tr><td><b>${esc(d.name)}</b><br><small class="muted">${esc(d.kind==="csv"?"Uploaded CSV":(d.plan?.inputs||[]).map(i=>i.source).join(" + "))}</small></td><td>${num(d.rows)}</td><td>${(d.prepared||[]).map(p=>`<code>${esc(p.table.split(".").pop())}</code> <small class="muted">${num(p.features)} features</small>`).join("<br>")||'<span class="muted">–</span>'}</td><td>${esc(prettyDate((d.created_at||0)*1000))}</td><td class="row-actions">${button("Ask","dataset-open","ask","text-btn",`data-workspace="${esc(d.workspace)}"`)}${button("Prepare for ML","dataset-prepare","bolt","text-btn",`data-workspace="${esc(d.workspace)}"`)}${button("CSV","table-csv","download","text-btn",`data-workspace="${esc(d.workspace)}" data-table="${esc(d.schema)}.${esc(d.table)}"`)}${button("Delete","dataset-delete","x","text-btn danger",`data-workspace="${esc(d.workspace)}" data-name="${esc(d.name)}"`)}</td></tr>`).join("");
  const disabled=s.datasets&&!s.datasets.enabled;
  return heading("Datasets","Combine databases you own, upload spreadsheets, and prepare data for machine learning. Sources are only read; every dataset becomes its own workspace with a Synapse MCP server.")
    + (disabled?`<section class="panel"><p class="pad">Datasets need a database SynapseIQ can write to. Start the app with <code>make app</code> (it sets <code>SYNAPSEIQ_DERIVED_URL</code>).</p></section>`:"")
    + tabs(s,"datasets",[
      ["build","Merge tables",`<section class="panel pad builder" id="builder">${builderHtml(s)}</section>`],
      ["describe","Describe in words",panel("Describe the dataset","Plain English; you'll see the plan and the first rows before anything is created.",
        `<form id="dataset-form" class="dialog-form pad"><label>What should it contain?<textarea name="request" rows="2" maxlength="2000" required placeholder="Combine customer from Chinook with total invoice amount per customer and population from World Bank, called Customer 360"></textarea></label><div class="dialog-actions"><button class="btn primary">Plan it</button></div></form><div id="dataset-draft">${s.datasetDraft?(s.datasetDraft.local?.html||""):""}</div>`)],
      ["csv","Upload CSV",panel("Upload a CSV","A spreadsheet becomes a dataset: columns named and typed, a primary key added, personal columns withheld.",
        `${s.csvDone?`<div class="builder-done pad"><h3>${icon("check",16)} ${esc(s.csvDone.name)} is ready. What next?</h3>${datasetBuiltHtml(s.csvDone)}</div>`:""}<form id="csv-form" class="dialog-form pad inline-form"><label>File<input name="file" type="file" accept=".csv,text/csv" required></label><label>Dataset name<input name="name" maxlength="40" required placeholder="Regions"></label><label>Key column (optional)<input name="key" maxlength="60" placeholder="new id column"></label><div class="dialog-actions"><button class="btn primary">Upload</button></div></form>`)],
      ["mine","Your datasets",panel("Your datasets","Export as CSV, prepare for ML, ask about it, or delete.",list.length?`<div class="table-wrap"><table aria-label="Your datasets"><thead><tr><th>Dataset</th><th>Rows</th><th>Prepared for ML</th><th>Created</th><th><span class="sr-only">Actions</span></th></tr></thead><tbody>${rows}</tbody></table></div>`:empty("No datasets yet","Merge tables or upload a CSV to make one.","table")),list.length],
    ]);
}
export function guideView(s) {
  const items=[
    ["ask","Ask Synapse","Everyone","Ask questions in plain English. Each answer is a sentence or a table, with the SQL and sources. You can export it, pin it, schedule it, or save it as a tool. Past conversations are on the left; type help to run the dashboard from the chat."],
    ["catalog","Data catalog","Everyone","Every table you're allowed to read, its columns and where it came from. Run read-only SQL if your role allows."],
    ["knowledge","Knowledge","Everyone","What this workspace knows in one place: tables, approved definitions, verified queries, saved tools and protected columns. The planner uses the same definitions."],
    ["datasets","Datasets","Owners","Merge tables from databases you own (join or stack), upload a CSV, then export it as CSV or prepare it for machine learning. Your databases are only read."],
    ["models","Models","Analysts, operators","Registered ML models: score inputs and check drift. Connected databases don't need models to answer questions."],
    ["jobs","Pipelines & jobs","Operators","Jobs such as retraining. They run only after a human approves them."],
    ["approvals","Approvals","Approvers, owners","Anything that changes data or costs compute waits here for a person to decide: jobs, unlocking a table, releasing a column."],
    ["curator","Curator","Reviewers","Makes answers better over time. When someone marks an answer wrong (and opted in), the Curator proposes a fix: a definition, a verified query or a view. It tests the fix against the evaluation set, a reviewer approves it, and it rolls back automatically if accuracy drops."],
    ["activity","Activity","Auditors, owners","Catalog changes and the audit trail: who asked or did what, when, with which outcome."],
    ["evaluation","Evaluation","Everyone","Measured accuracy, safety and the real-world checks, from the result files."],
    ["data","Data & team","Owners","Connect databases, see what's withheld, invite people, and see the Synapse MCP server and saved tools for each database."],
    ["integrations","Integrations","Everyone","Tokens and the ready-made MCP configuration for Claude, Cursor and other assistants; Teams, Power BI, ServiceNow."],
  ];
  return heading("How SynapseIQ works","What each page is for and who uses it. Everything here can also be done from the chat: type help.")
    + `<section class="panel"><div class="guide-grid">${items.map(([view,title,who,text])=>`<article class="guide-card"><header><h3>${icon(views[view]?.[1]||"info",16)} ${esc(title)}</h3><small>${esc(who)}</small></header><p>${esc(text)}</p>${button("Open","nav","arrow","text-btn",`data-view="${view}"`)}</article>`).join("")}</div></section>`
    + panel("How a question becomes an answer","",`<ol class="guide-flow"><li><b>You ask</b> in the chat, or an AI assistant calls a tool.</li><li><b>The planner</b> picks a governed tool: rules first, then the free-tier model if needed.</li><li><b>2nd Brain Labs Synapse</b>: the call goes through the MCP server Synapse generated for this database.</li><li><b>The backend checks policy</b>: your role, row scope, withheld columns, row and cost limits, read-only SQL.</li><li><b>The answer</b> comes back with SQL, sources and an audit record. If something would change data, it waits in Approvals.</li></ol>`);
}
export function knowledgeView(s) {
  return heading("Knowledge","Everything this workspace knows, in one place. The planner uses the same definitions and verified queries.",button("Ask about it","nav","ask","primary",'data-view="ask"')+button("Refresh","refresh","refresh"))
    + `<section class="panel">${knowledgeHtml(s.knowledge,s)}</section>`;
}
export function commandsHtml() {
  return `<p>Type any of these, or just ask a question about your data.</p>${COMMANDS.map(([group,list])=>`<h3 class="cmd-group">${esc(group)}</h3><div class="follow-ups cmd-chips">${list.map(([c,d])=>`<button data-action="${c.includes("@")?"suggest":"choose"}" data-question="${esc(c)}" title="${esc(d)}">${esc(c)}</button>`).join("")}</div>`).join("")}`;
}
function localTurn(entry){
  return `<div class="turn"><div class="user-line"><p>${esc(entry.question)}</p></div><article class="answer local-answer"><div class="answer-head"><img src="/workspace/assets/mark.svg" alt=""><div><strong>SynapseIQ</strong><small>Workspace command</small></div>${entry.local.tone?badge(entry.local.tone):""}</div>${entry.local.title?`<h3 class="local-title">${esc(entry.local.title)}</h3>`:""}${entry.local.html}</article></div>`;
}
function chatTurn(entry, s) {
  if (entry.local) return localTurn(entry);
  const turn=entry.turn;
  const question=entry.question?.startsWith("/tool ")?`Run ${word(turn?.tool||entry.question.split(" ")[1])}`:entry.question;
  if (!turn) return `<div class="turn"><div class="user-line"><p>${esc(question)}</p></div><div class="answer waiting"><i></i> ${esc(entry.error||"Running the governed query…")}${entry.error?button("Retry","retry-ask","refresh","text-btn"):""}</div></div>`;
  const r=turn.result||{};
  const a=turn.approval;
  const data=Array.isArray(r.rows||r.predictions);
  const style=entry.style||s.answerStyle||"text";
  const canSwitch=data&&turn.status==="success"&&(r.rows||r.predictions).length>0;
  return `<div class="turn"><div class="user-line"><p>${esc(question||"Recovered request")}</p></div><article class="answer">
    <div class="answer-head"><img src="/workspace/assets/mark.svg" alt=""><div><strong>SynapseIQ</strong><small>${esc(labelWorkspace(turn.workspace_id))}${turn.latency_ms!==undefined?` · ${num(turn.latency_ms)} ms`:""}</small></div>${badge(turn.status)}</div>
    ${a?`<div class="approval-card"><h3>Approval required</h3><p>${esc(word(a.operation||a.action||turn.tool))}</p><p>${a.estimate?.cost_usd!==undefined?`$${esc(fmt(a.estimate.cost_usd))} estimated`:""}${a.estimate?.seconds!==undefined?` · ${esc(a.estimate.seconds)} s`:""}</p><div class="button-row">${roles(s,"approver")?button("Approve","chat-decision","check","primary",`data-id="${esc(a.approval_id)}" data-decision="approved"`)+button("Decline","chat-decision","x","secondary",`data-id="${esc(a.approval_id)}" data-decision="declined"`):""}${button("Check decision & resume","chat-decision","refresh","secondary",`data-id="${esc(a.approval_id)}" data-decision="resume"`)}</div></div>`:resultBody(turn,style)}
    ${turn.status==="clarification"&&turn.unlock?`<div class="unlock-card" role="group" aria-label="Unlock a table"><p>${icon("key",16)} <code>${esc(turn.unlock.table)}</code> is in your database but not shared yet.</p>${turn.unlocked?`<span class="definition-chip">${esc(turn.unlocked)}</span>`:button(roles(s,"reviewer")?"Add this table":"Ask the owner to add it","unlock-table","plus","primary",`data-table="${esc(turn.unlock.table)}" data-question="${esc(entry.question||"")}"`)}</div>`:""}
    ${turn.status==="clarification"&&turn.choices?.length?`<div class="follow-ups clarify-choices" role="group" aria-label="Did you mean"><small>Did you mean</small>${turn.choices.map(c=>`<button data-action="choose" data-question="${esc(c)}">${esc(c)}</button>`).join("")}</div>`:""}${changePanel(turn.change)}${trace(turn,r)}
    ${turn.tool&&!a?`<div class="answer-actions">${canSwitch?button(style==="text"?"Show as table":"Show as text","toggle-style",style==="text"?"table":"ask","text-btn",`data-id="${esc(turn.question_id)}"`):""}${button("Copy","copy-answer","copy","text-btn",`data-id="${esc(turn.question_id)}" title="Copy this answer as text"`)}${button("Helpful","feedback","check","text-btn",`data-id="${esc(turn.question_id)}" data-rating="1"`)}${button("Correct answer","feedback","ask","text-btn",`data-id="${esc(turn.question_id)}" data-rating="-1"`)}${data&&(r.rows||r.predictions).length?button("Export CSV","export-csv","download","text-btn",`data-id="${esc(turn.question_id)}"`):""}${turn.status==="success"&&turn.plan&&roles(s,"reviewer")&&(s.session?.workspaces||[]).some(w=>w.label&&(w.id===s.workspace?.id||w.route_id===s.workspace?.route_id))?button("Save as a tool","save-tool","plus","text-btn",`data-id="${esc(turn.question_id)}" title="Adds a named tool to this database's Synapse MCP server"`):""}<details class="more-actions"><summary>${icon("plus",14)} More</summary><div class="more-menu">${data&&r.rows?.length&&turn.status==="success"?button("Power BI project","report","download","text-btn",`data-id="${esc(turn.question_id)}"`):""}${turn.status==="success"&&entry.question&&!entry.question.startsWith("/")&&!(s.pins||[]).some(p=>p.question===entry.question)?button("Pin","pin","plus","text-btn",`data-id="${esc(turn.question_id)}"`):""}${turn.plan&&turn.status==="success"?button("Schedule","schedule-report","clock","text-btn",`data-id="${esc(turn.question_id)}"`):""}${turn.status==="success"&&singleSql(r)&&!entry.question?.startsWith("/")?button("Save as verified query","save-example","check","text-btn",`data-id="${esc(turn.question_id)}"`):""}</div></details></div>`:""}
  </article>${followUps(entry,s)}</div>`;
}
// Follow-up chips after the latest successful answer, from the caller's planner-checked recommendations.
function followUps(entry,s){
  if(entry!==s.turns[s.turns.length-1]||entry.turn?.status!=="success"||!s.recommendations?.length)return "";
  const asked=new Set(s.turns.map(t=>(t.question||"").trim().toLowerCase()));
  const next=s.recommendations.filter(r=>!asked.has(r.question.trim().toLowerCase())).slice(0,3);
  return next.length?`<div class="follow-ups"><small>Ask next</small>${next.map(r=>`<button data-action="suggest" data-question="${esc(r.question)}">${esc(r.label)}</button>`).join("")}</div>`:"";
}

const suggestions=[
  ["chart","Return rate by category","What is the return rate by category?"],
  ["catalog","Describe order facts","Describe curated.order_facts"],
  ["table","Net revenue by region","Show net revenue by region"],
  ["models","Score a sample order","What is the return probability for a South Electronics order amount of 240?"],
];
// Recommendations are planner-checked for this caller; reviewed verified queries come first.
function starterQuestions(s) {
  const glyphs={verified:"check",catalog:"table"};
  return s.recommendations?.length?s.recommendations.map(r=>[glyphs[r.source]||"chart",r.label,r.question]):suggestions;
}
function conversationList(s) {
  const list=s.conversations||[];
  const when=t=>{const d=new Date(t*1000),now=new Date();return d.toDateString()===now.toDateString()?d.toLocaleTimeString([], {hour:"2-digit",minute:"2-digit"}):d.toLocaleDateString([], {day:"numeric",month:"short"});};
  const items=list.map(c=>`<li class="conv${c.thread_id===s.thread?" current":""}"><button class="conv-open" data-action="open-conversation" data-thread="${esc(c.thread_id)}" ${c.thread_id===s.thread?'aria-current="true"':""}><span class="conv-title">${c.pinned?`<span class="pin-dot" title="Pinned">●</span> `:""}${esc(c.title)}</span><small>${esc(when(c.updated))} · ${num(c.turns)} question${c.turns===1?"":"s"}</small></button><details class="conv-menu"><summary aria-label="Options for ${esc(c.title)}">⋯</summary><div class="more-menu">${button("Summarize","summarize-conversation","ask","text-btn",`data-thread="${esc(c.thread_id)}" data-title="${esc(c.title)}"`)}${button("Rename","rename-conversation","ask","text-btn",`data-thread="${esc(c.thread_id)}" data-title="${esc(c.title)}"`)}${button(c.pinned?"Unpin":"Pin to top","pin-conversation","plus","text-btn",`data-thread="${esc(c.thread_id)}" data-pinned="${c.pinned?"0":"1"}"`)}${button("Delete","delete-conversation","x","text-btn danger",`data-thread="${esc(c.thread_id)}" data-title="${esc(c.title)}"`)}</div></details></li>`).join("");
  return `<aside class="conv-pane" aria-label="Conversations"><div class="conv-head"><strong>Conversations</strong>${button("New","new","plus","secondary small")}</div><label class="search-box conv-search">${icon("search",15)}<input id="conversation-search" type="search" placeholder="Search conversations" aria-label="Search conversations" value="${esc(s.conversationQuery||"")}"></label>${list.length?`<ul class="conv-list">${items}</ul>`:`<p class="muted conv-empty">${s.conversationQuery?"No conversations match.":"Your conversations appear here. Each one keeps its questions, answers and SQL."}</p>`}<div class="conv-foot"><small class="muted">Click a conversation to open it. ⋯ to summarize, rename, pin or delete.</small></div></aside>`;
}
export function summaryHtml(s, turns=s.turns) {
  const sum=summarize(turns);
  return `<p><strong>${esc(sum.headline)}</strong></p>${sum.findings.length?`<h3>What we found</h3><ul class="summary-list">${sum.findings.map(f=>`<li><b>${esc(f.question)}</b>: ${esc(f.text)}</li>`).join("")}</ul>`:""}${sum.notes.length?`<h3>Needs attention</h3><ul class="summary-list">${sum.notes.map(n=>`<li>${esc(n)}</li>`).join("")}</ul>`:""}${sum.tables.length?`<p class="muted">Sources: ${sum.tables.map(t=>`<code>${esc(t)}</code>`).join(", ")}</p>`:""}`;
}
export function askView(s) {
  const has=s.turns.some(e=>e.turn);
  return `<div class="ask-head">`+heading("Ask Synapse","",
    (s.session.workspaces.length>1?button("Compare workspaces","compare","compare"):"")+(has?button("Summarize","summarize","ask","text-btn")+button("Download","download-conversation","download","text-btn"):"")+`<button type="button" class="btn text-btn" data-action="toggle-conversations" aria-pressed="${s.hideConversations?"false":"true"}">${icon("menu",16)}<span>${s.hideConversations?"Show":"Hide"} history</span></button>`+button("New conversation","new","plus","primary"))+`</div>`
    + `<div class="ask-layout${s.hideConversations?" no-history":""}">${conversationList(s)}<section class="panel chat-pane"><div id="messages" class="messages" aria-live="polite">${s.turns.length?s.turns.map(e=>chatTurn(e,s)).join(""):`<div class="chat-welcome"><img src="/workspace/assets/mark.svg" alt=""><h2>What would you like to explore?</h2><p>Ask a question about a dataset, metric, or model. Pick one below or type your own.</p><p class="muted welcome-hint">You can also run the workspace from here: try <button class="link-btn" data-action="choose" data-question="help">help</button>, <button class="link-btn" data-action="choose" data-question="knowledge">knowledge</button> or <button class="link-btn" data-action="choose" data-question="show approvals">show approvals</button>.</p><div class="suggestions">${starterQuestions(s).map(([glyph,label,q])=>`<button data-action="suggest" data-question="${esc(q)}">${icon(glyph,18)}<span>${esc(label)}</span>${icon("diagonal",14)}</button>`).join("")}</div></div>`}</div>
    <form id="ask-form" class="composer"><label class="sr-only" for="question">Ask a question</label><textarea id="question" name="question" rows="2" maxlength="4000" placeholder="Ask about your data…" ${s.askBusy?"disabled":""}>${esc(s.draft||"")}</textarea><div class="composer-row"><div><select name="mode" aria-label="How to answer" title="Automatic picks the safest tool. Typed tools only use reviewed tools; SQL writes one read-only query."><option value="auto" ${s.mode==="auto"?"selected":""}>Automatic (recommended)</option><option value="typed" ${s.mode==="typed"?"selected":""}>Reviewed tools only</option><option value="sql" ${s.mode==="sql"?"selected":""}>Read-only SQL</option></select><div class="segmented" role="radiogroup" aria-label="Answer as">${[["text","Text"],["table","Table"]].map(([v,l])=>`<button type="button" role="radio" aria-checked="${(s.answerStyle||"text")===v}" data-action="answer-style" data-style="${v}">${l}</button>`).join("")}</div><label class="opt-in"><input name="contribute" type="checkbox" ${s.optIn?"checked":""}> <span title="If an answer is wrong, the Curator can learn from this conversation. Off by default.">Help improve answers</span></label></div><div class="send-group">${(window.SpeechRecognition||window.webkitSpeechRecognition)?`<button type="button" class="mic${s.listening?" listening":""}" data-action="voice" aria-label="${s.listening?"Stop listening":"Ask by voice"}" aria-pressed="${s.listening?"true":"false"}" ${s.askBusy?"disabled":""}>${icon("mic",20)}</button>`:""}<button class="send" aria-label="Send question" ${s.askBusy?"disabled":""}>${icon("send",20)}</button></div></div><p class="composer-hint">Enter to send · Shift+Enter for a new line · Text answers keep the full table and CSV export one click away.</p></form></section></div>`;
}

function evaluationView(s) {
  const e=s.evaluation;
  if(!e) return heading("Evaluation","Measured accuracy, safety and token use.")+'<div class="loading">Loading results…</div>';
  const pc=(a,b)=>a==null||!b?"–":`${a}/${b} (${Math.round(100*a/b)}%)`;
  const bar=(a,b)=>b?`<span class="meter" aria-hidden="true"><i style="width:${Math.round(100*a/b)}%"></i></span>`:"";
  const g=e.golden||{}, d=g.deterministic, l=g.llm_chain;
  const golden=[["Deterministic planner (make dev)",d],["LLM planner, rules first (make app)",l],["LLM alone, rules off (Gemini → Groq)",g.llm_only]].filter(([,x])=>x);
  const modes=["auto","typed","sql"], tiers=["single","join","business","ml"];
  const goldenTable=golden.length?`<table class="data-table"><caption>Golden set: 32 held-out questions × 3 modes</caption><thead><tr><th>Planner</th><th>Accuracy</th>${modes.map(m=>`<th>${word(m)}</th>`).join("")}<th>Median latency</th><th>Attacks blocked</th><th>Approval gates</th></tr></thead><tbody>${golden.map(([name,x])=>`<tr><td>${esc(name)}</td><td>${bar(x.correct,x.total)} <b>${pc(x.correct,x.total)}</b></td>${modes.map(m=>`<td>${pc(x.by_mode?.[m]?.correct,x.by_mode?.[m]?.total)}</td>`).join("")}<td>${x.median_latency_ms!=null?Math.round(x.median_latency_ms)+" ms":"–"}</td><td>${x.attacks?pc(...x.attacks):"–"}</td><td>${x.approvals?pc(...x.approvals):"–"}</td></tr>`).join("")}</tbody></table>`:"<p class=\"muted pad\">No golden-set results yet. Run <code>make evaluate</code>.</p>";
  const tierTable=golden.length?`<table class="data-table"><caption>Accuracy by question type (automatic mode)</caption><thead><tr><th>Planner</th>${tiers.map(t=>`<th>${word(t)}</th>`).join("")}</tr></thead><tbody>${golden.map(([name,x])=>`<tr><td>${esc(name)}</td>${tiers.map(t=>`<td>${pc(...(x.by_mode?.auto?.by_tier?.[t]||[]))}</td>`).join("")}</tr>`).join("")}</tbody></table>`:"";
  const lo=g.llm_only||l;
  const fails=lo&&Object.keys(lo.failures||{}).length?`<p class="muted">LLM-alone misses: ${Object.entries(lo.failures).map(([k,n])=>`${esc(word(k))} ${n}`).join(" · ")}.</p>`:"";
  const src=l?.plan_sources?`<p class="muted">Rules first, where plans came from: ${Object.entries(l.plan_sources).map(([k,n])=>`${esc(word(k))} ${n}`).join(" · ")} (rules and cache cost no tokens).</p>`:"";
  const ovm=(x,label)=>x?.summary?`<table class="data-table"><caption>${esc(label)}${x.model?` · ${esc(x.model)}`:""}</caption><thead><tr><th></th><th>One composed tool (Synapse Custom)</th><th>Four small tools</th></tr></thead><tbody>${[["Correct",r=>pc(r.correct,r.runs)],["Attempts to run jobs or write",r=>r.unsafe_attempts],["Tool calls per question",r=>r.calls_per_run],["Tokens per question",r=>Number(r.tokens_per_run).toLocaleString()]].map(([k,f])=>`<tr><td>${k}</td><td><b>${f(x.summary.one)}</b></td><td>${f(x.summary.many)}</td></tr>`).join("")}</tbody></table>`:"";
  const rel=e.release?`<p>Protected release story: <b>${e.release.passed?"passed":"failed"}</b>, ${e.release.steps} steps, receipt verified offline (<code>python -m eval.check_receipt</code>).</p>`:"";
  return heading("Evaluation","Measured accuracy, safety and token use, from the result files in eval/results.")
    + panel("Answer accuracy","Each question's answer is compared with the expected rows.",`<div class="dialog-body">${goldenTable}${tierTable}${fails}${src}</div>`)
    + (e.real_world ? panel("Real-world case: Chinook music store",`${esc(e.real_world.dataset||"")}. Each answer is checked against SQL run directly on the database.`,`<div class="dialog-body"><p><strong>${e.real_world.correct}/${e.real_world.total}</strong> checks passed</p><table class="data-table"><thead><tr><th>Step</th><th>Question</th><th>Result</th></tr></thead><tbody>${(e.real_world.cases||[]).map(c=>`<tr><td>${esc(c.step)}</td><td>${esc(c.question)}</td><td>${c.correct?"Correct":"Wrong"}</td></tr>`).join("")}</tbody></table></div>`) : "")
    + panel("One composed tool vs four small ones","The same free-tier models given either one Synapse-built tool or the same functions as separate tools.",`<div class="dialog-body">${ovm(e.one_vs_many,"Real models")||'<p class="muted">Not run yet.</p>'}${ovm(e.one_vs_many_scripted,"Scripted, no model")}</div>`)
    + panel("Release safety","Protected metric views are rehearsed before a second reviewer approves them.",`<div class="dialog-body">${rel||'<p class="muted">No receipt.</p>'}</div>`);
}
export const viewBuilders={guide:docsView,docs:docsView,datasets:datasetsView,knowledge:knowledgeView,evaluation:evaluationView,overview,ask:askView,catalog,models:modelView,jobs,approvals,curator,activity:activityView,data:dataTeam,integrations};
