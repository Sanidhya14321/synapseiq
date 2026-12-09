import {narrate, toMarkdown, summarize} from "./narrate.js";
import {parseCommand} from "./commands.js";
import {icon, esc, word, short, prettyDate, empty, button, badge, labelWorkspace, setWorkspaceLabels, toCsv, answerSnapshot, answerChange} from "./ui.js";
import {builderHtml, summaryHtml, knowledgeHtml, commandsHtml, datasetPlanHtml, datasetBuiltHtml, prepPlanHtml, prepDoneHtml, views, viewBuilders, nav, roles, welcome, filterAssets, datasets, resultBody, approvalDetail, proposalDetail} from "./views.js";
import {toolForm, toolShape, schemaValues} from "./forms.js";

const root=document.querySelector("#app"), modal=document.querySelector("#dialog"), toasts=document.querySelector("#toasts");
const uid=()=>crypto.randomUUID();
const encode=encodeURIComponent;
const state={pages:{},session:null,workspace:null,view:"overview",mobile:false,subscriptions:[],tools:[],jobs:[],approvals:[],proposals:[],evaluations:[],activity:null,audit:[],glossary:[],recommendations:[],curatorTab:"proposals",turns:[],thread:null,mode:"auto",draft:"",optIn:false,askBusy:false,request:null,error:"",loading:true};
let epoch=0, dialogVersion=0, fixture=false, accounts=null, signupMode=false, toolControl=null, drawerFocus=null;
const storageKey=key=>`synapseiq:${state.session?.actor}:${state.workspace?.route_id}:${key}`;
function memoryGet(key) { try {return sessionStorage.getItem(storageKey(key));} catch {return null;} }
function memoryPut(key,value) {try {sessionStorage.setItem(storageKey(key),value);} catch {}}

async function api(path,body,method) {
  const options=method==="DELETE"?{method,headers:{"X-SynapseIQ-UI":"1"}}:body===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json","X-SynapseIQ-UI":"1"},body:JSON.stringify(body)};
  const response=await fetch("/workspace/api"+path,options);
  const data=await response.json().catch(()=>({}));
  if (!response.ok) {
    const error=new Error(data.error?.message||(typeof data.detail==="string"?data.detail:`Request failed (${response.status}).`));
    error.status=response.status; error.code=data.error?.code; throw error;
  }
  return data;
}
const path=(suffix,workspace=state.workspace)=>`/${encode(workspace.route_id)}/${suffix}`;
const get=(suffix,workspace)=>api(path(suffix,workspace));
const post=(suffix,body,workspace)=>api(path(suffix,workspace),body);
const runId=()=>({run_id:uid(),correlation_id:uid()});
const workspaceFor=id=>state.session.workspaces.find(w=>w.id===id)||state.workspace;

function notify(message,kind="ok") {
  const item=document.createElement("div");
  item.className=`toast ${kind}`;
  item.innerHTML=`${icon(kind==="error"?"info":"check",19)}<span>${esc(message)}</span><button class="icon-btn subtle" aria-label="Dismiss notification">${icon("x",15)}</button>`;
  item.querySelector("button").onclick=()=>item.remove();
  toasts.append(item); setTimeout(()=>item.remove(),kind==="error"?8500:4300);
}
function reportError(error) {
  if (error.status===401&&state.session) {
    state.session=null; ++epoch; closeDialog(); showLogin("Your session expired. Sign in again.");
  } else notify(error.message||"The action could not be completed.","error");
}
function showDialog(title,content) {
  if(!modal.open) drawerFocus=document.activeElement;
  modal.innerHTML=`<header><h2 id="dialog-title">${esc(title)}</h2><button type="button" class="icon-btn subtle" aria-label="Close dialog" data-action="close">${icon("x",21)}</button></header><div class="dialog-body">${content}</div>`;
  modal.setAttribute("aria-labelledby","dialog-title");
  if(!modal.open) modal.showModal();
  return ++dialogVersion;
}
function closeDialog() {if(modal.open) modal.close();}
modal.addEventListener("close",()=>{++dialogVersion;if(drawerFocus?.isConnected) drawerFocus.focus();drawerFocus=null;toolControl=null;});
modal.addEventListener("click",event=>{if(event.target===modal) closeDialog();});

function showLogin(error="") {
  const signupOpen=accounts?.signup?.signup, domains=accounts?.signup?.domains||[];
  const accountFields=`<form id="${signupMode?"signup-form":"login-form"}">${signupMode?`<label>Name<input name="name" autocomplete="name" maxlength="80"></label>`:""}<label>Work email<input name="username" type="email" autocomplete="email" required aria-label="Work email"></label><label>Password<input name="password" type="password" autocomplete="${signupMode?"new-password":"current-password"}" minlength="${signupMode?10:1}" required aria-label="Password"></label>${signupMode?`<p class="muted">At least 10 characters.${domains.length?` Use an address at ${esc(domains.join(", "))}.`:""} The first account becomes the workspace owner.</p>`:""}<button class="btn primary"><span>${signupMode?"Create account":"Sign in"}</span>${icon("arrow",17)}</button><p id="auth-error" class="form-error" role="alert">${esc(error)}</p>${signupOpen?`<p class="muted">${signupMode?"Already have an account?":"New to SynapseIQ?"} <button type="button" class="text-link" data-action="toggle-signup">${signupMode?"Sign in":"Create an account"}</button></p>`:""}</form>`;
  const fields=accounts?accountFields:fixture?`<form id="login-form"><label>Fixture role<select name="username" aria-label="Fixture role"><option value="reviewer">Reviewer</option><option value="analyst">Analyst</option><option value="south">South analyst</option><option value="operator">Operator</option><option value="steward">Data steward</option><option value="federated">Federated analyst</option></select></label><label>Password<input name="password" type="password" autocomplete="current-password" placeholder="Enter fixture password" required></label><button class="btn primary"><span>Sign in</span>${icon("arrow",17)}</button><p id="auth-error" class="form-error" role="alert">${esc(error)}</p></form>`:
    `<a class="btn primary" href="/workspace/sign-in"><span>Continue with Microsoft Entra</span>${icon("arrow",17)}</a>${error?`<p class="form-error" role="alert">${esc(error)}</p>`:""}`;
  root.innerHTML=`<main id="main" class="login"><div class="login-panel"><a href="/" class="brand"><img src="/workspace/assets/mark.svg" alt=""><span>SynapseIQ</span></a><div class="login-body"><h1>${signupMode?"Create your<br>account.":"Sign in to<br>your workspace."}</h1><p>Ask questions of your governed data. Every answer comes with its SQL, its sources and the policy checks it passed.</p>${fields}</div><footer>${icon("approvals",17)} ${accounts?"Passwords are hashed; sessions expire after 12 hours":fixture?"Synthetic fixture environment":"Workspace identity is verified by Microsoft Entra"}</footer></div><aside class="login-art" aria-label="Example of a governed answer"><article class="receipt" aria-hidden="true"><header><strong>SynapseIQ answer</strong><span>retail · 112 ms</span></header><p class="q">Net sales by region, after refunds</p><div class="rows"><div><span>North</span><i style="width:100%"></i><b>2,884,237.51</b></div><div><span>South</span><i style="width:5.2%"></i><b>148,789.88</b></div><div><span>International</span><i style="width:1.7%"></i><b>49,897.57</b></div></div><code>SELECT region, SUM(net_amount) AS net_revenue FROM curated.order_facts GROUP BY region</code><ul><li>Role and row scope</li><li>PII columns withheld</li><li>Scan estimate within budget</li><li>Served via 2nd Brain Labs Synapse</li></ul><footer><span>Source: curated.order_facts</span><span>Example answer</span></footer></article></aside></main>`;
}
function layout() {
  const display=state.session.name||(state.session.fixture?word(state.session.actor.replace(/^dev-/,"")):short(state.session.actor));
  root.innerHTML=`<div class="layout ${state.mobile?"nav-open":""}"><aside class="sidebar" id="sidebar">
  <a href="/" class="brand"><img src="/workspace/assets/mark.svg" alt=""><span>SynapseIQ</span></a>
  <div class="workspace-label">Workspace</div><label class="workspace-select">${icon("catalog",17)}<select id="workspace" aria-label="Workspace">${state.session.workspaces.map(w=>`<option value="${esc(w.route_id)}" ${state.workspace?.route_id===w.route_id?"selected":""}>${esc(labelWorkspace(w.id))}</option>`).join("")}</select>${icon("chevrons",13)}</label>
  <nav aria-label="Main navigation">${nav(state)}</nav>
  <div class="profile"><div class="avatar">${esc(display.slice(0,1).toUpperCase())}</div><div><strong>${esc(display)}</strong><small>${state.session.fixture?"Fixture session":accounts?"SynapseIQ account":"Microsoft Entra"}</small></div><button type="button" class="icon-btn subtle" aria-label="Sign out" title="Sign out" data-action="logout">${icon("signout",17)}</button></div></aside>
  <div class="mobile-scrim" data-action="mobile"></div>
  <div class="main-shell"><header class="topbar"><div class="breadcrumbs"><button type="button" class="icon-btn mobile-toggle" data-action="mobile" aria-label="Toggle navigation" aria-controls="sidebar" aria-expanded="${state.mobile}">${icon("menu",20)}</button><button class="text-link" data-action="nav" data-view="overview">Workspace</button>${icon("right",14)}<span>${views[state.view][0]}</span></div><div class="header-actions">${state.session.fixture?'<span class="fixture-tag"><i></i> Fixture workspace</span>':""}<button class="icon-btn subtle" title="Search catalog" aria-label="Search catalog" data-action="global-search">${icon("search",19)}</button><button class="icon-btn subtle" title="Recent activity" aria-label="Recent activity" data-action="nav" data-view="activity">${icon("activity",19)}</button></div></header><main id="main" tabindex="-1" class="page"></main></div></div>`;
}
// Pinned questions persist per user and workspace in this browser. Running one asks it again,
// so every refresh is a new governed query under the viewer's own identity and row scope.
const pinKey=()=>`synapseiq:pins:${state.session?.actor}:${state.workspace?.route_id}`;
function loadPins(){try{const v=JSON.parse(localStorage.getItem(pinKey())||"[]");return Array.isArray(v)?v.filter(p=>typeof p?.question==="string").slice(0,8):[];}catch{return [];}}
function savePins(pins){try{localStorage.setItem(pinKey(),JSON.stringify(pins.slice(0,8)));}catch{}}
function render({focus=false,scroll=false}={}) {
  if(!state.session) return;
  state.pins=loadPins();
  const oldMessages=document.querySelector("#messages");
  const oldTop=oldMessages?.scrollTop;
  const prior=document.activeElement;
  const cursor=prior?.id==="question"?[prior.selectionStart,prior.selectionEnd]:null;
  const query=document.querySelector("#asset-search")?.value;
  const schema=document.querySelector("#schema-filter")?.value;
  layout();
  const target=document.querySelector("#main");
  if(!state.workspace) target.innerHTML=accounts?welcome(state):empty("No workspace access","Ask a workspace administrator to assign a role.","approvals");
  else {
    const error=state.error?`<div class="banner" role="alert">${icon("info",17)}${esc(state.error)}${button("Try again","refresh","refresh","text-btn")}</div>`:"";
    const loading=state.loading&&!state.tools.length&&["overview","catalog","models"].includes(state.view);
    target.innerHTML=error+(loading?'<div class="loading">Loading the workspace catalog…</div>':viewBuilders[state.view](state));
  }
  paginate();
  if(focus) target.focus({preventScroll:true});
  if(scroll) window.scrollTo(0,0);
  const messages=document.querySelector("#messages");
  if(messages) messages.scrollTop=scroll?messages.scrollHeight:(oldTop||0);
  if(cursor&&!focus&&!state.askBusy){
    const box=document.querySelector("#question");box?.focus({preventScroll:true});box?.setSelectionRange(...cursor);
  }
  if(state.view==="catalog"&&query!==undefined) {
    const search=document.querySelector("#asset-search"),select=document.querySelector("#schema-filter");
    if(search&&select){search.value=query;select.value=schema;applyFilters();if(prior.id==="asset-search")search.focus();}
  }
}
// Client-side pagination for every list table on a page (chat answers keep their own export note).
const PAGE_SIZES=[10,25,50];
function paginate(){
  state.pages=state.pages||{};
  document.querySelectorAll("#main .table-wrap").forEach((wrap,i)=>{
    if(wrap.closest("#messages,.doc-article,dialog"))return;
    const key=`${state.view}:${i}`,rows=[...wrap.querySelectorAll("tbody > tr")].filter(r=>!r.hidden);
    let bar=wrap.nextElementSibling?.classList?.contains("pager")?wrap.nextElementSibling:null;
    const p=state.pages[key]||{n:0,size:10};
    if(rows.length<=PAGE_SIZES[0]){wrap.querySelectorAll("tr.pg-off").forEach(r=>r.classList.remove("pg-off"));bar?.remove();return;}
    const pages=Math.ceil(rows.length/p.size);p.n=Math.min(p.n,pages-1);state.pages[key]=p;
    rows.forEach((r,j)=>r.classList.toggle("pg-off",Math.floor(j/p.size)!==p.n));
    if(!bar){bar=document.createElement("div");bar.className="pager";wrap.after(bar);}
    const from=p.n*p.size+1,to=Math.min(rows.length,(p.n+1)*p.size);
    bar.innerHTML=`<label class="pager-size">Rows per page <select data-page-size="${key}" aria-label="Rows per page">${PAGE_SIZES.map(n=>`<option ${n===p.size?"selected":""}>${n}</option>`).join("")}</select></label><span class="pager-count" aria-live="polite">${from}–${to} of ${rows.length}</span><span class="pager-nav"><button type="button" class="icon-btn" data-action="page" data-key="${key}" data-step="-1" aria-label="Previous page" ${p.n===0?"disabled":""}>${icon("right",16)}</button><button type="button" class="icon-btn" data-action="page" data-key="${key}" data-step="1" aria-label="Next page" ${p.n>=pages-1?"disabled":""}>${icon("right",16)}</button></span>`;
  });
}
function navigate(view,{focus=true}={}) {
  if(!Object.hasOwn(views,view))return;
  state.view=view;state.mobile=false;
  const hash=view==="overview"?"":`#${view}`;
  if(location.hash!==hash)history.pushState(null,"",`/${hash}`);
  render({focus,scroll:true});
  if(["activity","approvals","jobs","curator","catalog","overview","models","data","integrations","evaluation","knowledge","datasets"].includes(view)) refresh(false);
}
async function chooseWorkspace(route) {
  const selected=state.session.workspaces.find(w=>w.route_id===route)||state.session.workspaces[0];
  if(!selected){state.workspace=null;state.loading=false;render();return;}
  const current=++epoch;state.workspace=selected;
  if(state.view==="curator"&&!roles(state,"curator","reviewer","approver")) state.view="overview";
  Object.assign(state,{subscriptions:[],tools:[],jobs:[],approvals:[],proposals:[],evaluations:[],activity:null,audit:[],glossary:[],recommendations:[],turns:[],draft:"",optIn:false,askBusy:false,request:null,error:"",loading:true});
  state.thread=memoryGet("thread")||uid();memoryPut("thread",state.thread);
  try{sessionStorage.setItem("synapseiq.lastWorkspace",selected.route_id);}catch{}
  try{state.checklistHidden=localStorage.getItem(storageKey("checklist"))==="hidden";state.asked=localStorage.getItem(storageKey("asked"))==="1";}catch{}
  try{state.answerStyle=localStorage.getItem(storageKey("answerStyle2"))||localStorage.getItem("synapseiq:answerStyle")||"text";}catch{state.answerStyle="text";}
  state.conversations=[];state.conversationQuery="";
  try{state.hideConversations=localStorage.getItem("synapseiq:hideConversations")==="1";}catch{}
  render();await Promise.all([refresh(true),loadHistory(current),loadConversations(current)]);
}
// The workspace's shared knowledge, gathered from the governed endpoints the caller can already read.
async function loadKnowledge(){
  const workspace=state.workspace;
  const [glossary,access,sources]=await Promise.allSettled([get("glossary",workspace),get("access",workspace),
    state.session?.accounts||state.accountsMode?api("/sources"):Promise.resolve(null)]);
  const mine=(sources.value?.sources||[]).find(x=>x.workspace===workspace.id||x.workspace===workspace.route_id);
  state.knowledge={glossary:glossary.value?.entries||[],examples:glossary.value?.examples||[],access:access.value||null,saved:mine?.saved_tools||[]};
  return state.knowledge;
}
const lastAnswer=()=>[...state.turns].reverse().find(e=>e.turn?.status==="success"&&e.turn.tool);
function reply(question,local){state.turns.push({question,local,id:uid()});render({scroll:true});return state.turns.at(-1);}
function fill(entry,local){Object.assign(entry.local,local);render({scroll:true});}
async function runCommand(cmd,question){
  state.draft="";
  const entry=reply(question,{html:'<p class="muted">Working…</p>'});
  const need=(ok,why)=>{if(!ok)fill(entry,{html:`<p>${esc(why)}</p>`,tone:"clarification"});return ok;};
  const onAnswer=(name,done)=>{
    const last=lastAnswer();
    if(!need(last,"Ask a question first: this acts on the latest answer."))return;
    actions[name]({dataset:{id:last.turn.question_id}});
    fill(entry,{html:`<p>${esc(done)} <small class="muted">(for “${esc(last.question)}”)</small></p>`,tone:"success"});
  };
  try{
    switch(cmd.kind){
      case "help": return fill(entry,{title:"What you can do from the chat",html:commandsHtml()});
      case "knowledge": return fill(entry,{title:"What this workspace knows",html:knowledgeHtml(await loadKnowledge(),state)+button("Open the Knowledge page","nav","arrow","text-btn",'data-view="knowledge"')});
      case "access": case "protected":{
        const a=await get("access",state.workspace);const w=Object.entries(a.withheld_personal_columns||{});
        return fill(entry,{title:cmd.kind==="access"?"Your access":"What's protected",html:(cmd.kind==="access"?`<p>${esc(a.summary||"")}</p><dl class="detail-list"><div><dt>Roles</dt><dd>${esc((a.roles||[]).join(", "))}</dd></div><div><dt>Rows</dt><dd>${esc(a.row_scope?Object.entries(a.row_scope).map(([k,v])=>`${k} = ${[].concat(v).join(", ")}`).join("; "):"All rows")}</dd></div><div><dt>Max rows per answer</dt><dd>${esc(a.limits?.max_rows??"–")}</dd></div></dl>`:"")
          +(w.length?`<p>${cmd.kind==="access"?"Withheld from every answer:":"These personal columns are never returned to anyone, the owner included:"}</p><ul class="kb-list">${w.map(([t,c])=>`<li><code>${esc(t)}</code>: ${c.map(esc).join(", ")}</li>`).join("")}</ul>`:"<p>No personal columns detected.</p>")});
      }
      case "approvals":{
        const data=await get("approvals",state.workspace);const list=(data.approvals||[]).filter(a=>a.status==="pending");
        const can=roles(state,"approver");
        return fill(entry,{title:`${list.length} waiting for a decision`,html:list.length?`<ul class="kb-list cmd-approvals">${list.map(a=>`<li><b>${esc(word(a.operation||a.tool||"request"))}</b> <small class="muted">${esc(a.actor===state.session.actor?"you":short(a.actor||""))}${a.estimate?.cost_usd!=null?` · $${esc(a.estimate.cost_usd)}`:""}</small><span class="button-row">${button("Review","inspect-approval","approvals","text-btn",`data-id="${esc(a.approval_id)}"`)}${can&&a.actor!==state.session.actor?button("Approve","queue-decision","check","text-btn",`data-id="${esc(a.approval_id)}" data-decision="approved"`)+button("Decline","queue-decision","x","text-btn",`data-id="${esc(a.approval_id)}" data-decision="declined"`):""}</span></li>`).join("")}</ul>`:"<p>Nothing is waiting. Jobs, table unlocks and column releases appear here before they run.</p>"});
      }
      case "members":{
        if(!need(roles(state,"reviewer"),"Only workspace owners can see the member list."))return;
        const m=await get("members",state.workspace);
        return fill(entry,{title:"Who has access",html:`<ul class="kb-list">${(m.members||[]).map(x=>`<li>${esc(x.email)} ${badge(x.role)}${x.id===state.session.actor?' <small class="muted">you</small>':""}</li>`).join("")}</ul>${(m.invites||[]).length?`<p class="muted">Invited, not signed up yet: ${(m.invites||[]).map(i=>esc(i.email)).join(", ")}</p>`:""}`});
      }
      case "invite":{
        if(!need(roles(state,"reviewer"),"Only workspace owners can invite people. Ask an owner to invite them."))return;
        return fill(entry,{title:"Invite a teammate?",tone:"confirm",html:`<p>Give <b>${esc(cmd.email)}</b> the <b>${esc(cmd.role)}</b> role in ${esc(labelWorkspace(state.workspace.id))}. ${cmd.role==="owner"?"Owners can also invite people, approve requests and connect data.":"Analysts can ask and explore; personal columns stay withheld."}</p><div class="button-row">${button("Send invite","cmd-invite","check","primary",`data-email="${esc(cmd.email)}" data-role="${esc(cmd.role)}" data-entry="${entry.id}"`)}${button("Cancel","cmd-cancel","x","secondary",`data-entry="${entry.id}"`)}</div>`});
      }
      case "export": return onAnswer("export-csv","CSV downloaded.");
      case "pin": return onAnswer("pin","Pinned to the overview.");
      case "schedule": return onAnswer("schedule-report",`Choose the schedule in the dialog (suggested: ${cmd.cadence}).`);
      case "save-tool":{
        const last=lastAnswer();
        if(!need(last,"Ask a question first: this saves the latest answer as a tool."))return;
        if(!need(roles(state,"reviewer"),"Only workspace owners can add tools to the MCP server."))return;
        return fill(entry,{title:"Save as a tool?",tone:"confirm",html:`<p>Adds “${esc(last.question)}” as a named tool on this database's Synapse MCP server, so Claude or Cursor can call it.</p><div class="button-row">${button("Save as a tool","save-tool","plus","primary",`data-id="${esc(last.turn.question_id)}"`)}${button("Cancel","cmd-cancel","x","secondary",`data-entry="${entry.id}"`)}</div>`});
      }
      case "style": actions["answer-style"]({dataset:{style:cmd.style}}); return fill(entry,{html:`<p>Answers will show as ${cmd.style==="table"?"tables":"text, with the table one click away"}.</p>`,tone:"success"});
      case "summarize": return fill(entry,{title:"Conversation summary",html:summaryHtml(state)});
      case "download-conversation": actions["download-conversation"](); return fill(entry,{html:"<p>Downloaded as Markdown.</p>",tone:"success"});
      case "new": return actions.new();
      case "conversations":{
        await loadConversations();const list=state.conversations||[];
        return fill(entry,{title:"Your conversations",html:list.length?`<ul class="kb-list">${list.slice(0,15).map(c=>`<li><button class="link-btn" data-action="open-conversation" data-thread="${esc(c.thread_id)}">${esc(c.title)}</button> <small class="muted">${esc(c.turns)} question${c.turns===1?"":"s"}</small></li>`).join("")}</ul>`:"<p>No saved conversations yet.</p>"});
      }
      case "jobs":{
        if(!need(roles(state,"operator","auditor"),"Your role can't see job history. Operators and auditors can."))return;
        const j=await get("jobs",state.workspace);const rows=(j.jobs||j.records||[]).slice(-10).reverse();
        return fill(entry,{title:"Recent jobs",html:rows.length?`<ul class="kb-list">${rows.map(r=>{const d=r.data||r;return `<li>${esc(word(d.operation||"job"))} ${badge(d.status)} <small class="muted">${esc(prettyDate(r.created_at))}</small></li>`;}).join("")}</ul>`:"<p>No jobs yet.</p>"});
      }
      case "dataset":{
        fill(entry,{title:"Planning the dataset…",html:'<p class="muted">Reading the tables you own and checking the plan…</p>'});
        const out=await api("/datasets/plan",{request:cmd.text});
        entry.data=out;
        return fill(entry,{title:`New dataset: ${out.preview.plan.name}`,tone:"confirm",html:datasetPlanHtml(entry)});
      }
      case "prepare":{
        fill(entry,{title:"Profiling the data…",html:'<p class="muted">Measuring every column…</p>'});
        const out=await api(path(`prepare?ask=${encodeURIComponent(cmd.text)}`,state.workspace));
        entry.data=out;
        return fill(entry,{title:"Prepare for machine learning",tone:"confirm",html:prepPlanHtml(entry)});
      }
      case "upload": return fill(entry,{title:"Upload a CSV",html:`<form id="csv-form" class="dialog-form inline-form"><label>File<input name="file" type="file" accept=".csv,text/csv" required></label><label>Dataset name<input name="name" maxlength="40" required placeholder="Regions"></label><label>Key column (optional)<input name="key" maxlength="60" placeholder="new id column"></label><div class="dialog-actions"><button class="btn primary">Upload</button></div></form>`});
      case "datasets":{
        const d=await api("/datasets");const list=d.datasets||[];
        return fill(entry,{title:"Your datasets",html:list.length?`<ul class="kb-list">${list.map(x=>`<li><b>${esc(x.name)}</b> <small class="muted">${esc(x.rows)} rows · ${esc(x.kind==="csv"?"uploaded CSV":(x.plan?.inputs||[]).map(i=>i.source).join(" + "))}</small> ${button("Open","dataset-open","ask","text-btn",`data-workspace="${esc(x.workspace)}"`)}</li>`).join("")}</ul>`:'<p>None yet. Try “combine customer from Chinook with population from World Bank”.</p>'});
      }
      case "download-table":{
        const d=await api("/datasets");const mine=(d.datasets||[]).find(x=>x.route_id===state.workspace.route_id);
        if(!need(mine,"Open a dataset first (show my datasets), or use Export CSV on an answer."))return;
        actions["table-csv"]({dataset:{workspace:mine.workspace,table:`${mine.schema}.${mine.table}`}});
        return fill(entry,{html:`<p>Downloading ${esc(mine.name)} as CSV.</p>`,tone:"success"});
      }
      case "token": return fill(entry,{title:"Use this workspace from Claude or Cursor",html:`<p>Create a read-only personal token on the Integrations page; it comes with a ready-to-paste MCP configuration. Tokens can't approve or run jobs.</p>${button("Go to Integrations","nav","arrow","primary",'data-view="integrations"')}`});
      case "go": fill(entry,{html:`<p>Opening ${esc(views[cmd.page]?.[0]||cmd.page)}…</p>`}); return navigate(cmd.page);
      default: return fill(entry,{tone:"clarification",html:`<p>I don't know the command <code>${esc(cmd.text||question)}</code>.</p>`+commandsHtml()});
    }
  }catch(error){fill(entry,{tone:"error",html:`<p>${esc(error.message)}</p>`});}
}
function builderSpec(b){
  const inputs=b.picks.map((p,i)=>{
    const item={alias:p.alias,workspace:p.workspace,table:p.table};
    if(p.agg){const as=p.agg.as||`${p.agg.op}_${p.agg.col||"rows"}`;item.aggregate={group_by:[p.agg.by],metrics:[{op:p.agg.op,...(p.agg.col?{column:p.agg.col}:{}),as}]};}
    else item.columns=p.columns;
    if(i&&b.combine!=="union"&&p.join)item.join={how:p.join.how||"left",on:[{left:p.join.left,right:p.join.right}]};
    return item;
  });
  return {name:(b.name||"New dataset").trim(),combine:b.picks.length>1?b.combine||"join":"join",inputs,
          key:b.key==="natural"&&b.key_col?{type:"natural",columns:[b.key_col]}:{type:"surrogate"}};
}
let conversationTimer=null;
async function loadConversations(current=epoch) {
  if(!state.workspace)return;
  try{
    const q=state.conversationQuery?`?q=${encodeURIComponent(state.conversationQuery)}`:"";
    const data=await get(`conversations${q}`,state.workspace);
    if(current!==epoch)return;
    state.conversations=data.conversations;
    if(state.view==="ask"||state.view==="overview")keepTyping(()=>render());
  }catch(error){if(current===epoch&&error.status!==404)reportError(error);}
}
function pickThread(thread){
  state.thread=thread;memoryPut("thread",thread);state.turns=[];state.request=null;state.draft="";
  render();return loadHistory();
}
async function loadHistory(current=epoch) {
  const workspace=state.workspace, thread=state.thread;
  try {
    const data=await get(`threads/${encode(thread)}`,workspace);
    if(current!==epoch||thread!==state.thread||state.askBusy)return;
    state.turns=data.turns;
    state.turns.forEach(entry=>rememberApproval(entry.turn));
    if(state.view==="ask")render({scroll:true});
  } catch(error){if(current===epoch)reportError(error);}
}
// Background refreshes re-render the page: keep what someone is typing into a form, and their cursor.
function keepTyping(draw) {
  const fields=[...document.querySelectorAll("main form input:not([type=checkbox]):not([type=file]):not([type=radio]), main form select, main form textarea")]
    .filter(el=>el.form?.id&&el.name&&el.id!=="question").map(el=>[el.form.id,el.name,el.value]);
  const active=document.activeElement, focus=active?.form?.id&&active.name?[active.form.id,active.name,active.selectionStart]:null;
  draw();
  for(const [form,name,value] of fields){const el=document.getElementById(form)?.elements?.namedItem(name);if(el&&"value" in el&&value)el.value=value;}
  if(focus){const el=document.getElementById(focus[0])?.elements?.namedItem(focus[1]);if(el?.focus){el.focus();try{if(focus[2]!=null)el.setSelectionRange(focus[2],focus[2]);}catch{}}}
}
async function refresh(full=true) {
  if(!state.workspace)return;
  const current=epoch,workspace=state.workspace,view=state.view,requests={};
  if(full||["catalog","models","jobs","overview"].includes(view))requests.tools=get("catalog",workspace);
  if(full||["activity","overview"].includes(view))requests.activity=get("activity",workspace);
  if(full||view==="catalog")requests.glossary=get("glossary",workspace);
  if(full||view==="ask")requests.recommendations=get("recommendations",workspace);
  if(view==="evaluation")requests.evaluation=api("/evaluations/summary");
  if(full||view==="overview")requests.subscriptions=get("subscriptions",workspace);
  if(full||["approvals","overview","ask"].includes(view))requests.approvals=get("approvals",workspace);
  if(roles(state,"operator","auditor")&&(full||["jobs","overview"].includes(view)))requests.jobs=get("jobs",workspace);
  if(roles(state,"auditor")&&view==="activity")requests.audit=get("audit",workspace);
  if(view==="integrations"||(view==="overview"&&roles(state,"reviewer")))requests.tokens=api("/tokens");
  if(accounts&&(view==="data"||(view==="overview"&&roles(state,"reviewer"))))requests.sources=api("/sources");
  if(roles(state,"reviewer")&&["data","overview","activity"].includes(view))requests.members=get("members",workspace);
  if(["data","overview"].includes(view))requests.access=get("access",workspace);
  if(view==="datasets")requests.datasets=api("/datasets");
  if(view==="knowledge")loadKnowledge().then(()=>state.view==="knowledge"&&keepTyping(()=>render()));
  if(roles(state,"reviewer","approver","curator")&&view==="curator"){
    requests.proposals=get("curator/proposals",workspace);requests.evaluations=get("curator/evaluations",workspace);
  }
  const result=await Promise.allSettled(Object.values(requests));
  if(current!==epoch)return;
  state.error="";
  for(const [index,key] of Object.keys(requests).entries()){
    const item=result[index];
    if(item.status==="rejected"){
      if(item.reason.status===401){reportError(item.reason);return;}
      if(item.reason.status!==403)state.error=item.reason.message;
    } else {
      const value=item.value;
      state[key]=["activity","tokens","sources","members","access","evaluation","datasets"].includes(key)?value:key==="glossary"?value.entries||[]:value[key]||value.records||[];
      if(key==="proposals")state.proposals=latestVersions(state.proposals);
    }
  }
  state.loading=false;if(!modal.open&&!state.askBusy)keepTyping(render);
  // A Synapse build takes a few seconds: re-check while one is running on the Data & team page.
  if(view==="data"&&(state.sources?.sources||[]).some(x=>x.synapse?.status==="building")){
    clearTimeout(state.buildPoll);state.buildPoll=setTimeout(()=>{if(state.view==="data")refresh(false);},2000);
  }
}
function rememberApproval(turn) {
  if(turn?.approval?.approval_id)memoryPut(`approval:${turn.approval.approval_id}`,state.thread);
}
function integrateTurn(turn,question) {
  const at=state.turns.findIndex(t=>t.turn?.question_id===turn.question_id);
  const entry={question:question||state.turns[at]?.question,turn};
  const pins=loadPins(),pinned=pins.find(p=>p.question===entry.question);
  if(pinned?.snapshot&&turn?.result&&!turn.approval){turn.change=answerChange(pinned.snapshot,turn);pinned.snapshot=answerSnapshot(turn);savePins(pins);}
  if(at>=0)state.turns[at]=entry;else state.turns.push(entry);
  rememberApproval(turn);
}
async function submit(question,mode=state.mode,existing=null) {
  if(!existing){const cmd=parseCommand(question);if(cmd){if(state.askBusy){notify("Wait for the current query to finish.","error");return;}return runCommand(cmd,question.trim());}}
  if(state.askBusy||!question.trim())return;
  const workspace=state.workspace,current=epoch;
  const request=existing||{question:question.trim(),thread_id:state.thread,request_id:uid(),mode,curator_opt_in:state.optIn};
  state.request=request;state.askBusy=true;state.draft="";
  state.turns=state.turns.filter(entry=>entry.turn);
  state.turns.push({question:request.question,turn:null});navigate("ask",{focus:false});
  if(!state.asked){state.asked=true;try{localStorage.setItem(storageKey("asked"),"1");}catch{}}
  try{
    const turn=await post("ask",request,workspace);
    if(current!==epoch||request.thread_id!==state.thread)return;
    state.turns.pop();integrateTurn(turn,request.question);state.request=null;
  }catch(error){if(current===epoch){state.turns.at(-1).error=error.message;reportError(error);}}
  finally{if(current===epoch){state.askBusy=false;render({scroll:true});document.querySelector("#question")?.focus({preventScroll:true});if(!state.request)refresh(false);loadConversations(current);}}
}
const getEntry=id=>state.turns.find(e=>e.turn?.question_id===id);

async function asset(name) {
  const workspace=state.workspace, item=datasets(state).find(x=>x.name===name);
  if(!item)return;
  const detailVersion=showDialog(item.meta.source,'<div class="loading">Reading dataset metadata…</div>');
  try{
    const details=await get(`describe/${encode(name)}`,workspace);
    if(!modal.open||detailVersion!==dialogVersion||workspace!==state.workspace)return;
    const lineage=details.lineage?`<details><summary>Lineage</summary><pre>${esc(JSON.stringify(details.lineage,null,2))}</pre></details>`:"";
    const dataset=details.dataset||details;
    showDialog(item.meta.source,`<div class="dialog-info"><p class="muted">${esc(dataset.description||item.meta.untrusted_catalog_description||"Authorized dataset")}</p><dl class="detail-list"><div><dt>Refreshed</dt><dd>${esc(prettyDate(details.freshness))}</dd></div><div><dt>Dataset ID</dt><dd><code>${esc(dataset.dataset_id||item.meta.dataset_id)}</code></dd></div></dl>${resultBody({result:details})}${lineage}</div><div class="dialog-actions">${item.query?button("Preview rows","asset-preview","table","primary",`data-tool="${esc(item.query.name)}"`):""}</div>`);
  }catch(error){if(detailVersion===dialogVersion){closeDialog();throw error;}}
}
function executeTool(name,args){closeDialog();return submit(`/tool ${name} ${JSON.stringify(args)}`,"auto");}
function saveBlob(blob,name){
  const url=URL.createObjectURL(blob),a=document.createElement("a");
  a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
// The Curator API returns every version of each proposal; show and act on the newest only.
function latestVersions(records) {
  const latest=new Map();
  for(const record of records){const seen=latest.get(record.id);if(!seen||(record.version||0)>=(seen.version||0))latest.set(record.id,record);}
  return [...latest.values()].sort((a,b)=>(a.seq||0)-(b.seq||0));
}
async function adminRun(suffix,body,label) {
  const workspace=state.workspace,current=epoch;
  let out=await post(suffix,body,workspace);
  if(out.operation_id&&out.status==="queued"){
    notify(`${label} queued.`);
    // Publications run validation and evaluations in the background; show each lifecycle step.
    const steps={approved:"Validating",publishing:"Publishing",evaluating:"Evaluating",rolling_back:"Rolling back",rollback_evaluating:"Re-evaluating after rollback"};
    let shown="";
    for(let count=0;count<150&&out.status==="queued";count++){
      await new Promise(resolve=>setTimeout(resolve,2000));
      if(current!==epoch)return;
      out=await get(`curator/operations/${encode(out.operation_id)}`,workspace);
      const step=out.status==="queued"&&(steps[out.progress]||(out.retrying?"Waiting to retry":""));
      if(step&&step!==shown){shown=step;notify(`${label}: ${step}…`);if(out.progress)refresh(false);}
    }
  }
  if(current!==epoch)return;
  notify(out.status==="queued"?`${label} is still queued.`:`${label} completed.`);
  await refresh(false);return out;
}
function applyFilters(){
  const search=document.querySelector("#asset-search"),schema=document.querySelector("#schema-filter"),list=document.querySelector("#asset-list");
  if(search&&schema&&list){list.innerHTML=filterAssets(state,search.value,schema.value);if(state.pages)for(const k in state.pages)if(k.startsWith("catalog:"))state.pages[k].n=0;paginate();}
}

const actions={
  doc(el){state.doc=el.dataset.doc;try{localStorage.setItem("synapseiq:doc",state.doc);}catch{}if(state.view!=="docs")navigate("docs");else{render();window.scrollTo(0,0);document.querySelector(".doc-article h1")?.focus?.();}},
  page(el){const k=el.dataset.key;const p=state.pages[k]||{n:0,size:10};p.n=Math.max(0,p.n+Number(el.dataset.step));state.pages[k]=p;paginate();},
  nav(el){navigate(el.dataset.view);},
  mobile(){state.mobile=!state.mobile;render();document.querySelector(state.mobile?".nav-link":".mobile-toggle")?.focus();},
  async refresh(){await refresh(true);notify(state.error?"Some workspace data is unavailable.":"Workspace refreshed.",state.error?"error":"ok");},
  async logout(){
    const response=await fetch("/chat/logout",{method:"POST",headers:{"X-SynapseIQ-UI":"1"}});
    if(!response.ok)throw new Error("Sign out could not be completed.");
    ++epoch;state.session=null;state.workspace=null;state.turns=[];closeDialog();showLogin();
  },
  "global-search"(){navigate("catalog",{focus:false});requestAnimationFrame(()=>document.querySelector("#asset-search")?.focus());},
  asset(el){return asset(el.dataset.tool);},
  "asset-preview"(el){return executeTool(el.dataset.tool,{limit:25});},
  tool(el){
    const tool=state.tools.find(t=>t.name===el.dataset.tool);if(!tool)return;
    toolControl={tool,index:0};showDialog(word(tool.name),toolForm(tool));
  },
  "job-status"(el){return executeTool("get_job_status",{job_id:el.dataset.job});},
  "inspect-approval"(el){
    const approval=state.approvals.find(a=>a.approval_id===el.dataset.id);
    if(approval)showDialog(word(approval.operation||approval.action),approvalDetail(approval));
  },
  async "queue-decision"(el){
    await post(`approvals/${encode(el.dataset.id)}`,{decision:el.dataset.decision});
    closeDialog();await refresh(false);notify(`Request ${el.dataset.decision}.`);
  },
  async "resume-approval"(el){
    const thread=memoryGet(`approval:${el.dataset.id}`);
    if(!thread){actions.recover();return;}
    state.thread=thread;memoryPut("thread",thread);state.turns=[];
    navigate("ask");await loadHistory();
  },
  "curator-tab"(el){state.curatorTab=el.dataset.tab;render();},
  "curator-run"(){return adminRun("curator/runs",runId(),"Curator run");},
  "inspect-proposal"(el){
    const item=state.proposals.find(p=>p.id===el.dataset.id);
    if(item)showDialog(word(item.data?.key||"Proposal"),proposalDetail(state,item));
  },
  async "proposal-rehearse"(el){
    const id=el.dataset.id,workspace=state.workspace;closeDialog();
    notify("Rehearsing privately…");
    const out=await post(`curator/proposals/${encode(id)}/rehearsals`,{attempt_id:uid(),correlation_id:uid()},workspace);
    const d=out?.data||{};
    notify(d.status==="ready_for_review"?"Rehearsal passed. Ready for a different reviewer.":`Rehearsal blocked: ${d.blocked_reason||d.status||"failed"}`);
    await refresh(false);
  },
  "proposal-decision"(el){
    const {id,decision}=el.dataset;closeDialog();
    return adminRun(`curator/proposals/${encode(id)}`,{action:decision,decision_id:uid(),correlation_id:uid(),background:decision!=="reject"},"Proposal review");
  },
  async "pack-download"(el){
    const name=el.dataset.name,data=await get(`packs/${name}`);
    saveBlob(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}),`synapseiq-${name}.json`);
    notify("Semantic pack downloaded.");
  },
  "pack-stage"(el){return adminRun(`packs/${el.dataset.name}`,runId(),"Pack staging");},
  schedule(el){return adminRun("curator/schedule",{...runId(),workflow:el.dataset.workflow},word(el.dataset.workflow));},
  "make-token"(el){el.closest("form")?.requestSubmit();},
  "connect-source"(el){el.closest("form")?.requestSubmit();},
  "invite"(el){el.closest("form")?.requestSubmit();},
  async "revoke-token"(el){await api(`/tokens/${encode(el.dataset.id)}`,undefined,"DELETE");state.newToken=null;await refresh(false);notify("Access token revoked.");},
  "dismiss-token"(){state.newToken=null;render();},
  async "disconnect-source"(el){if(!confirm("Disconnect this database? Everyone you invited loses access to it."))return;await api(`/sources/${encode(el.dataset.id)}`,undefined,"DELETE");state.session=await api("/session");setWorkspaceLabels(state.session.workspaces);await chooseWorkspace(null);notify("Database disconnected.");},
  async "rebuild-server"(el){await api(`/${encode(el.dataset.id)}/synapse-server`,{});notify("Synapse is rebuilding this server with --discover.");await refresh(false);},
  async "copy-text"(el){try{await navigator.clipboard.writeText(el.dataset.text);notify("Copied. Paste it into your MCP client's config.");}catch{notify("Copy failed; select the text manually.","error");}},
  async "request-column"(el){const reason=prompt(`Why do you need ${el.dataset.column}? The owner sees this.`);if(!reason)return;await api(`/${encode(state.workspace.route_id)}/access-requests`,{table:el.dataset.table,column:el.dataset.column,reason});await refresh(false);notify("Request sent to the workspace owner.");},
  async "decide-request"(el){await api(`/${encode(state.workspace.route_id)}/access-requests/${encode(el.dataset.id)}`,{decision:el.dataset.decision});await refresh(false);notify(el.dataset.decision==="approved"?"Column released. Synapse is rebuilding the server.":"Request declined.");},
  voice(){
    // Browser speech recognition (no API key; Chrome and Safari). The transcript fills the box and is sent.
    const Recognition=window.SpeechRecognition||window.webkitSpeechRecognition;
    if(state.recognition){state.recognition.stop();return;}
    const r=new Recognition();r.lang=navigator.language||"en-US";r.interimResults=true;r.maxAlternatives=1;
    let text="";state.recognition=r;state.listening=true;render();
    r.onresult=e=>{text=Array.from(e.results).map(x=>x[0].transcript).join("");const box=document.querySelector("#question");if(box)box.value=text;};
    r.onerror=e=>{if(e.error!=="aborted"&&e.error!=="no-speech")notify(e.error==="not-allowed"?"Allow microphone access to ask by voice.":"Voice input stopped.","error");};
    r.onend=()=>{state.recognition=null;state.listening=false;state.draft=text;render();if(text.trim())submit(text.trim(),state.mode||"auto");};
    r.start();
  },
  async "unlock-table"(el){
    const made=await api(`/${encode(state.workspace.route_id)}/access-requests`,{table:el.dataset.table,reason:`Asked: ${el.dataset.question}`.slice(0,300)});
    const turn=(state.turns||[]).map(e=>e.turn||e).find(x=>x.unlock?.table===el.dataset.table&&!x.unlocked);
    if(made.status==="approved"){
      if(turn)turn.unlocked="Added. Synapse is rebuilding the server";
      notify("Table added. Synapse is rebuilding this workspace's MCP server with --discover.");
      if(el.dataset.question)setTimeout(()=>submit(el.dataset.question,state.mode||"auto"),1500);
    } else {if(turn)turn.unlocked="Request sent to the owner";notify("Request sent to the workspace owner.");}
    render();
  },
  async "save-tool"(el){
    const entry=(state.turns||[]).find(e=>e.turn?.question_id===el.dataset.id), turn=entry?.turn;
    if(!turn?.plan)return;
    const name=prompt("Name this tool (for example: revenue by status). It appears in Claude and Cursor.",entry.question.slice(0,60));
    if(!name)return;
    const made=await api(`/${encode(state.workspace.route_id)}/saved-tools`,{name,question:entry.question,tool:turn.plan.tool,arguments:turn.plan.arguments||{}});
    notify(`Saved as ${made.slug}. Find it in Data & team → Synapse server & saved tools, and on the Knowledge page. Synapse is rebuilding the MCP server with --discover.`);
  },
  async "remove-tool"(el){await api(`/${encode(state.workspace.route_id)}/saved-tools/${encode(el.dataset.slug)}`,undefined,"DELETE");await refresh(false);notify("Saved tool removed; Synapse is rebuilding the server.");},
  async "remove-member"(el){await api(`/${encode(state.workspace.route_id)}/members/${encode(el.dataset.id)}`,undefined,"DELETE");await refresh(false);notify("Access removed.");},
  async "copy-link"(el){try{await navigator.clipboard.writeText(el.dataset.link);notify("Sign-up link copied.");}catch{notify("Select the link and copy it.","error");}},
  "hide-checklist"(){state.checklistHidden=true;try{localStorage.setItem(storageKey("checklist"),"hidden");}catch{}render();},
  "toggle-signup"(){signupMode=!signupMode;showLogin();document.querySelector('.login input')?.focus();},
  async "copy-config"(){const text=document.querySelector('[aria-label="MCP client configuration"]')?.textContent||"";try{await navigator.clipboard.writeText(text);notify("Configuration copied.");}catch{notify("Select the configuration and copy it.","error");}},
  choose(el){return submit(el.dataset.question,"auto");},
  suggest(el){state.draft=el.dataset.question;render();document.querySelector("#question")?.focus();},
  followup(el){if(!state.askBusy)submit(el.dataset.question,"auto");},
  new(){
    if(state.askBusy){notify("Wait for the current query to finish.","error");return;}
    state.thread=uid();memoryPut("thread",state.thread);state.turns=[];state.request=null;state.draft="";
    render();document.querySelector("#question")?.focus();
  },
  recover(){
    showDialog("Recover a conversation",`<p class="muted">Use a recovery code from this workspace. Access follows the original requester’s identity.</p><form id="recover-form" class="dialog-form"><label>Conversation code<input name="thread" value="" required maxlength="128" placeholder="Paste a conversation code"></label><p class="muted">Current code <code>${esc(state.thread)}</code></p><div class="dialog-actions">${button("Copy current code","copy-thread","copy")}<button class="btn primary">Recover conversation</button></div></form>`);
  },
  async "copy-thread"(){await navigator.clipboard.writeText(state.thread);notify("Conversation code copied.");},
  compare(){
    showDialog("Compare workspaces",`<form id="compare-form" class="dialog-form"><fieldset><legend>Choose two to four workspaces</legend>${state.session.workspaces.map(w=>`<label class="checkbox"><input type="checkbox" name="workspaces" value="${esc(w.route_id)}" ${w.route_id===state.workspace.route_id?"checked":""}> ${esc(labelWorkspace(w.id))}</label>`).join("")}</fieldset><label>Question<textarea name="question" maxlength="4000" rows="3" required placeholder="What would you like to compare?"></textarea></label><div class="dialog-actions"><button class="btn primary">Compare workspaces</button></div></form>`);
  },
  "retry-ask"(){if(state.request)return submit(state.request.question,state.request.mode,state.request);},
  async "chat-decision"(el){
    const {id,decision}=el.dataset;
    const entry=state.turns.find(row=>row.turn?.approval?.approval_id===id);
    if(!entry)return;
    const turn=await post(`approvals/${encode(id)}/conversation`,{thread_id:entry.turn.thread_id,decision},workspaceFor(entry.turn.workspace_id));
    integrateTurn(turn,entry.question);render({scroll:true});await refresh(false);
  },
  pin(el){
    const entry=getEntry(el.dataset.id);if(!entry?.question)return;
    const pins=loadPins().filter(p=>p.question!==entry.question);
    savePins([{question:entry.question,pinned_at:new Date().toISOString(),snapshot:entry.turn?.result?answerSnapshot(entry.turn):undefined},...pins]);
    render();notify("Pinned to the overview.");
  },
  unpin(el){savePins(loadPins().filter(p=>p.question!==el.dataset.question));render();notify("Unpinned.");},
  "run-pin"(el){return submit(el.dataset.question,"auto");},
  "schedule-report"(el){
    const entry=getEntry(el.dataset.id);if(!entry?.turn?.plan)return;
    const rows=entry.turn.result?.rows||[];
    const numeric=[...new Set(rows.flatMap(r=>r&&typeof r==="object"&&!Array.isArray(r)?Object.keys(r).filter(k=>typeof r[k]==="number"):[]))];
    showDialog("Schedule this report",`<form id="schedule-form" class="dialog-form" data-id="${esc(el.dataset.id)}"><p class="muted">Re-runs “${esc(entry.question)}” under your own access. If your access changes, the report follows it.</p><label>Frequency<select name="frequency"><option value="daily">Daily</option><option value="hourly">Hourly</option><option value="weekly">Weekly</option></select></label>${numeric.length?`<fieldset class="alert-fields"><legend>Alert (optional)</legend><label>When<select name="column"><option value="">No alert</option>${numeric.map(c=>`<option>${esc(c)}</option>`).join("")}</select></label><label>is<select name="op"><option value="gte">≥</option><option value="lte">≤</option><option value="gt">&gt;</option><option value="lt">&lt;</option></select></label><label>Threshold<input name="threshold" type="number" step="any" value="0"></label></fieldset>`:""}<div class="dialog-actions"><button class="btn primary">Schedule report</button></div></form>`);
  },
  async unsubscribe(el){
    await api(path(`subscriptions/${encode(el.dataset.id)}`),undefined,"DELETE");
    state.subscriptions=state.subscriptions.filter(s=>s.id!==el.dataset.id);render();notify("Scheduled report removed.");
  },
  "close-dialog"(){closeDialog();},
  tab(el){state.tabs={...(state.tabs||{}),[el.dataset.tabs]:el.dataset.tab};keepTyping(()=>render());},
  "toggle-conversations"(){state.hideConversations=!state.hideConversations;try{localStorage.setItem("synapseiq:hideConversations",state.hideConversations?"1":"");}catch{}render();},
  async "summarize-conversation"(el){
    el.closest("details")?.removeAttribute("open");
    const data=await get(`threads/${encode(el.dataset.thread)}`,state.workspace);
    showDialog(`Summary: ${el.dataset.title}`,`<div class="dialog-body summary">${summaryHtml(state,data.turns)}<div class="dialog-actions">${button("Open conversation","open-conversation","ask","primary",`data-thread="${esc(el.dataset.thread)}"`)}</div></div>`);
  },
  "b-pick"(el){
    const b=state.builder||(state.builder={step:1,picks:[]});
    const k=`${el.dataset.ws}|${el.dataset.table}`, at=b.picks.findIndex(p=>`${p.workspace}|${p.table}`===k);
    if(at>=0)b.picks.splice(at,1);
    else{
      const meta=(state.datasets?.sources||[]).find(x=>x.workspace===el.dataset.ws&&x.table===el.dataset.table);
      let alias=el.dataset.table.split(".").pop().replace(/[^a-z0-9]/g,"").slice(0,12)||"t";
      while(b.picks.some(p=>p.alias===alias))alias+=b.picks.length;
      b.picks.push({workspace:el.dataset.ws,table:el.dataset.table,alias,columns:(meta?.columns||[]).map(c=>c.name)});
    }
    b.preview=null;render();
  },
  "b-set"(el){const b=state.builder;b[el.dataset.k]=el.dataset.v;b.preview=null;render();},
  "b-step"(el){
    const b=state.builder;b.step=Number(el.dataset.step);
    if(b.step===3){
      b.combine=b.combine||"join";
      const outs=p=>p.agg?[p.agg.by,p.agg.as||`${p.agg.op}_${p.agg.col||"rows"}`]:p.columns;
      b.picks.forEach((p,i)=>{if(!i||p.join)return;
        const right=outs(p);const left=b.picks.slice(0,i).flatMap(q=>outs(q).map(c=>[q.alias,c]));
        const pair=left.find(([,c])=>right.includes(c)&&/_id$/.test(c))||left.find(([,c])=>right.includes(c))||left.find(([,c])=>right.some(r=>r.startsWith(c)||c.startsWith(r)));
        p.join={how:"left",left:pair?`${pair[0]}.${pair[1]}`:`${left[0][0]}.${left[0][1]}`,right:pair?(right.includes(pair[1])?pair[1]:right.find(r=>r.startsWith(pair[1])||pair[1].startsWith(r))):right[0]};});
    }
    if(b.step===4){b.name=b.name||b.picks.map(p=>p.table.split(".").pop()).join(" ").replace(/_/g," ").replace(/\b\w/g,c=>c.toUpperCase()).slice(0,40);render();return actions["b-preview"]();}
    render();
  },
  async "b-preview"(){
    const b=state.builder;b.preview=null;b.error=null;render();
    const spec=builderSpec(b);
    try{
      const preview=await api("/datasets/preview",{spec});
      b.entry={id:"builder",data:{spec,preview,planner:"builder"},local:{}};
      b.preview=preview;b.previewHtml=datasetPlanHtml(b.entry);
    }catch(error){b.error=error.message;}
    render();
  },
  async "dataset-create"(el){
    const e=state.turns.find(t=>t.id===el.dataset.entry)||(state.datasetDraft?.id===el.dataset.entry?state.datasetDraft:null)||(el.dataset.entry==="builder"?state.builder?.entry:null);if(!e)return;
    if(el.dataset.entry==="builder")e.data.spec={...builderSpec(state.builder)};
    const name=document.querySelector(`.dataset-name[data-entry="${el.dataset.entry}"] input`)?.value?.trim()||e.data.spec.name;
    el.disabled=true;el.querySelector("span")&&(el.querySelector("span").textContent="Building…");
    try{
      const made=await api("/datasets",{spec:{...e.data.spec,name}});
      state.session=await api("/session");setWorkspaceLabels(state.session.workspaces);
      if(el.dataset.entry==="builder"){state.builder={step:1,picks:[]};state.builderDone=made;render();}
      else fill(e,{title:`Built ${made.name}`,tone:"success",html:datasetBuiltHtml(made)});
      notify(`Dataset ${made.name} created.`);if(state.view==="datasets")refresh(false);
    }catch(error){el.disabled=false;notify(error.message,"error");}
  },
  async "dataset-open"(el){
    state.session=await api("/session");setWorkspaceLabels(state.session.workspaces);
    const w=state.session.workspaces.find(x=>x.id===el.dataset.workspace||x.route_id===el.dataset.workspace);
    if(!w){notify("That dataset isn't available yet. Try again in a moment.","error");return;}
    await chooseWorkspace(w.route_id);navigate("ask");
  },
  async "dataset-prepare"(el){
    state.session=await api("/session");setWorkspaceLabels(state.session.workspaces);
    const w=state.session.workspaces.find(x=>x.id===el.dataset.workspace||x.route_id===el.dataset.workspace);
    if(!w)return;
    await chooseWorkspace(w.route_id);navigate("ask");
    return submit("prepare this dataset for ML","auto");
  },
  async "prep-apply"(el){
    const e=state.turns.find(t=>t.id===el.dataset.entry);if(!e)return;
    el.disabled=true;
    try{
      const r=e.data.recipe;
      const out=await api(path("prepare",state.workspace),{table:r.table,target:r.target||null,exclude:r.columns.filter(c=>c.action==="drop"&&/asked/.test(c.why)).map(c=>c.name),test_share:r.test_share||20});
      fill(e,{title:"ML-ready data created",tone:"success",html:prepDoneHtml(out,state.workspace.id)});
      notify(`${out.table} created.`);
    }catch(error){el.disabled=false;notify(error.message,"error");}
  },
  "table-csv"(el){
    const w=state.session.workspaces.find(x=>x.id===el.dataset.workspace||x.route_id===el.dataset.workspace);
    const link=Object.assign(document.createElement("a"),{href:`/workspace/api/${encode(w?.route_id||el.dataset.workspace)}/csv?table=${encodeURIComponent(el.dataset.table)}`,download:""});
    link.click();notify("Download started.");
  },
  "recipe-download"(el){
    const w=state.session.workspaces.find(x=>x.id===el.dataset.workspace||x.route_id===el.dataset.workspace);
    const link=Object.assign(document.createElement("a"),{href:`/workspace/api/${encode(w?.route_id||el.dataset.workspace)}/recipe?table=${encodeURIComponent(el.dataset.table)}`,download:""});
    link.click();notify("Recipe downloaded.");
  },
  "dataset-delete"(el){
    showDialog("Delete dataset?",`<p>“${esc(el.dataset.name)}”, its prepared tables and its Synapse server will be removed for everyone. The databases it came from are not touched.</p><div class="dialog-actions">${button("Cancel","close-dialog","x")}${button("Delete dataset","confirm-dataset-delete","x","danger",`data-workspace="${esc(el.dataset.workspace)}"`)}</div>`);
  },
  async "confirm-dataset-delete"(el){
    const w=state.session.workspaces.find(x=>x.id===el.dataset.workspace||x.route_id===el.dataset.workspace);
    await api(`/datasets/${encode(w?.route_id||el.dataset.workspace)}`,undefined,"DELETE");
    closeDialog();state.session=await api("/session");setWorkspaceLabels(state.session.workspaces);
    if(state.workspace&&(state.workspace.id===el.dataset.workspace)){await chooseWorkspace(state.session.workspaces[0]?.route_id);}
    notify("Dataset deleted.");navigate("datasets");
  },
  "cmd-cancel"(el){const e=state.turns.find(t=>t.id===el.dataset.entry)||(state.datasetDraft?.id===el.dataset.entry?state.datasetDraft:null);if(e)fill(e.local&&e,{html:"<p>Cancelled. Nothing was changed.</p>",tone:null,title:null});},
  async "cmd-invite"(el){
    await api(`/${encode(state.workspace.route_id)}/members`,{email:el.dataset.email,role:el.dataset.role});
    const e=state.turns.find(t=>t.id===el.dataset.entry);
    if(e)fill(e,{title:"Invite sent",tone:"success",html:`<p><b>${esc(el.dataset.email)}</b> can sign up at <code>${esc(location.origin)}/</code> and lands here as ${esc(el.dataset.role)}.</p>`});
    notify("Invitation added.");
  },
  "answer-style"(el){state.answerStyle=el.dataset.style;try{localStorage.setItem(storageKey("answerStyle2"),state.answerStyle);localStorage.setItem("synapseiq:answerStyle",state.answerStyle);}catch{}state.turns.forEach(e=>delete e.style);keepTyping(()=>render());},
  "toggle-style"(el){const entry=getEntry(el.dataset.id);if(!entry)return;entry.style=(entry.style||state.answerStyle||"text")==="text"?"table":"text";keepTyping(()=>render());},
  async "copy-answer"(el){
    const entry=getEntry(el.dataset.id);if(!entry)return;
    const text=`${entry.question}\n${Array.isArray(entry.turn?.result?.rows||entry.turn?.result?.predictions)?narrate(entry.turn):(entry.turn?.answer||"")}`;
    try{await navigator.clipboard.writeText(text);notify("Answer copied.");}catch{notify("Couldn't reach the clipboard. Select the text and copy it.","error");}
  },
  summarize(){
    showDialog("Conversation summary",`<div class="dialog-body summary">${summaryHtml(state)}<div class="dialog-actions">${button("Copy summary","copy-summary","copy")}${button("Download conversation","download-conversation","download","primary")}</div></div>`);
  },
  async "copy-summary"(){
    const text=document.querySelector(".summary")?.innerText.replace(/Copy summary[\s\S]*$/,"").trim()||"";
    try{await navigator.clipboard.writeText(text);notify("Summary copied.");}catch{notify("Select the summary and copy it.","error");}
  },
  "download-conversation"(){
    const title=(state.conversations||[]).find(c=>c.thread_id===state.thread)?.title||"SynapseIQ conversation";
    const blob=new Blob([toMarkdown(state.turns,title)],{type:"text/markdown;charset=utf-8"});
    const link=Object.assign(document.createElement("a"),{href:URL.createObjectURL(blob),download:`${title.replace(/[^a-z0-9]+/gi,"-").replace(/^-|-$/g,"").toLowerCase()||"conversation"}.md`});
    link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);notify("Conversation downloaded as Markdown.");
  },
  "open-conversation"(el){
    if(state.askBusy){notify("Wait for the current query to finish.","error");return;}
    if(el.dataset.thread!==state.thread)return pickThread(el.dataset.thread);
  },
  "rename-conversation"(el){
    showDialog("Rename conversation",`<form id="rename-form" class="dialog-form"><input type="hidden" name="thread" value="${esc(el.dataset.thread)}"><label>Name<input name="title" required maxlength="80" value="${esc(el.dataset.title)}"></label><div class="dialog-actions"><button class="btn primary">Save name</button></div></form>`);
    requestAnimationFrame(()=>document.querySelector('#rename-form input[name="title"]')?.select());
  },
  async "pin-conversation"(el){
    await post(`conversations/${encode(el.dataset.thread)}`,{pinned:el.dataset.pinned==="1"});
    notify(el.dataset.pinned==="1"?"Pinned to the top.":"Unpinned.");loadConversations();
  },
  "delete-conversation"(el){
    showDialog("Delete conversation?",`<p>“${esc(el.dataset.title)}” and its answers will be removed from your list. Audit records are kept for compliance.</p><div class="dialog-actions">${button("Cancel","close-dialog","x")}${button("Delete conversation","confirm-delete-conversation","x","danger",`data-thread="${esc(el.dataset.thread)}"`)}</div>`);
  },
  async "confirm-delete-conversation"(el){
    const thread=el.dataset.thread;
    await api(path(`conversations/${encode(thread)}`,state.workspace),undefined,"DELETE");
    closeDialog();notify("Conversation deleted.");
    if(thread===state.thread){state.thread=uid();memoryPut("thread",state.thread);state.turns=[];}
    await loadConversations();render();
  },
  "export-csv"(el){
    const entry=getEntry(el.dataset.id);const rows=entry?.turn?.result?.rows||entry?.turn?.result?.predictions;
    if(!Array.isArray(rows)||!rows.length)return;
    const blob=new Blob([toCsv(rows)],{type:"text/csv;charset=utf-8"});
    const link=Object.assign(document.createElement("a"),{href:URL.createObjectURL(blob),download:`synapseiq-${el.dataset.id}.csv`});
    link.click();setTimeout(()=>URL.revokeObjectURL(link.href),1000);notify("CSV downloaded.");
  },
  async "save-example"(el){
    const id=el.dataset.id, entry=getEntry(id);if(!entry)return;
    const r=entry.turn.result||{};
    const sql=(r.sql_statements?.length?r.sql_statements:[r.sql])[0];
    const out=await post("examples",{...runId(),question:entry.question,sql},workspaceFor(entry.turn.workspace_id));
    notify(out.proposal_ids?.length?"Sent to reviewers as a verified query proposal.":"Verified query suggestion recorded.");
  },
  async feedback(el){
    const id=el.dataset.id, entry=getEntry(id);if(!entry)return;
    if(el.dataset.rating==="1"){
      await post("feedback",{thread_id:entry.turn.thread_id,question_id:id,rating:1},workspaceFor(entry.turn.workspace_id));
      notify("Feedback recorded.");return;
    }
    showDialog("Suggest a correction",`<form id="feedback-form" class="dialog-form" data-id="${esc(id)}"><label>What should change?<textarea name="correction" required maxlength="4000" rows="4" placeholder="Describe the expected result or business rule."></textarea></label><div class="dialog-actions"><button class="btn primary">Save correction</button></div></form>`);
  },
  async report(el){
    const id=el.dataset.id, entry=getEntry(id);if(!entry)return;
    const url="/workspace/api"+path(`reports/${encode(id)}?thread_id=${encode(entry.turn.thread_id)}`,workspaceFor(entry.turn.workspace_id));
    const response=await fetch(url);
    if(!response.ok)throw new Error("The Power BI project could not be exported.");
    saveBlob(await response.blob(),`synapseiq-${id}.zip`);notify("Power BI project downloaded.");
  },
  servicenow(){
    showDialog("Reconcile ServiceNow decision",`<form class="dialog-form" id="servicenow-form"><label>Approval record ID<input name="sys_id" minlength="32" maxlength="32" pattern="[a-f0-9]{32}" required autocomplete="off"></label><div class="dialog-actions"><button class="btn primary">Reconcile decision</button></div></form>`);
  },
  close(){closeDialog();},
};

document.addEventListener("click",async event=>{
  const target=event.target.closest("[data-action]");
  if(!target||!actions[target.dataset.action]||target.disabled)return;
  if(target.tagName==="BUTTON") target.disabled=true;
  try{await actions[target.dataset.action](target);}catch(error){reportError(error);}
  finally{if(target.tagName==="BUTTON")target.disabled=false;}
});
document.addEventListener("change",event=>{
  const el=event.target;if(!el.dataset?.b||!state.builder)return;
  const b=state.builder,i=Number(el.dataset.i),p=b.picks[i];
  const k=el.dataset.b;
  if(k==="col"){p.columns=el.checked?[...new Set([...p.columns,el.value])]:p.columns.filter(c=>c!==el.value);}
  else if(k==="agg"){const meta=(state.datasets?.sources||[]).find(x=>x.workspace===p.workspace&&x.table===p.table);const num=meta?.columns.find(c=>["numeric","integer","bigint","double precision","real"].includes(c.type)&&!/_id$/.test(c.name));const earlier=new Set(b.picks.slice(0,i).flatMap(q=>q.agg?[q.agg.by]:q.columns));p.agg=el.checked?{by:(meta?.columns.find(c=>/_id$/.test(c.name)&&earlier.has(c.name))||meta?.columns.find(c=>earlier.has(c.name))||meta?.columns.find(c=>/_id$/.test(c.name))||meta?.columns[0])?.name,op:"sum",col:num?.name||"",as:num?(/^total/.test(num.name)?`${p.alias}_${num.name}`:`total_${num.name}`):"row_count"}:null;}
  else if(k.startsWith("agg_")){p.agg[k.slice(4)]=el.value;if(k==="agg_op"&&el.value==="count"){p.agg.col="";}if(k!=="agg_as")p.agg.as=`${p.agg.op==="sum"?"total":p.agg.op}_${p.agg.col||"rows"}`;}
  else if(["how","left","right"].includes(k)){p.join={...(p.join||{}),[k]:el.value};}
  else if(k==="key"){b.key=el.value;}
  else if(k==="key_col"){b.key_col=el.value;b.key="natural";}
  else if(k==="name"){b.name=el.value;return;}
  b.preview=null;render();
});
document.addEventListener("input",event=>{
  if(event.target.id==="question")state.draft=event.target.value;
  if(event.target.id==="asset-search")applyFilters();
  if(event.target.id==="doc-search"){state.docQuery=event.target.value;const pos=event.target.selectionStart;render();const box=document.querySelector("#doc-search");box?.focus();box?.setSelectionRange(pos,pos);}
  if(event.target.id==="conversation-search"){state.conversationQuery=event.target.value;clearTimeout(conversationTimer);conversationTimer=setTimeout(()=>loadConversations(),250);}
});
document.addEventListener("change",event=>{
  const field=event.target;
  if(field.dataset?.pageSize){state.pages[field.dataset.pageSize]={n:0,size:Number(field.value)};paginate();return;}
  if(field.id==="workspace"){
    closeDialog();
    chooseWorkspace(field.value).catch(reportError);
  }else if(field.id==="schema-filter")applyFilters();
  else if(field.id==="tool-variant"&&toolControl){
    toolControl.index=Number(field.value);
    const tool=toolControl.tool;
    showDialog(word(tool.name),toolForm(tool,toolControl.index));
    document.querySelector("#tool-variant")?.focus();
  }else if(field.name==="mode")state.mode=field.value;
  else if(field.name==="contribute")state.optIn=field.checked;
});
document.addEventListener("keydown",event=>{
  if(event.key==="Enter"&&!event.shiftKey&&!event.isComposing&&event.target.id==="question"){
    event.preventDefault();event.target.form.requestSubmit();
  }
  if(event.key==="Escape"&&state.mobile&&!modal.open){state.mobile=false;render();}
});
document.addEventListener("submit",async event=>{
  const form=event.target;
  if(!["ask-form","login-form","signup-form","tool-form","recover-form","compare-form","feedback-form","servicenow-form","schedule-form","token-form","source-form","invite-form","rename-form","dataset-form","csv-form"].includes(form.id))return;
  event.preventDefault();
  const data=new FormData(form), submitter=event.submitter;
  if(submitter) submitter.disabled=true;
  try{
    if(form.id==="login-form"){
      const response=await fetch("/chat/login",{method:"POST",body:new URLSearchParams(data)});
      if(!response.ok)throw new Error(accounts?"Email or password is incorrect.":"Check the fixture role and password.");
      await boot();return;
    }
    if(form.id==="signup-form"){
      try{await api("/signup",{email:String(data.get("username")||""),password:String(data.get("password")||""),name:String(data.get("name")||"")});}
      catch(error){showLogin(error.message);return;}
      const response=await fetch("/chat/login",{method:"POST",body:new URLSearchParams({username:data.get("username"),password:data.get("password")})});
      signupMode=false;
      if(!response.ok){showLogin("Account created. Sign in to continue.");return;}
      await boot();notify("Welcome to SynapseIQ.");return;
    }
    if(form.id==="source-form"){
      const made=await api("/sources",{name:String(data.get("name")||"").trim(),url:String(data.get("url")||"").trim(),schemas:String(data.get("schemas")||"")});
      state.session=await api("/session");setWorkspaceLabels(state.session.workspaces);
      await chooseWorkspace(state.session.workspaces.find(w=>w.id===made.workspace)?.route_id);
      const hidden=Object.values(made.pii).flat().length;
      notify(`Connected ${made.name}: ${made.tables} tables${hidden?`, ${hidden} personal columns withheld`:""}.`);
      navigate("ask");return;
    }
    if(form.id==="invite-form"){
      const made=await api(`/${encode(state.workspace.route_id)}/members`,{email:String(data.get("email")||""),role:String(data.get("role")||"analyst")});
      notify(`Invited ${made.email}. They get access when they sign up with that address.`);form.reset();await refresh(false);return;
    }
    if(form.id==="token-form"){
      const made=await api("/tokens",{name:String(data.get("name")||"").trim(),days:Number(data.get("days")||30)});
      state.newToken=made;await refresh(false);notify("Access token created. Copy it now.");return;
    }
    if(form.id==="ask-form"){await submit(String(data.get("question")||""),String(data.get("mode")||"auto"));return;}
    if(form.id==="tool-form"&&toolControl){
      const {tool,index}=toolControl;
      await executeTool(tool.name,schemaValues(toolShape(tool,index),data));return;
    }
    if(form.id==="dataset-form"){
      const request=String(data.get("request")||"").trim();
      const out=await api("/datasets/plan",{request});
      state.datasetDraft={id:uid(),data:out,local:{}};state.datasetDraft.local.html=datasetPlanHtml(state.datasetDraft);
      render();return;
    }
    if(form.id==="csv-form"){
      const file=data.get("file");
      if(!file||!file.size)throw new Error("Choose a CSV file.");
      if(file.size>20*1024*1024)throw new Error("CSV files up to 20 MB.");
      const made=await api("/datasets/csv",{name:String(data.get("name")||"").trim(),csv:await file.text(),key:String(data.get("key")||"").trim()||null});
      state.session=await api("/session");setWorkspaceLabels(state.session.workspaces);
      const host=form.closest(".local-answer");
      const e=host?state.turns.find(t=>t.local&&host.contains(form)&&t.local.html.includes('id="csv-form"')):null;
      if(e)fill(e,{title:`Uploaded ${made.name}`,tone:"success",html:datasetBuiltHtml(made)});
      else{state.csvDone=made;form.reset();}
      notify(`Dataset ${made.name} created from the CSV.`);if(state.view==="datasets")refresh(false);
      return;
    }
    if(form.id==="rename-form"){
      await post(`conversations/${encode(String(data.get("thread")))}`,{title:String(data.get("title")||"").trim()});
      closeDialog();notify("Conversation renamed.");await loadConversations();return;
    }
    if(form.id==="recover-form"){
      if(state.askBusy)throw new Error("Wait for the current query to finish.");
      const thread=String(data.get("thread")).trim();
      if(!/^[a-zA-Z0-9_.:-]{1,128}$/.test(thread))throw new Error("Enter a valid conversation code.");
      const out=await post(`threads/${encode(thread)}/recover`,{});
      if(!out.turn)throw new Error("No conversation was found for this code.");
      state.thread=thread;memoryPut("thread",thread);state.turns=[];state.request=null;
      closeDialog();navigate("ask");await loadHistory();notify("Conversation recovered.");return;
    }
    if(form.id==="compare-form"){
      const workspaces=data.getAll("workspaces");
      if(workspaces.length<2||workspaces.length>4)throw new Error("Choose two to four distinct workspaces.");
      const current=epoch,question=String(data.get("question")).trim();
      // A federated run gets its own conversation ID to preserve the active chat.
      const out=await api("/compare",{workspaces,question,thread_id:uid(),request_id:uid()});
      if(current!==epoch)return;
      closeDialog();
      out.turns.forEach(turn=>{integrateTurn(turn,question);const e=getEntry(turn.question_id);if(e)e.style="table";});  // side by side reads best as tables
      navigate("ask");return;
    }
    if(form.id==="schedule-form"){
      const id=form.dataset.id,entry=getEntry(id);
      if(!entry)throw new Error("That answer is unavailable.");
      const column=String(data.get("column")||"");
      const body={thread_id:entry.turn.thread_id,question_id:id,frequency:String(data.get("frequency")),
        alert:column?{column,op:String(data.get("op")),threshold:Number(data.get("threshold"))}:null};
      const created=await post("subscriptions",body,workspaceFor(entry.turn.workspace_id));
      state.subscriptions=[created,...state.subscriptions.filter(s=>s.id!==created.id)];
      closeDialog();notify(created.last_run?.triggered?"Report scheduled. The alert is already triggered.":"Report scheduled.");return;
    }
    if(form.id==="feedback-form"){
      const id=form.dataset.id,entry=getEntry(id);
      if(!entry)throw new Error("That answer is unavailable.");
      await post("feedback",{thread_id:entry.turn.thread_id,question_id:id,rating:-1,correction:String(data.get("correction")).trim()},workspaceFor(entry.turn.workspace_id));
      closeDialog();notify("Correction saved.");return;
    }
    if(form.id==="servicenow-form"){
      await api("/servicenow/decision",{sys_id:data.get("sys_id")});closeDialog();notify("ServiceNow decision reconciled.");
    }
  }catch(error){
    if(form.id==="login-form")document.querySelector("#auth-error").textContent=error.message;
    else if(form.id==="tool-form"&&form.querySelector(".form-error"))form.querySelector(".form-error").textContent=error.message;
    else reportError(error);
  }finally{if(submitter)submitter.disabled=false;}
});
async function boot(){
  try{state.doc=localStorage.getItem("synapseiq:doc")||undefined;}catch{}
  const requestedView=location.hash.slice(1);
  state.view=Object.hasOwn(views,requestedView)?requestedView:"overview";
  try {const config=await api("/config");fixture=config.fixture;accounts=config.accounts?config:null;state.accountsMode=!!accounts;}
  catch(error){root.innerHTML=`<main id="main" class="page">${empty("Workspace unavailable",error.message,"info")}<a href="/" class="btn secondary">Try again</a></main>`;return;}
  try{state.session=await api("/session");setWorkspaceLabels(state.session.workspaces);}
  catch(error){showLogin(error.status===401?"":error.message);return;}
  let previous=null;
  try{previous=sessionStorage.getItem("synapseiq.lastWorkspace");}catch{}
  await chooseWorkspace(previous);
}
window.addEventListener("hashchange",()=>{
  const view=location.hash.slice(1);
  if(state.session&&view!=="main")navigate(Object.hasOwn(views,view)?view:"overview");
});
setInterval(()=>{if(state.session&&!document.hidden&&!modal.open&&!state.askBusy&&["overview","catalog","models","approvals","jobs","activity"].includes(state.view))refresh(false);},25000);
boot().catch(reportError);

// Number provenance: show where the hovered or focused number came from in the line under its table.
for (const type of ["mouseover","focusin"]) document.addEventListener(type,e=>{
  const cell=e.target.closest?.("td[data-origin]"), id=cell?.getAttribute("aria-describedby");
  const box=id&&document.getElementById(id);
  if(!box)return;
  box.textContent=cell.dataset.origin;box.classList.add("origin-box");box.classList.remove("muted");
  const turn=(state.turns||[]).map(e=>e.turn||e).find(x=>`origin-${x.question_id}`===id);
  if(turn)turn._origin=cell.dataset.origin;  // survives background re-renders
});
