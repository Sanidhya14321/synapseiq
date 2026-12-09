// Real-world case, end to end in a real browser: the Chinook music store (automation/real_world.sh loads it).
//   make app &                    (fresh state; LLM keys in .env make the planner use the free-tier chain)
//   node automation/real_world_demo.cjs [chat-url]
// Signs up Priya (Head of Data), connects the read-only replica, asks every case in eval/real_world/chinook_cases.json,
// compares each answer with ground truth computed directly in PostgreSQL, unlocks a table added later, saves an
// answer as a Synapse tool, invites Leo (analyst) who then signs up and asks. Screenshots: docs/demo/real-world/.
// Report: eval/results/real_world_chinook.json (shown on the Evaluation page).
const { resolve } = require("path");
const fs = require("fs");
const { execFileSync } = require("child_process");
const { chromium } = require(resolve("ui/.state/browser/node_modules/playwright"));
const base = process.argv[2] || process.env.SYNAPSEIQ_CHAT_URL || "http://127.0.0.1:8002/";
const admin = process.env.SYNAPSEIQ_ADMIN_PG || "postgresql://synapseiq@127.0.0.1:55432/chinook";
const reader = "postgresql://chinook_reader@127.0.0.1:55432/chinook";
const spec = JSON.parse(fs.readFileSync("eval/real_world/chinook_cases.json", "utf8"));
const shots = resolve("docs/demo/real-world"); fs.mkdirSync(shots, { recursive: true });
const PRIYA = { name: "Priya Shah", email: "priya@chinook.example", password: "chinook-demo-2026" };
const LEO = { name: "Leo Martins", email: "leo@chinook.example", password: "chinook-analyst-2026" };

const derived = process.env.SYNAPSEIQ_DERIVED_URL || "postgresql://synapseiq@127.0.0.1:55432/synapseiq_derived";
const dsql = sql => execFileSync("psql", ["-At", "-F", "\t", derived, "-c", sql], { encoding: "utf8" })
  .trim().split("\n").filter(Boolean).map(line => line.split("\t"));
const psql = sql => execFileSync("psql", ["-At", "-F", "\t", admin, "-c", sql], { encoding: "utf8" })
  .trim().split("\n").filter(Boolean).map(line => line.split("\t"));
const numbers = text => (text.match(/-?\d[\d,]*\.?\d*/g) || []).map(n => Number(n.replace(/,/g, "")));
const truthNumbers = rows => rows.flat().map(Number).filter(n => Number.isFinite(n));
const contains = (answer, expected) => expected.every(e => numbers(answer).some(f => Math.abs(f - e) <= Math.max(0.01, Math.abs(e) * 0.005)));

(async () => {
  psql("DROP SCHEMA IF EXISTS royalties CASCADE");
  try { dsql("DROP SCHEMA IF EXISTS ds_customer_360 CASCADE"); } catch { /* the managed database is created on first use */ }
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await context.addInitScript(() => localStorage.setItem("synapseiq:answerStyle", "table"));  // checks read the table
  const page = await context.newPage();
  page.on("dialog", d => d.accept(d.type() === "prompt" ? "Revenue by country" : undefined));
  const nav = name => page.getByRole("navigation").getByRole("button", { name, exact: true }).click();
  const shot = async (name, locator) => { await page.waitForTimeout(500); await (locator || page).screenshot({ path: `${shots}/${name}.png` }); };
  const box = () => page.getByRole("textbox", { name: "Ask a question", exact: true });
  const pace = Number(process.env.DEMO_PACE_MS || 9000);  // a presenter's pace; keeps free-tier limits happy
  const ask = async question => {
    await page.waitForTimeout(pace);
    await box().fill(question); await page.getByRole("button", { name: "Send question" }).click();
    const answer = page.locator(".turn").last().locator(".answer:not(.waiting)");
    await answer.waitFor({ timeout: 120000 }); await page.waitForTimeout(400); return answer;
  };
  const signUp = async who => {
    await page.goto(base); await page.getByRole("button", { name: "Create an account" }).click();
    await page.getByLabel("Name").fill(who.name); await page.getByLabel("Work email").fill(who.email);
    await page.getByLabel("Password").fill(who.password);
    if (who === PRIYA) await shot("01-sign-up");
    await page.getByRole("button", { name: "Create account" }).click();
    await page.getByRole("heading", { name: "Workspace overview" }).waitFor({ timeout: 30000 });
  };
  const report = { dataset: spec.dataset, measured_at: new Date().toISOString(), cases: [] };
  const record = (c, ok, answer, extra = {}) => {
    report.cases.push({ id: c.id, step: c.step, kind: c.kind, question: c.question, correct: ok, shows: c.shows,
                        answer: answer.replace(/\s+/g, " ").slice(0, 400), ...extra });
    console.log(`${ok ? "PASS" : "FAIL"} ${c.id} ${c.question}`);
  };

  // 1. Priya signs up and connects the replica.
  await signUp(PRIYA); await shot("02-overview-empty");
  await nav("Data & team");
  await page.getByRole("tab", { name: /^Databases/ }).click(); 
  await page.getByLabel("Data source name").fill("Chinook");
  await page.getByLabel("Connection URL").fill(reader);
  await shot("03-connect");
  await page.getByRole("button", { name: "Connect database" }).click();
  await box().waitFor({ timeout: 60000 });
  await nav("Data & team");
  await page.getByRole("table", { name: "Connected databases" }).getByText(/tools:/).waitFor({ timeout: 180000 });
  await page.getByRole("tab", { name: /^What's protected/ }).click(); 
  await shot("04-protected-and-synapse", page.locator("main"));
  await nav("Ask Synapse");

  // 2. Questions with ground truth, privacy and safety.
  for (const c of spec.cases.filter(c => !c.setup && !c.after_unlock)) {
    const answer = await ask(c.question);
    const text = await answer.innerText();
    if (c.truth) {
      const expected = truthNumbers(psql(c.truth));
      record(c, contains(text, expected), text, { expected });
    } else record(c, text.includes(c.expect_text), text);
    await shot(`case-${c.id}`, page.locator(".turn").last());
    if (c.id === "rw-01") {
      const cell = answer.locator("td[data-origin]").first(); await cell.hover(); await cell.focus();
      await answer.locator(".origin-box").waitFor({ timeout: 5000 }).catch(() => {});
      await shot("05-provenance", page.locator(".turn").last());
      await answer.getByText("SQL statements").click(); await shot("06-sql", page.locator(".turn").last());
      await answer.getByRole("button", { name: "Save as a tool" }).click();
      await page.waitForTimeout(1500);
    }
  }

  // 3. A table added after connecting: named, unlocked by the owner, Synapse rebuilds, answered.
  psql(spec.setup.royalties);
  await page.waitForTimeout(11000);  // the unlockable-table list is cached for 10 s
  const lockedCase = spec.cases.find(c => c.setup), unlockedCase = spec.cases.find(c => c.after_unlock);
  const locked = await ask(lockedCase.question);
  record(lockedCase, (await locked.innerText()).includes(lockedCase.expect_text), await locked.innerText());
  await shot("07-unlock-offer", page.locator(".turn").last());
  await locked.getByRole("button", { name: "Add this table" }).click();
  const before = await page.locator(".turn").count();
  await page.waitForFunction(n => document.querySelectorAll(".turn").length > n, before, { timeout: 30000 });
  const after = page.locator(".turn").last().locator(".answer:not(.waiting)");
  await after.waitFor({ timeout: 120000 }); await page.waitForTimeout(500);
  const afterText = await after.innerText();
  const expected = truthNumbers(psql(unlockedCase.truth));
  record(unlockedCase, contains(afterText, expected), afterText, { expected });
  await shot("08-after-unlock", page.locator(".turn").last());

  // 4. What Synapse did; invite Leo; a token for Claude/Cursor; the evaluation page.
  await nav("Data & team");
  await page.getByText("amount_by_status").first().waitFor({ timeout: 1 }).catch(() => {});
  await page.getByText("query_artist_payouts").first().waitFor({ timeout: 180000 }).catch(() => {});
  await page.getByRole("tab", { name: /^Synapse server/ }).click(); 
  await page.getByText("Synapse activity", { exact: true }).scrollIntoViewIfNeeded();
  await shot("09-synapse-activity");
  await page.getByRole("tab", { name: /^Team/ }).click(); 
  await page.getByLabel("Invite email").fill(LEO.email);
  await page.getByRole("button", { name: "Invite", exact: true }).click();
  await page.getByRole("table", { name: "Members" }).getByText(LEO.email).waitFor();
  await page.getByRole("table", { name: "Members" }).scrollIntoViewIfNeeded(); await shot("10-invite");
  await nav("Integrations"); await page.waitForTimeout(800);
  await page.getByRole("button", { name: "Create token" }).click().catch(() => {});
  await page.getByLabel("MCP client configuration").waitFor({ timeout: 10000 }).catch(() => {});
  await page.addStyleTag({ content: '[aria-label="MCP client configuration"], .token-reveal pre, .token-reveal code { filter: blur(5px); }' });
  await shot("11-ai-tools");

  // 4b. A second real database, combined with Chinook into a new dataset, then prepared for machine learning.
  await nav("Data & team");
  await page.getByRole("tab", { name: /^Databases/ }).click(); 
  await page.getByLabel("Data source name").fill("World Bank");
  await page.getByLabel("Connection URL").fill("postgresql://worldbank_reader@127.0.0.1:55432/worldbank");
  await page.getByRole("button", { name: "Connect database" }).click();
  await box().waitFor({ timeout: 60000 });
  const command = async (question, done) => {
    await page.waitForTimeout(pace);
    await box().fill(question); await page.getByRole("button", { name: "Send question" }).click();
    const turn = page.locator(".turn").last();
    await turn.getByText(done).first().waitFor({ timeout: 240000 }); await page.waitForTimeout(500); return turn;
  };
  const combine = "Combine customer from Chinook with the total invoice amount per customer and the 2024 population from World Bank by country, called Customer 360";
  const plan = await command(combine, /Create dataset/);
  const planText = await plan.innerText();
  await shot("15-dataset-plan", plan);
  await plan.getByRole("button", { name: "Create dataset" }).click();
  await plan.getByText(/is ready/).waitFor({ timeout: 300000 });
  await shot("16-dataset-built", plan);
  const built = dsql("SELECT count(*), round(sum(total_invoice_amount)::numeric, 2), count(population) FROM ds_customer_360.customer_360")[0].map(Number);
  const wbNames = new Set(execFileSync("psql", ["-At", admin.replace(/\/chinook$/, "/worldbank"), "-c",
    "SELECT country_name FROM population WHERE year = 2024"], { encoding: "utf8" }).trim().split("\n"));
  const expectMatched = psql("SELECT country FROM customer").flat().filter(c => wbNames.has(c)).length;  // ground truth
  const matched = expectMatched === built[2];
  record({ id: "rw-15", step: "Combine two databases", kind: "dataset", question: combine,
           shows: "Chinook customers + invoice totals per customer + World Bank 2024 population, joined into a new dataset with its own key and Synapse server" },
         built[0] === 59 && Math.abs(built[1] - 2328.6) < 0.01 && planText.includes(`${expectMatched} of 59`) && matched,
         `${built[0]} rows, invoice total ${built[1]}, population matched for ${built[2]} customers`, { expected: [59, 2328.6, expectMatched] });
  await plan.getByRole("button", { name: "Open and ask about it" }).click();
  await box().waitFor(); await page.waitForTimeout(3000);
  const prepQ = "Prepare this dataset for ML predicting total invoice amount";
  const prep = await command(prepQ, /^Create .*_ml$/);
  await shot("17-ml-plan", prep);
  await prep.getByRole("button", { name: /^Create .*_ml$/ }).click();
  await prep.getByText(/^Wrote /).waitFor({ timeout: 300000 });
  await shot("18-ml-ready", prep);
  const ml = dsql("SELECT count(*), count(*) FILTER (WHERE split='train'), count(*) FILTER (WHERE population IS NULL), " +
                  "count(*) FILTER (WHERE population_was_missing = 1), round(avg(population)::numeric, 6) FROM ds_customer_360.customer_360_ml")[0].map(Number);
  record({ id: "rw-16", step: "Prepare for machine learning", kind: "dataset", question: prepQ,
           shows: "Profile, explained recipe, missing population filled and flagged, scaled, one-hot, deterministic train/test split" },
         ml[0] === 59 && ml[2] === 0 && ml[3] === 59 - expectMatched && Math.abs(ml[4]) < 1e-6 && ml[1] > 40,
         `${ml[0]} rows, ${ml[1]} train, ${ml[3]} filled-in populations, mean of scaled population ${ml[4]}`, { expected: [59, 0, 59 - expectMatched, 0] });
  const avgQ = "Average total invoice amount by country";
  const avg = await ask(avgQ);
  const truth = truthNumbers(psql("SELECT round(avg(t),2) FROM (SELECT c.customer_id, c.country, sum(i.total) t FROM customer c JOIN invoice i USING (customer_id) GROUP BY 1,2) x GROUP BY country ORDER BY 1 DESC LIMIT 3"));
  record({ id: "rw-17", step: "Ask the new dataset", kind: "dataset", question: avgQ + " (on Customer 360)",
           shows: "The new dataset answers like any database, through its Synapse-built server" },
         contains(await avg.innerText(), truth), await avg.innerText(), { expected: truth });
  await shot("19-dataset-answer", page.locator(".turn").last());
  await nav("Datasets"); await page.waitForTimeout(1500); await shot("20-datasets-page");

  // 5. Leo signs up with the invited address and lands in Chinook as an analyst.
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("button", { name: "Create an account" }).waitFor({ timeout: 15000 });
  await signUp(LEO); await nav("Ask Synapse");
  const access = await ask("What can I see?");
  record({ id: "rw-13", step: "Teammate's access", kind: "roles", question: "What can I see? (as Leo)",
           shows: "Leo joined by invite as an analyst: roles, rows and withheld columns" },
         /analyst/i.test(await access.innerText()), await access.innerText());
  await shot("12-leo-access", page.locator(".turn").last());
  const leoAsk = spec.cases.find(c => c.id === "rw-05");
  const leo = await ask(leoAsk.question);
  record({ ...leoAsk, id: "rw-14", step: "Teammate asks", question: `${leoAsk.question} (as Leo)` },
         contains(await leo.innerText(), truthNumbers(psql(leoAsk.truth))), await leo.innerText());
  await shot("13-leo-answer", page.locator(".turn").last());

  report.correct = report.cases.filter(c => c.correct).length; report.total = report.cases.length;
  fs.writeFileSync("eval/results/real_world_chinook.json", JSON.stringify(report, null, 1));
  console.log(`\n${report.correct}/${report.total} real-world checks passed. Screenshots: docs/demo/real-world/`);
  await browser.close();
  process.exit(report.correct === report.total ? 0 : 1);
})().catch(e => { console.error(e.message.split("\n")[0]); process.exit(1); });
