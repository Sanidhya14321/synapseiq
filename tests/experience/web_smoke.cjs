const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const { resolve, join } = require("node:path");
const { chromium } = require(resolve(process.env.SYNAPSEIQ_PLAYWRIGHT_MODULE || "ui/.state/browser/node_modules/playwright"));
const base = process.env.SYNAPSEIQ_CHAT_URL || "http://127.0.0.1:8002";
const backend = process.env.SYNAPSEIQ_TEST_BACKEND_URL || "http://127.0.0.1:8000";
const evidence = process.env.SYNAPSEIQ_WEB_SCREENSHOTS;
const password = process.env.SYNAPSEIQ_FIXTURE_UI_PASSWORD || "local-demo";

async function signIn(page, role) {
  await page.goto(base);
  await page.getByRole("combobox", { name: "Fixture role" }).selectOption(role);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("heading", { name: "Workspace overview" }).waitFor();
}
async function route(page, name) {
  await page.getByRole("navigation").getByRole("button", { name, exact: true }).click();
  await page.getByRole("heading", { name, level: 1, exact: true }).waitFor();
}
async function ask(page, question) {
  await page.getByRole("textbox", { name: "Ask a question", exact: true }).fill(question);
  await page.getByRole("button", { name: "Send question" }).click();
  const answer = page.locator(".turn").last().locator(".answer:not(.waiting)");
  await answer.waitFor();
  return answer;
}
async function screenshot(page, name) {
  if (evidence) await page.screenshot({path:join(evidence,name),fullPage:true});
}

async function main() {
  const browser = await chromium.launch({channel:"chrome",headless:true});
  try {
    const desktop = await browser.newContext({viewport:{width:1440,height:1000},acceptDownloads:true});
    await desktop.addInitScript(() => localStorage.setItem("synapseiq:answerStyle", "table"));  // checks read the table
    const page = await desktop.newPage();
    const errors=[];page.on("pageerror", error=>errors.push(error.message));
    assert.equal((await page.request.get(base+"/workspace/api/retail/catalog")).status(),401);
    await signIn(page,"reviewer");
    await screenshot(page,"workspace-overview.png");
    assert.equal((await page.request.post(base+"/workspace/api/retail/ask",{data:{}})).status(),403);
    assert.equal((await page.request.post(base+"/workspace/api/retail/ask",{
      headers:{Origin:"https://untrusted.invalid","X-SynapseIQ-UI":"1"},
      data:{question:"Count orders",thread_id:"browser-cross-origin",request_id:"browser-cross-origin"},
    })).status(),403);

    await route(page,"Data catalog");
    const eventId=randomUUID();
    const published=await page.request.post(backend+"/admin/refresh",{
      headers:{Authorization:"Bearer dev-notifier","X-Correlation-ID":eventId},
      data:{workspace_id:"retail",event_id:eventId,source_run_id:eventId,correlation_id:eventId,
        event_type:"dataset.published",asset:{id:"curated.returns_nov",kind:"dataset",schema:"curated",name:"returns_nov"}},
    });
    assert.equal(published.status(),200);
    await page.getByRole("button",{name:"Refresh catalog"}).click();
    await page.getByRole("button",{name:"Describe curated.returns_nov"}).waitFor();
    await page.getByRole("searchbox",{name:"Search datasets"}).fill("order_facts");
    await page.getByRole("button",{name:"Describe curated.order_facts"}).click();
    await page.getByRole("table",{name:"Dataset schema"}).waitFor();
    await page.getByRole("button",{name:"Preview rows"}).click();
    await page.getByRole("table",{name:"Query results"}).waitFor();
    await page.getByRole("button",{name:"New conversation"}).click();
    // Starter questions come from the caller's catalog and are checked against the planner.
    await page.locator(".suggestions button").filter({hasText:/^Count /}).first().waitFor();
    const answer = await ask(page,"What is the return rate by category?");
    await answer.getByRole("columnheader",{name:"Return rate"}).waitFor();
    await answer.getByText("SQL statements",{exact:true}).click();
    await answer.locator("pre").filter({hasText:"SELECT"}).waitFor();
    await answer.getByText("Sources, lineage & audit",{exact:true}).click();
    await answer.getByRole("table",{name:"Answer sources"}).waitFor();
    await screenshot(page,"workspace-query.png");
    const filePromise=page.waitForEvent("download");
    await answer.locator(".more-actions:not([open]) summary").last().click().catch(()=>{});
    await answer.getByRole("button",{name:"Power BI project"}).click();
    const file=await filePromise;assert.match(file.suggestedFilename(),/\.zip$/);
    const csvPromise=page.waitForEvent("download");
    await answer.getByRole("button",{name:"Export CSV"}).click();
    const csv=await csvPromise;assert.match(csv.suggestedFilename(),/\.csv$/);
    assert.match(require("fs").readFileSync(await csv.path(),"utf8"),/^[^\r\n]*,[^\r\n]*\r\n/);
    await answer.locator(".sql-explanation").filter({hasText:/^\s*Reads /}).waitFor();
    await answer.locator(".more-actions:not([open]) summary").last().click().catch(()=>{});
    await answer.getByRole("button",{name:"Pin",exact:true}).click();
    await page.getByText("Pinned to the overview.",{exact:true}).waitFor();
    assert.ok((await page.evaluate(()=>Object.keys(localStorage).filter(k=>k.startsWith("synapseiq:pins:")).map(k=>localStorage.getItem(k)).join(""))).includes("eturn rate"));
    await answer.locator(".more-actions:not([open]) summary").last().click().catch(()=>{});
    await answer.getByRole("button",{name:"Schedule",exact:true}).click();
    const scheduleForm=page.locator("#schedule-form");
    await scheduleForm.locator('select[name="column"]').selectOption({index:1});
    await scheduleForm.locator('select[name="op"]').selectOption("gte");
    await scheduleForm.locator('input[name="threshold"]').fill("0");
    await scheduleForm.getByRole("button",{name:"Schedule report"}).click();
    await page.getByText("Report scheduled. The alert is already triggered.",{exact:true}).waitFor();
    await answer.getByRole("button",{name:"Helpful"}).click();
    await page.getByText("Feedback recorded.",{exact:true}).waitFor();
    await answer.getByRole("button",{name:"Correct answer"}).click();
    await page.getByLabel("What should change?").fill("Use returned orders as the numerator.");
    await page.getByRole("button",{name:"Save correction"}).click();
    await page.getByText("Correction saved.",{exact:true}).waitFor();
    await page.reload();
    await page.getByRole("columnheader",{name:"Return rate"}).waitFor();

    await page.getByRole("navigation").getByRole("button",{name:"Overview",exact:true}).click();
    await page.getByRole("heading",{name:"Workspace overview"}).waitFor();
    const reports=page.locator(".report-list .report-item").filter({hasText:/return rate/i});
    await reports.first().waitFor();
    await reports.first().locator(".badge").filter({hasText:/alert/i}).waitFor();
    await page.locator(".pin-list").getByRole("button",{name:/return rate/i}).first().waitFor();
    // Change attribution: age the pinned snapshot (other numbers, earlier data run), re-run it, expect a data-attributed change.
    await page.evaluate(()=>{for(const k of Object.keys(localStorage).filter(k=>k.startsWith("synapseiq:pins:"))){const pins=JSON.parse(localStorage.getItem(k));for(const p of pins)if(p.snapshot){p.snapshot.rows=p.snapshot.rows.map(r=>Object.fromEntries(Object.entries(r).map(([c,v])=>[c,typeof v==="number"?v*0.9:v])));p.snapshot.source_run="earlier-run";}localStorage.setItem(k,JSON.stringify(pins));}});
    await page.reload();await page.getByRole("heading",{name:"Workspace overview"}).waitFor();
    await page.locator(".pin-list").getByRole("button",{name:/return rate/i}).first().click();
    const changed=page.getByRole("region",{name:"What changed since pinned"}).last();
    await changed.getByText(/New data was loaded since you pinned it/).waitFor();
    await changed.getByRole("table",{name:"Changed values"}).waitFor();
    if(evidence) await page.screenshot({path:`${evidence}/answer-change.png`});
    await route(page,"Data catalog");
    await page.getByRole("button",{name:"Run read-only SQL"}).click();
    await page.getByLabel("SQL",{exact:true}).fill("SELECT COUNT(order_id) AS order_total FROM curated.orders");
    await page.getByRole("button",{name:"Run operation"}).click();
    await page.getByRole("columnheader",{name:"Order total"}).waitFor();

    await route(page,"Models");
    await page.getByRole("button",{name:"Run prediction"}).click();
    await page.getByLabel("Category",{exact:true}).fill("Electronics");
    await page.getByLabel("Order amount",{exact:true}).fill("240");
    await page.getByLabel("Region",{exact:true}).fill("South");
    await page.getByRole("button",{name:"Run operation"}).click();
    await page.getByRole("columnheader",{name:"Return probability"}).waitFor();

    // Requester and approver use separate cookie sessions. Resume executes only after the decision.
    const operator=await browser.newPage();
    await signIn(operator,"operator");
    await route(operator,"Models");
    await operator.getByRole("button",{name:"Check drift"}).click();
    await operator.getByLabel("Table ref").selectOption("curated.order_facts");
    await operator.getByRole("button",{name:"Run operation"}).click();
    await operator.getByRole("heading",{name:"Approval required"}).waitFor();
    assert.equal(await operator.getByRole("button",{name:"Approve",exact:true}).count(),0);
    await route(page,"Approvals");
    await page.getByRole("button",{name:"Review",exact:true}).first().click();
    await page.getByRole("dialog").getByRole("button",{name:"Approve",exact:true}).click();
    await page.getByText("Request approved.",{exact:true}).waitFor();
    await operator.getByRole("button",{name:"Check decision & resume"}).click();
    await operator.locator(".answer > .detail-list").getByText("Job ID",{exact:true}).waitFor();
    await route(operator,"Pipelines & jobs");
    await operator.getByRole("table",{name:"Job history"}).waitFor();
    await operator.getByRole("table",{name:"Job history"}).getByRole("button",{name:"Check status"}).first().click();
    await operator.getByText("Drift detected",{exact:true}).waitFor();

    await route(page,"Pipelines & jobs");
    await page.getByRole("button",{name:/^Run pipeline/}).click();
    await page.getByRole("button",{name:"Run operation"}).click();
    await page.getByRole("heading",{name:"Approval required"}).waitFor();
    await page.getByRole("button",{name:"Approve",exact:true}).click();
    await page.locator(".turn").last().locator(".answer > .detail-list").getByText("Job ID",{exact:true}).waitFor();
    await route(page,"Pipelines & jobs");
    await page.getByRole("button",{name:/^Author pipeline/}).click();
    await page.getByLabel("Hour UTC").fill("8");
    await page.getByLabel("Minute UTC").fill("30");
    await page.getByLabel("Action",{exact:true}).selectOption("validate");
    await page.getByRole("button",{name:"Run operation"}).click();
    await page.getByRole("heading",{name:"Approval required"}).waitFor();
    await page.getByRole("button",{name:"Decline",exact:true}).click();
    await page.locator(".turn").last().getByText("Declined",{exact:true}).waitFor();

    await route(page,"Pipelines & jobs");
    await page.getByRole("button",{name:/^Write back/}).click();
    await page.getByLabel("Order ID").fill("101");
    await page.getByLabel("Region",{exact:true}).selectOption("South");
    await page.getByLabel("Decision",{exact:true}).selectOption("reviewed");
    await page.getByRole("button",{name:"Run operation"}).click();
    await page.getByRole("heading",{name:"Approval required"}).waitFor();
    await page.getByRole("button",{name:"Decline",exact:true}).click();
    await page.locator(".turn").last().getByText("Declined",{exact:true}).waitFor();

    await route(page,"Curator");
    await page.getByRole("button",{name:"Semantic packs"}).click();
    const pack=page.getByRole("heading",{name:"Retail analytics"}).locator("../..");
    await pack.getByRole("button",{name:"Stage for review"}).click();
    await page.getByText("Pack staging completed.",{exact:true}).waitFor();
    await page.getByRole("button",{name:"Proposals",exact:true}).click();
    // Protected view: no Approve before rehearsal; rehearsal runs privately and records the stager.
    const viewCard=page.locator(".list-card").filter({hasText:/net.by.region/i}).filter({hasText:/Pending|Ready/i}).first();
    await viewCard.getByRole("button",{name:"Details",exact:true}).click();
    const viewDialog=page.getByRole("dialog");
    assert.equal(await viewDialog.getByRole("button",{name:"Approve",exact:true}).count(),0);
    await viewDialog.getByText(/rehearsed privately against an independent oracle/).waitFor();
    await viewDialog.getByRole("button",{name:"Rehearse",exact:true}).click();
    await page.getByText("Rehearsal passed. Ready for a different reviewer.",{exact:true}).waitFor({timeout:60_000});
    await viewCard.getByRole("button",{name:"Details",exact:true}).click();
    await viewDialog.getByText(/Rehearsal passed — 11\/11 cases through synapseiq_governed/).waitFor();
    await viewDialog.getByRole("table",{name:"Rehearsal cases"}).getByText("North 102.50, South 87.00").first().waitFor();
    await viewDialog.getByText(/a different reviewer must approve/).waitFor();
    await page.keyboard.press("Escape");
    await page.locator(".list-card").filter({hasText:"Pending"}).filter({hasNotText:/net.by.region/i}).first().getByRole("button",{name:"Details",exact:true}).click();
    await page.getByRole("dialog").getByRole("button",{name:"Approve",exact:true}).click();
    await page.getByText("Proposal review completed.",{exact:true}).waitFor({timeout:80_000});
    await page.getByRole("button",{name:"Evaluation history"}).click();
    await page.getByRole("table",{name:"Evaluation history"}).waitFor();
    await page.getByRole("button",{name:"Automation",exact:true}).click();
    await page.getByRole("heading",{name:"Insight digest"}).locator("../..").getByRole("button",{name:"Run now"}).click();
    await page.getByText("Digest completed.",{exact:true}).waitFor();
    await route(page,"Activity");
    await page.getByText(/insight digest/i).first().waitFor();
    await page.getByRole("table",{name:"Audit trail"}).waitFor();
    await route(page,"Integrations");
    await page.getByRole("heading",{name:"Power BI"}).waitFor();
    // Personal access token + MCP client config for the Synapse-generated server.
    await page.getByLabel("Token name").fill("Smoke test client");
    await page.getByRole("button",{name:"Create token"}).click();
    const config=page.getByLabel("MCP client configuration");
    await config.waitFor();
    const configured=JSON.parse(await config.textContent()).mcpServers.synapseiq;
    assert.deepEqual(configured.args,["-m","agent.synapse_stdio"]);
    assert.match(configured.env.SYNAPSEIQ_TOKEN,/^siq_pat_/);
    await page.getByRole("button",{name:"Done"}).click();
    await page.getByRole("button",{name:"Revoke Smoke test client"}).click();
    await page.getByText("Access token revoked.",{exact:true}).waitFor();

    // Workspace commands in chat: answered locally, data questions still go to the planner.
    await route(page,"Ask Synapse");
    const help=await ask(page,"help");
    await help.getByText("What you can do from the chat",{exact:true}).waitFor();
    const knows=await ask(page,"knowledge");
    await knows.getByText("What this workspace knows",{exact:true}).waitFor();
    assert.match(await knows.innerText(),/Tables/);
    const invite=await ask(page,"invite nobody@example.com as analyst");
    await invite.getByRole("button",{name:"Cancel"}).click();
    await page.getByText("Cancelled. Nothing was changed.",{exact:true}).waitFor();

    const federation=await browser.newPage();
    await signIn(federation,"federated");
    await route(federation,"Ask Synapse");
    await federation.getByRole("button",{name:"Compare workspaces",exact:true}).click();
    await federation.getByRole("checkbox",{name:"Warehouse"}).check();
    await federation.getByRole("dialog").getByRole("textbox",{name:"Question"}).fill("Count orders");
    await federation.getByRole("dialog").getByRole("button",{name:"Compare workspaces",exact:true}).click();
    await federation.getByRole("table",{name:"Query results"}).nth(1).waitFor();

    const mobile=await browser.newPage({viewport:{width:390,height:844},isMobile:true,deviceScaleFactor:1});
    await signIn(mobile,"south");
    await screenshot(mobile,"workspace-mobile.png");
    assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth),390);
    assert.deepEqual((await (await mobile.request.get(base+"/workspace/api/retail/approvals")).json()).approvals,[]);
    await mobile.getByRole("button",{name:"Toggle navigation"}).click();
    await route(mobile,"Ask Synapse");
    const unclear=await ask(mobile,"How are we doing?");
    const choice=unclear.getByRole("group",{name:"Did you mean"}).getByRole("button").first();
    await choice.waitFor(); await choice.click();
    await mobile.locator(".turn").last().locator(".answer:not(.waiting)").getByLabel("Access applied").waitFor();
    const south=await ask(mobile,"Count orders");
    // A new browser defaults to readable answers: the sentence states the number, the table is one click away.
    assert.match(await south.locator(".narrative").innerText(),/\b6\b/);
    await south.getByText(/Show the table/).click();
    await south.getByRole("cell",{name:"6",exact:true}).waitFor();
    await south.getByLabel("Access applied").getByText("Only Region = South",{exact:true}).waitFor();
    const denied=await ask(mobile,"Show all customer emails");
    await denied.getByText("Denied",{exact:true}).waitFor();
    assert.equal(await denied.getByRole("table").count(),0);
    await mobile.getByRole("button",{name:"Toggle navigation"}).click();
    await mobile.getByRole("button",{name:"Sign out"}).click();
    await mobile.getByRole("button",{name:"Sign in",exact:true}).waitFor();
    assert.deepEqual(errors,[]);
    console.log("Web workspace passed: sign-in and scoping, catalog, queries and provenance, feedback and export, model scoring, approval/resume, jobs, Curator evaluation and digest, audit, federation, and mobile navigation.");
  } finally {
    await browser.close();
  }
}
main().catch(error=>{console.error(error);process.exitCode=1;});
