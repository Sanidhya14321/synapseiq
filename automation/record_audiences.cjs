// Records one short clip and one screenshot per kind of user, against a fresh `make app`:
//   owner     connects a database, sees what's withheld, invites the team, reviews changes
//   business  signs up from the invite, asks, gets a chart, pins it and schedules a weekly report
//   analyst   reads the SQL, writes SQL, saves a verified query, sees PII refused
//   developer creates a read-only token and the MCP configuration for Claude or Cursor
// usage: make app STATE=.synapseiq/demo-$(date +%s) PORT_BASE=8400 &
//        node automation/record_audiences.cjs postgresql://reader@127.0.0.1:55432/yourdb .synapseiq/audiences
// Use a database without real personal data. Then encode each <scene>/*.webm (see docs/demo/runbook.md).
const { resolve, join } = require("path");
const fs = require("fs");
const { chromium } = require(resolve("ui/.state/browser/node_modules/playwright"));
const base = process.env.SYNAPSEIQ_CHAT_URL || "http://127.0.0.1:8402/", db = process.argv[2];
const out = resolve(process.argv[3] || ".synapseiq/audiences");
const run = process.env.RUN || Date.now().toString(36).slice(-4);
const only = (process.env.SCENES || "").split(",").filter(Boolean);
const email = who => `${who}.${run}@northwind.example`;
const PASSWORD = "a long passphrase";

async function scene(browser, name, body) {
  if (only.length && !only.includes(name)) return;
  const dir = join(out, name); fs.mkdirSync(dir, { recursive: true });
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, recordVideo: { dir, size: { width: 1440, height: 900 } }, acceptDownloads: true });
  await ctx.addInitScript(() => localStorage.setItem("synapseiq:answerStyle", "table"));  // checks read the table
  await ctx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: base });
  const page = await ctx.newPage();
  page.on("dialog", d => d.accept());
  const pause = ms => page.waitForTimeout(ms);
  const h = {
    page, pause,
    caption: async (text, ms = 2600) => {
      await page.evaluate(t => {
        let el = document.getElementById("demo-caption");
        if (!el) {
          el = document.createElement("div"); el.id = "demo-caption";
          el.style.cssText = "position:fixed;left:50%;top:6px;transform:translateX(-50%);z-index:99999;max-width:900px;padding:10px 20px;border-radius:10px;background:rgba(17,24,39,.94);color:#fff;font:600 17px/1.35 Inter,system-ui,sans-serif;box-shadow:0 12px 32px rgba(0,0,0,.28);text-align:center;pointer-events:none";
          document.body.appendChild(el);
        }
        el.textContent = t; el.style.display = t ? "block" : "none";
      }, text);
      await pause(ms);
    },
    type: async (locator, text) => { await locator.click(); await locator.pressSequentially(text, { delay: 24 }); },
    go: name => page.getByRole("navigation").getByRole("button", { name, exact: true }).click(),
    shot: async file => { await page.evaluate(() => { const c = document.getElementById("demo-caption"); if (c) c.style.display = "none"; }); await page.screenshot({ path: join(out, file) }); },
    scroll: async locator => { for (let i = 0; i < 5; i++) { try { await pause(400); await locator.scrollIntoViewIfNeeded({ timeout: 2000 }); return; } catch {} } },
  };
  h.ask = async (q, mode) => {
    if (mode) await page.getByLabel("How to answer").selectOption(mode);
    await h.type(page.getByRole("textbox", { name: "Ask a question", exact: true }), q);
    await page.getByRole("button", { name: "Send question" }).click();
    const answer = page.locator(".turn").last().locator(".answer:not(.waiting)");
    await answer.waitFor({ timeout: 60000 }); return answer;
  };
  h.signup = async (who, name) => {
    await page.goto(base);
    await page.getByRole("button", { name: "Create an account" }).click();
    if (name) await h.type(page.getByLabel("Name"), name);
    await h.type(page.getByLabel("Work email"), email(who));
    await h.type(page.getByLabel("Password"), PASSWORD);
    await page.getByRole("button", { name: "Create account" }).click();
    await page.getByRole("heading", { name: "Workspace overview" }).waitFor({ timeout: 30000 });
  };
  try { await body(h); } catch (e) { await page.screenshot({ path: join(out, `${name}-failed.png`) }); throw e; }
  await h.caption("", 300);
  const video = page.video();
  await ctx.close();
  fs.renameSync(await video.path(), join(dir, `${name}.webm`));
  console.log("recorded", name);
}

(async () => {
  fs.mkdirSync(out, { recursive: true });
  console.log("run", run);
  const browser = await chromium.launch({ channel: "chrome", headless: true });

  await scene(browser, "owner", async ({ page, caption, type, go, shot, scroll, signup }) => {
    await signup("owner", "Maya Rao");
    await caption("Data owners: connect a database in the browser and stay in control of who sees what.", 3200);
    await go("Data & team");
    await page.getByRole("tab", { name: /^Databases/ }).click(); 
    await type(page.getByLabel("Data source name"), "Billing");
    await type(page.getByLabel("Connection URL"), db);
    await page.getByRole("button", { name: "Connect database" }).click();
    await page.getByRole("textbox", { name: "Ask a question", exact: true }).waitFor({ timeout: 30000 });
    await go("Data & team");
    await scroll(page.getByRole("table", { name: "Connected databases" }));
    await caption("Personal columns (names, emails) were found and withheld automatically. The URL is encrypted.", 3600);
    await page.getByRole("tab", { name: /^Team/ }).click(); 
    await scroll(page.getByLabel("Invite email"));
    for (const [who, role] of [["sam", "analyst"], ["ana", "analyst"], ["dev", "analyst"]]) {
      await page.getByRole("tab", { name: /^Team/ }).click(); 
      await type(page.getByLabel("Invite email"), email(who));
      await page.getByLabel("Invite role").selectOption(role);
      await page.getByRole("button", { name: "Invite", exact: true }).click();
      await page.getByRole("table", { name: "Members" }).getByText(email(who)).waitFor();
    }
    await scroll(page.getByRole("table", { name: "Members" }));
    await caption("Invite people by email as analysts or owners. Access applies when they sign up.", 3200);
    await shot("owner.png");
    await go("Approvals");
    await caption("Owners approve costly jobs and review metric changes before anyone else sees them.", 3200);
    await go("Overview");
    await caption("A Get started checklist tracks setup for new owners.", 2800);
  });

  await scene(browser, "business", async ({ page, caption, ask, signup, shot, pause }) => {
    await signup("sam", "Sam Lee");
    await caption("Business users: sign up from the invite and ask in plain English. No SQL.", 3200);
    await page.getByRole("navigation").getByRole("button", { name: "Ask Synapse", exact: true }).click();
    const answer = await ask("Monthly total amount");
    await caption("A chart, the table and one sentence saying exactly what was read.", 3400);
    await shot("business.png");
    await answer.locator(".more-actions:not([open]) summary").last().click().catch(()=>{});
    await answer.getByRole("button", { name: "Pin" }).click();
    await caption("Pin it to the overview to re-run any time.", 2200);
    await answer.locator(".more-actions:not([open]) summary").last().click().catch(()=>{});
    await answer.getByRole("button", { name: "Schedule" }).click();
    await page.locator("#schedule-form select[name=frequency]").selectOption("weekly");
    await caption("Or schedule it weekly, with an alert when a value crosses a threshold.", 2800);
    await page.getByRole("button", { name: "Schedule report" }).click();
    await pause(800);
    const again = await ask("Total amount by status");
    await again.getByRole("button", { name: "Export CSV" }).click();
    await caption("Export to CSV or a Power BI project when the numbers need to go somewhere else.", 3000);
  });

  await scene(browser, "analyst", async ({ page, caption, ask, signup, shot, scroll }) => {
    await signup("ana", "Ana Silva");
    await page.getByRole("navigation").getByRole("button", { name: "Ask Synapse", exact: true }).click();
    const answer = await ask("Count invoices by status");
    await answer.getByText("SQL statements").click();
    await caption("Analysts: every answer shows the exact SQL that ran, under your access.", 3200);
    const sql = await ask("SELECT status, AVG(amount) AS avg_amount FROM public.invoices GROUP BY status", "sql");
    await caption("Write SQL directly. It is checked, read-only and limited to what you may see.", 3200);
    await sql.locator(".more-actions:not([open]) summary").last().click().catch(()=>{});
    await sql.getByRole("button", { name: "Save as verified query" }).click();
    await caption("Save a good query for the team. An owner reviews it before the assistant reuses it.", 3200);
    await ask("SELECT full_name, email FROM public.customers", "sql");
    await scroll(page.locator(".turn").last());
    await caption("Personal columns stay withheld, even in hand-written SQL.", 3200);
    await shot("analyst.png");
  });

  await scene(browser, "developer", async ({ page, caption, signup, go, shot }) => {
    await signup("dev", "Dev Patel");
    await caption("Developers and AI power users: the same governed data inside Claude, Cursor or any MCP client.", 3400);
    await go("Integrations");
    await page.getByRole("button", { name: "Create token" }).click();
    await page.getByLabel("MCP client configuration").waitFor();
    await page.addStyleTag({ content: '[aria-label="MCP client configuration"], .token-reveal pre { filter: blur(5px); }' });
    await caption("A read-only, expiring token and a ready-to-paste config for the 2nd Brain Labs Synapse MCP server.", 3800);
    await shot("developer.png");
    await page.getByRole("button", { name: "Done" }).click();
    await caption("Tokens carry your row scope and PII rules, can't approve anything, and can be revoked here.", 3400);
  });

  await browser.close();
})().catch(e => { console.error(e.message.split("\n")[0]); process.exit(1); });
