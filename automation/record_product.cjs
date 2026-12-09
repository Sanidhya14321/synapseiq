// Records the 2-minute product walkthrough (docs/demo/media/synapseiq-demo.mp4) against a fresh `make app`.
//   make app STATE=.synapseiq/demo-$(date +%s) PORT_BASE=8400 &
//   node automation/record_product.cjs postgresql://reader@127.0.0.1:55432/invoicing [out-dir]
// SYNAPSEIQ_ADMIN_DB_URL (default: the local superuser on :55432) creates archive.payouts mid-run for the unlock scene.
// Then: ffmpeg (see docs/demo/runbook.md) turns the WebM into MP4 and GIF.
const { resolve } = require("path");
const fs = require("fs");
const { execSync } = require("child_process");
const admin = process.env.SYNAPSEIQ_ADMIN_DB_URL || "postgresql://synapseiq@127.0.0.1:55432/invoicing";
const sql = q => execSync(`psql "${admin}" -qc "${q}"`, { stdio: "ignore" });
const { chromium } = require(resolve("ui/.state/browser/node_modules/playwright"));
const base = process.env.SYNAPSEIQ_CHAT_URL || "http://127.0.0.1:8402/", db = process.argv[2];
const out = resolve(process.argv[3] || ".synapseiq/video");
const run = Date.now().toString(36).slice(-4);

(async () => {
  fs.mkdirSync(out, { recursive: true });
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, recordVideo: { dir: out, size: { width: 1440, height: 900 } } });
  await ctx.addInitScript(() => localStorage.setItem("synapseiq:answerStyle", "table"));  // checks read the table
  await ctx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: base });
  const page = await ctx.newPage();
  page.on("dialog", d => d.accept(d.type() === "prompt" ? "Amount by status" : undefined));
  sql("DROP SCHEMA IF EXISTS archive CASCADE");
  const pause = ms => page.waitForTimeout(ms);
  // Narration (automation/narrate.py): each caption stays up at least as long as its spoken line, and its start
  // time is logged so the voice-over lands on the right scene.
  const spoken = fs.existsSync(resolve("docs/demo/narration/durations.json")) ? JSON.parse(fs.readFileSync(resolve("docs/demo/narration/durations.json"))) : {};
  const t0 = Date.now(), timeline = [];
  const caption = async (text, ms = 2600) => { if (process.env.DEBUG) console.log("step:", text.slice(0, 50));
    if (text) timeline.push({ text, at: (Date.now() - t0) / 1000 });
    ms = Math.max(ms, spoken[text] ? spoken[text] * 1000 + 300 : 0);
    await page.evaluate(t => {
      let el = document.getElementById("demo-caption");
      if (!el) {
        el = document.createElement("div"); el.id = "demo-caption";
        el.style.cssText = "position:fixed;left:50%;top:6px;transform:translateX(-50%);z-index:99999;max-width:880px;padding:10px 20px;border-radius:10px;background:rgba(17,24,39,.94);color:#fff;font:600 17px/1.35 Inter,system-ui,sans-serif;box-shadow:0 12px 32px rgba(0,0,0,.28);text-align:center;pointer-events:none";
        document.body.appendChild(el);
      }
      el.textContent = t; el.style.display = t ? "block" : "none";
    }, text);
    await pause(ms);
  };
  const type = async (locator, text) => { await locator.click(); await locator.pressSequentially(text, { delay: 28 }); };
  const ask = async q => {
    const box = page.getByRole("textbox", { name: "Ask a question", exact: true });
    await type(box, q); await page.getByRole("button", { name: "Send question" }).click();
    const answer = page.locator(".turn").last().locator(".answer:not(.waiting)");
    await answer.waitFor({ timeout: 60000 }); return answer;
  };
  const scroll = async locator => { for (let i = 0; i < 5; i++) { try { await pause(400); await locator.scrollIntoViewIfNeeded({ timeout: 2000 }); return; } catch {} } };
  const go = name => page.getByRole("navigation").getByRole("button", { name, exact: true }).click();
  await page.addStyleTag({ content: "" }).catch(() => {});

  await page.goto(base);
  await caption("SynapseIQ: ask your database in plain English, with the SQL, sources and access rules attached.", 3800);
  await page.getByRole("button", { name: "Create an account" }).click();
  await caption("Anyone can start: create an account, no IT ticket.", 1500);
  await type(page.getByLabel("Name"), "Maya Rao");
  await type(page.getByLabel("Work email"), `maya.${run}@northwind.example`);
  await type(page.getByLabel("Password"), "a long passphrase");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByRole("heading", { name: "Workspace overview" }).waitFor({ timeout: 30000 });
  await caption("A shared sample workspace is ready to explore straight away.", 3000);

  await go("Ask Synapse");
  await caption("Ask like you would ask a colleague…", 1200);
  await ask("Net sales by region after refunds");
  await caption("…and get the number, a chart and a one-line explanation of exactly what was read.", 3800);

  await go("Data & team");
  await caption("Now your own data. Paste a read-only PostgreSQL URL: Supabase, Neon, RDS or self-hosted.", 3200);
  await page.getByRole("tab", { name: /^Databases/ }).click(); 
  await type(page.getByLabel("Data source name"), "Billing");
  await type(page.getByLabel("Connection URL"), db);
  await page.getByRole("button", { name: "Connect database" }).click();
  await page.getByRole("textbox", { name: "Ask a question", exact: true }).waitFor({ timeout: 30000 });
  await caption("Connected. Personal columns (names, emails) were found and withheld automatically.", 3600);

  await ask("Total amount by status");
  await caption("Answers come from your schema. No model training, no semantic layer to write first.", 3600);
  const cell = page.locator(".turn").last().locator("td[data-origin]").first();
  await pause(1200); await cell.hover(); await cell.focus();
  await page.locator(".turn").last().locator(".origin-box").waitFor({ timeout: 5000 });
  await caption("Hover any number to see exactly where it came from: the table, the call, the access applied.", 4200);
  await go("Data & team");
  const built = page.getByRole("table", { name: "Connected databases" }).getByText(/tools:/);
  await built.waitFor({ timeout: 120000 }); await built.scrollIntoViewIfNeeded();
  await caption("Behind the scenes, the 2nd Brain Labs Synapse CLI built this database its own MCP server: one tool per table.", 4000);
  await page.getByRole("table", { name: "Withheld columns" }).scrollIntoViewIfNeeded();
  await caption("Personal columns stay hidden. Anyone can ask the owner to release one that was flagged by mistake.", 3600);

  // The server grows with use: unlock a table from a question, save an answer as a tool, see what Synapse did.
  sql("CREATE SCHEMA archive; CREATE TABLE archive.payouts (id int, partner text, amount numeric); INSERT INTO archive.payouts VALUES (1,'Acme',1200),(2,'Globex',800),(3,'Initech',450); GRANT USAGE ON SCHEMA archive TO reader; GRANT SELECT ON archive.payouts TO reader;");
  await go("Ask Synapse"); await pause(10500);
  const locked = await ask("Total amount of payouts by partner");
  await caption("Ask about a table nobody shared yet, and it says so instead of guessing from the wrong table.", 3800);
  await locked.getByRole("button", { name: "Add this table" }).click();
  await caption("One click from the owner: Synapse rebuilds this database's server and the question is answered.", 3800);
  await page.locator(".turn").last().locator(".answer:not(.waiting) td[data-origin]").first().waitFor({ timeout: 60000 });
  await pause(1200);
  const total = await ask("Total amount by status");
  await total.getByRole("button", { name: "Save as a tool" }).click();
  await caption("Asked often? Save it as a tool. Claude and Cursor now see amount_by_status in this server.", 4000);
  await pause(3000); await go("Data & team");
  await page.getByRole("tab", { name: /^Synapse server/ }).click(); 
  const activity = page.getByText("Synapse activity", { exact: true });
  await page.getByText("amount_by_status", { exact: false }).first().waitFor({ timeout: 60000 });
  await scroll(activity);
  await caption("Synapse activity shows every rebuild and the tools it added: here query_payouts and amount_by_status.", 4200);
  await go("Ask Synapse");
  await ask("What can I see?");
  await caption("Ask what you can see, and the answer is your own access: roles, rows, hidden columns, limits.", 3600);
  const vague = await ask("How are we doing?");
  await caption("Vague question? It offers options that are checked to be answerable under your access.", 3400);
  await vague.getByRole("group", { name: "Did you mean" }).getByRole("button").first().click();
  const picked = page.locator(".turn").last().locator(".answer:not(.waiting)");
  await picked.waitFor({ timeout: 60000 });
  await picked.getByText("SQL statements").click();
  await caption("Every answer shows its SQL, the access applied and the sources. Nothing is a black box.", 4000);
  await ask("Monthly total amount");
  await caption("Trends work too: daily, weekly, monthly, quarterly.", 3000);

  await go("Data & team");
  await page.getByRole("tab", { name: /^Team/ }).click(); 
  await scroll(page.getByLabel("Invite email"));
  await caption("Bring the team: invite by email as an analyst or an owner.", 1800);
  await page.getByRole("tab", { name: /^Team/ }).click(); 
  await type(page.getByLabel("Invite email"), `lee.${run}@northwind.example`);
  await page.getByRole("button", { name: "Invite", exact: true }).click();
  await page.getByRole("table", { name: "Members" }).waitFor();
  await scroll(page.getByRole("table", { name: "Members" }));
  await caption("They land in this workspace as soon as they sign up with that address.", 3200);

  await go("Overview");
  await page.getByLabel("Get started").waitFor();
  await caption("A short checklist walks new owners through setup.", 2800);
  await page.getByRole("button", { name: "Create a token" }).click();
  await caption("Developers and AI power users: use the same governed data from Claude, Cursor or any MCP client.", 3200);
  await page.getByRole("button", { name: "Create token" }).click();
  await page.getByLabel("MCP client configuration").waitFor();
  await page.addStyleTag({ content: '[aria-label="MCP client configuration"], .token-reveal pre { filter: blur(5px); }' });
  await caption("A read-only token and a ready-to-paste config for the 2nd Brain Labs Synapse MCP server.", 4000);

  await go("Overview");
  await caption("Owners also get approvals, change review and rollback for metric definitions.", 3200);
  await caption("SynapseIQ: one governed place to ask your data, from the browser or your AI tools.", 3800);
  await caption("", 400);
  sql("DROP SCHEMA IF EXISTS archive CASCADE");
  fs.writeFileSync(resolve(out, "captions.json"), JSON.stringify(timeline, null, 1));
  const video = page.video();
  await ctx.close(); await browser.close();
  console.log(await video.path());
})().catch(e => { console.error(e.message.split("\n")[0]); process.exit(1); });
