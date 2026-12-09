// Silent, captioned walkthrough video of the fixture stack (no audio). Run via automation/record_demo.sh.
const { resolve, join } = require("node:path");
const fs = require("node:fs");
const { chromium } = require(resolve(process.env.SYNAPSEIQ_PLAYWRIGHT_MODULE || "ui/.state/browser/node_modules/playwright"));
const base = process.env.SYNAPSEIQ_CHAT_URL, out = process.env.DEMO_VIDEO_DIR, password = "local-demo";
const pause = ms => new Promise(r => setTimeout(r, ms));

async function caption(page, text, ms = 3500) {
  await page.evaluate(t => {
    let el = document.getElementById("demo-caption");
    if (!el) { el = document.createElement("div"); el.id = "demo-caption"; document.body.appendChild(el);
      Object.assign(el.style, {position:"fixed",left:"50%",bottom:"28px",transform:"translateX(-50%)",zIndex:99999,
        background:"rgba(15,23,42,.92)",color:"#fff",font:"600 20px/1.35 system-ui,sans-serif",padding:"14px 22px",
        borderRadius:"12px",maxWidth:"80%",textAlign:"center",boxShadow:"0 8px 30px rgba(0,0,0,.35)",pointerEvents:"none"}); }
    el.textContent = t;
  }, text);
  await pause(ms);
}
async function signIn(page, role) {
  await page.goto(base);
  await caption(page, `Sign in as "${role}" (fixture identity, synthetic data)`, 2000);
  await page.getByRole("combobox", { name: "Fixture role" }).selectOption(role);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("heading", { name: "Workspace overview" }).waitFor();
}
async function route(page, name) {
  await page.getByRole("navigation").getByRole("button", { name, exact: true }).click();
  await page.getByRole("heading", { name, level: 1, exact: true }).waitFor();
}
async function ask(page, q) {
  await page.getByRole("textbox", { name: "Ask a question", exact: true }).fill(q);
  await page.getByRole("button", { name: "Send question" }).click();
  const a = page.locator(".turn").last().locator(".answer:not(.waiting)"); await a.waitFor({timeout:60_000}); return a;
}
async function session(browser, role, fn) {
  const ctx = await browser.newContext({viewport:{width:1440,height:900},recordVideo:{dir:out,size:{width:1440,height:900}}});
  await ctx.addInitScript(() => localStorage.setItem("synapseiq:answerStyle", "table"));  // checks read the table
  const page = await ctx.newPage(); await page.route("**/*", r => r.continue());
  try { await signIn(page, role); await fn(page); } finally { await ctx.close(); }
  return await page.video().path();
}

(async () => {
  const browser = await chromium.launch({channel:"chrome",headless:true,slowMo:250});
  const clips = [];
  clips.push(await session(browser, "reviewer", async page => {
    await caption(page, "SynapseIQ: governed analytics on PostgreSQL, served through 2nd Brain Labs Synapse", 4000);
    await route(page, "Data catalog");
    await caption(page, "The catalog lists only what this caller may read");
    await page.getByRole("searchbox",{name:"Search datasets"}).fill("order_facts");
    await page.getByRole("button",{name:"Describe curated.order_facts"}).click();
    await page.getByRole("table",{name:"Dataset schema"}).waitFor();
    await caption(page, "Schema, lineage and sensitivity come from the governed backend");
    await page.keyboard.press("Escape");
    await route(page, "Ask Synapse");
    await caption(page, "Ask a question in plain English", 2000);
    const a = await ask(page, "What is the return rate by category?");
    await caption(page, "Answer: rows from a governed tool call, not free-form text", 4000);
    await a.getByText("SQL statements",{exact:true}).click();
    await caption(page, "The exact read-only SQL is shown");
    await a.getByText("Sources, lineage & audit",{exact:true}).click();
    await caption(page, "...with sources, lineage and an audit trail for every answer", 4000);
  }));
  clips.push(await session(browser, "steward", async page => {
    await caption(page, "Protected release: v_net_by_region cannot change without a rehearsal", 4000);
    await route(page, "Curator");
    await page.getByRole("button",{name:"Proposals",exact:true}).click();
    await caption(page, "Two candidates are staged; one wrongly computes net sales from gross order amounts", 4500);
    const gross = page.locator(".list-card").filter({hasText:/net.by.region/i}).filter({hasText:/Candidate A/}).first();
    const card = (await gross.count()) ? gross : page.locator(".list-card").filter({hasText:/net.by.region/i}).first();
    await card.getByRole("button",{name:"Details",exact:true}).click();
    const d = page.getByRole("dialog");
    await caption(page, "No Approve button before rehearsal", 3000);
    await d.getByRole("button",{name:"Rehearse",exact:true}).click();
    await page.getByText(/Rehearsal blocked/).waitFor({timeout:60_000});
    await caption(page, "Rehearsed privately in a disposable side backend, graded by an independent oracle", 3500);
    await card.getByRole("button",{name:"Details",exact:true}).click();
    await caption(page, "Blocked: North 40.00 too high, South 10.15 too high. Nothing went live.", 6000);
    await page.keyboard.press("Escape");
    const net = page.locator(".list-card").filter({hasText:/net.by.region/i}).filter({hasText:/Candidate B/}).first();
    await net.getByRole("button",{name:"Details",exact:true}).click();
    await d.getByRole("button",{name:"Rehearse",exact:true}).click();
    await page.getByText("Rehearsal passed. Ready for a different reviewer.",{exact:true}).waitFor({timeout:60_000});
    await net.getByRole("button",{name:"Details",exact:true}).click();
    await caption(page, "Corrected candidate: 11/11 oracle cases pass, through the Synapse-generated MCP server", 6000);
    await caption(page, "The stager cannot approve their own release: a different reviewer must", 4000);
    await page.keyboard.press("Escape");
  }));
  clips.push(await session(browser, "reviewer", async page => {
    await route(page, "Curator");
    await page.getByRole("button",{name:"Proposals",exact:true}).click();
    const net = page.locator(".list-card").filter({hasText:/Ready/i}).filter({hasText:/net.by.region/i}).first();
    await net.getByRole("button",{name:"Details",exact:true}).click();
    await caption(page, "A separate reviewer sees the rehearsal evidence…", 4000);
    await page.getByRole("dialog").getByRole("button",{name:"Approve",exact:true}).click();
    await page.getByText("Proposal review completed.",{exact:true}).waitFor({timeout:80_000});
    await caption(page, "…and approves. Publication is compare-and-set against the rehearsed revision", 5000);
  }));
  for (const role of ["analyst","south"]) clips.push(await session(browser, role, async page => {
    await route(page, "Ask Synapse");
    const a = await ask(page, "Net sales by region after refunds");
    await caption(page, role === "south"
      ? "South-region user: row scope applied — only South is returned"
      : "Analyst: answer served by the approved release, matching the oracle to the cent", 6000);
  }));
  await browser.close();
  fs.writeFileSync(join(out,"clips.txt"), clips.join("\n")+"\n");
  console.log(clips.join("\n"));
})().catch(e => { console.error(e); process.exit(1); });
