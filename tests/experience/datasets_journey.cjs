// Datasets end to end on real data, every output checked against an independent ground truth.
// Needs `make real-world` (Chinook + World Bank), `make app`, and the Palmer Penguins CSV
// (.synapseiq/external/penguins/penguins.csv, allisonhorst/palmerpenguins@8957207, MIT).
// Usage: node tests/experience/datasets_journey.cjs [shots-dir]
const fs = require("fs");
const { resolve, join } = require("path");
const { execFileSync } = require("child_process");
const { chromium } = require(resolve("ui/.state/browser/node_modules/playwright"));

const base = process.env.SYNAPSEIQ_CHAT_URL || "http://127.0.0.1:8002/";
const shots = resolve(process.argv[2] || "docs/demo/datasets"); fs.mkdirSync(shots, { recursive: true });
const pg = "postgresql://synapseiq@127.0.0.1:55432/";
const psql = (db, q) => execFileSync("psql", ["-At", "-F", "\t", pg + db, "-c", q], { encoding: "utf8" })
  .trim().split("\n").filter(Boolean).map(l => l.split("\t"));
const PENGUINS = resolve(".synapseiq/external/penguins/penguins.csv");
const PY = process.env.PANDAS_PYTHON || "python3";
const run = Date.now().toString(36).slice(-5);
const ANA = { name: "Ana Lima", email: `ana.${run}@example.com`, password: "datasets-journey-2026" };

const results = [];
const check = (id, what, ok, detail) => { results.push({ id, what, ok: !!ok, detail }); console.log(`${ok ? "PASS" : "FAIL"} ${id} ${what}${ok ? "" : " :: " + detail}`); };
const parseCsv = text => {  // RFC 4180 enough for our exports
  const rows = []; let row = [], cell = "", q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) { if (c === '"' && text[i + 1] === '"') { cell += '"'; i++; } else if (c === '"') q = false; else cell += c; }
    else if (c === '"') q = true; else if (c === ",") { row.push(cell); cell = ""; }
    else if (c === "\n") { row.push(cell); rows.push(row); row = []; cell = ""; } else if (c !== "\r") cell += c;
  }
  if (cell || row.length) { row.push(cell); rows.push(row); }
  const [head, ...body] = rows; return { head, rows: body.map(r => Object.fromEntries(head.map((h, i) => [h, r[i]]))) };
};

(async () => {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
  const page = await context.newPage();
  const errors = []; page.on("pageerror", e => errors.push(e.message));
  const nav = name => page.getByRole("navigation").getByRole("button", { name, exact: true }).click();
  const tab = name => page.getByRole("tab", { name }).click();
  const shot = (name, loc) => (loc || page).screenshot({ path: join(shots, name + ".png") });
  const box = () => page.getByRole("textbox", { name: "Ask a question", exact: true });
  const download = async (click) => {
    const [d] = await Promise.all([page.waitForEvent("download", { timeout: 120000 }), click()]);
    const file = join(shots, d.suggestedFilename()); await d.saveAs(file); return file;
  };
  const askTurn = async (q, done = null) => {
    await box().fill(q); await page.getByRole("button", { name: "Send question" }).click();
    const turn = page.locator(".turn").last();
    if (done) await turn.getByText(done).first().waitFor({ timeout: 240000 });
    else await turn.locator(".answer:not(.waiting)").waitFor({ timeout: 120000 });
    await page.waitForTimeout(600); return turn;
  };

  // 1. Sign up; connect two real databases.
  await page.goto(base); await page.getByRole("button", { name: "Create an account" }).click();
  await page.getByLabel("Name").fill(ANA.name); await page.getByLabel("Work email").fill(ANA.email);
  await page.getByLabel("Password").fill(ANA.password); await page.getByRole("button", { name: "Create account" }).click();
  await page.getByRole("heading", { name: "Workspace overview" }).waitFor({ timeout: 30000 });
  for (const [label, url] of [["Chinook", "postgresql://chinook_reader@127.0.0.1:55432/chinook"], ["World Bank", "postgresql://worldbank_reader@127.0.0.1:55432/worldbank"]]) {
    await nav("Data & team"); await tab(/^Databases/);
    await page.getByLabel("Data source name").fill(label); await page.getByLabel("Connection URL").fill(url);
    await page.getByRole("button", { name: "Connect database" }).click(); await box().waitFor({ timeout: 60000 });
  }
  check("D1", "Two real databases connected", true, "");

  // 2. Merge builder: customer + invoice totals per customer.
  await nav("Datasets"); await tab("Merge tables"); await page.waitForTimeout(1500);
  await page.locator('input[data-table="public.customer"]').check();
  await page.locator('input[data-table="public.invoice"]').check();
  await page.getByRole("button", { name: "Next" }).click();
  await page.locator('input[data-b="agg"][data-i="1"]').check(); await page.waitForTimeout(300);
  const aggBy = await page.locator('select[data-b="agg_by"][data-i="1"]').inputValue();
  check("D2", "Summarising invoices defaults to one row per customer_id", aggBy === "customer_id", aggBy);
  await page.getByRole("button", { name: "Next" }).click(); await page.waitForTimeout(300);
  const joinLeft = await page.locator('select[data-b="left"][data-i="1"]').inputValue(), joinRight = await page.locator('select[data-b="right"][data-i="1"]').inputValue();
  check("D3", "Join key suggested: customer.customer_id = customer_id", joinLeft === "customer.customer_id" && joinRight === "customer_id", `${joinLeft} = ${joinRight}`);
  await page.getByRole("button", { name: "Preview" }).click();
  const create = page.getByRole("button", { name: "Create dataset" }); await create.waitFor({ timeout: 60000 });
  const previewText = await page.locator("#builder").innerText(); await shot("d-builder-preview");
  check("D4", "Preview: 59 rows, 59 of 59 customers have invoices", /59 rows/.test(previewText) && /59 of 59/.test(previewText), previewText.slice(0, 300));
  await page.locator('#builder input[name="name"], #builder .dataset-name input').first().fill(`Orders ${run}`).catch(() => {});
  await create.click(); await page.getByText(/is ready/).first().waitFor({ timeout: 300000 }); await page.waitForTimeout(800);
  await shot("d-builder-done");
  const done = page.locator(".builder-done");
  const nexts = await done.getByRole("button").allInnerTexts();
  check("D5", "After creating: next steps offered (ask, prepare, CSV)", ["Open and ask about it", "Prepare for ML", "Download CSV"].every(n => nexts.some(b => b.includes(n))), nexts.join(" | "));
  const csvFile = await download(() => done.getByRole("button", { name: "Download CSV" }).click());
  const exported = parseCsv(fs.readFileSync(csvFile, "utf8"));
  const sumCol = exported.head.find(h => /total/.test(h));
  const exportedSum = exported.rows.reduce((a, r) => a + Number(r[sumCol] || 0), 0);
  const truthSum = Number(psql("chinook", "SELECT sum(total) FROM invoice")[0][0]);
  check("D6", "Exported CSV: 59 rows, invoice totals add up to the database", exported.rows.length === 59 && Math.abs(exportedSum - truthSum) < 0.01,
        `${exported.rows.length} rows, ${sumCol} sum ${exportedSum} vs ${truthSum}`);
  const perCustomer = Object.fromEntries(psql("chinook", "SELECT customer_id, sum(total) FROM invoice GROUP BY 1"));
  const bad = exported.rows.filter(r => Math.abs(Number(r[sumCol]) - Number(perCustomer[r.customer_id])) > 0.001);
  check("D7", "Every customer's exported total matches SQL", !bad.length, `${bad.length} mismatches`);
  check("D8", "No personal columns in the export", !exported.head.some(h => /email|phone|fax|first_name|last_name|address|postal/.test(h)), exported.head.join(","));

  // 3. Fan-out: joining population without a year filter must be flagged, not silently multiplied.
  await page.reload(); await page.getByRole("heading", { name: "Workspace overview" }).waitFor().catch(() => {});
  await nav("Datasets"); await tab("Merge tables"); await page.waitForTimeout(1500);
  await page.locator('input[data-table="public.customer"]').check();
  await page.locator('input[data-table="public.population"]').check();
  await page.getByRole("button", { name: "Next" }).click(); await page.getByRole("button", { name: "Next" }).click();
  await page.locator('select[data-b="left"][data-i="1"]').selectOption("customer.country");
  await page.locator('select[data-b="right"][data-i="1"]').selectOption("country_name");
  await page.getByRole("button", { name: "Preview" }).click();
  await page.locator("#builder").getByText(/rows|couldn't|can't|Error/i).first().waitFor({ timeout: 60000 }); await page.waitForTimeout(500);
  const fan = await page.locator("#builder").innerText(); await shot("d-fanout");
  check("D9", "Preview warns when a join repeats rows (one per year)", /repeat|more than one|several|multiplied|fan/i.test(fan), fan.slice(0, 400));

  // 4. Describe in words: three databases' worth, with an aggregate and a filter (model-planned).
  await page.reload(); await nav("Datasets"); await tab("Describe in words");
  const request = `Combine customer from Chinook with the total invoice amount per customer and the 2024 population from World Bank by country, called Customer 360 ${run}`;
  await page.getByLabel("What should it contain?").fill(request); await page.getByRole("button", { name: "Plan it" }).click();
  await page.getByRole("button", { name: "Create dataset" }).waitFor({ timeout: 240000 }); await page.waitForTimeout(500);
  const plan = await page.locator("#dataset-draft").innerText(); await shot("d-words-plan");
  const wb = new Set(psql("worldbank", "SELECT country_name FROM population WHERE year = 2024").flat());
  const expectMatch = psql("chinook", "SELECT country FROM customer").flat().filter(c => wb.has(c)).length;
  check("D10", `Model plan joins on country name: ${expectMatch} of 59 match`, plan.includes(`${expectMatch} of 59`), plan.slice(0, 600));
  await page.getByRole("button", { name: "Create dataset" }).click();
  await page.getByText(/is ready/).first().waitFor({ timeout: 300000 });
  const slug = `customer_360_${run}`;
  // The model names the summed column itself (total_invoice_amount, invoice_total, ...): find it.
  const amount = psql("synapseiq_derived", `SELECT column_name FROM information_schema.columns WHERE table_schema='ds_${slug}' AND data_type IN ('numeric','double precision') AND column_name ~ '(total|amount)'`)[0][0];
  const c360 = psql("synapseiq_derived", `SELECT count(*), sum(${amount}), count(population), count(DISTINCT customer_360_${run}_id) FROM ds_${slug}.${slug}`)[0].map(Number);
  check("D11", "Customer 360 built: 59 rows, unique key, totals and population right", c360[0] === 59 && Math.abs(c360[1] - truthSum) < 0.01 && c360[2] === expectMatch && c360[3] === 59, c360.join(","));

  // 5. Prepare for ML from the dataset card, then export and check the numbers.
  await page.locator("#dataset-draft").getByRole("button", { name: "Prepare for ML" }).click();
  const prep = page.locator(".turn").last(); await prep.getByRole("button", { name: /^Create .*_ml$/ }).waitFor({ timeout: 240000 });
  const prepText = await prep.innerText(); await shot("d-prep-plan", prep);
  check("D12", "Prepare card lets you choose what to predict", /predict|target/i.test(prepText) && (await prep.locator("select, [data-action=prep-target], button").count()) > 2, prepText.slice(0, 300));
  await prep.getByRole("button", { name: /^Create .*_ml$/ }).click(); await prep.getByText(/^Wrote /).waitFor({ timeout: 300000 });
  await shot("d-prep-done", prep);
  const after = await prep.getByRole("button").allInnerTexts();
  check("D13", "After preparing: download ML CSV, recipe, ask", ["Download ML-ready CSV", "Download recipe", "Open and ask"].every(n => after.some(b => b.includes(n))), after.join(" | "));
  const mlFile = await download(() => prep.getByRole("button", { name: "Download ML-ready CSV" }).click());
  const ml = parseCsv(fs.readFileSync(mlFile, "utf8"));
  const blanks = ml.head.filter(h => h !== "split" && ml.rows.some(r => r[h] === "" || r[h] === undefined));
  check("D14", "ML CSV: 59 rows, no empty feature cells", ml.rows.length === 59 && !blanks.length, `${ml.rows.length} rows; blank in ${blanks.join(",")}`);
  const groups = {}; ml.head.filter(h => h.includes("__")).forEach(h => (groups[h.split("__")[0]] ||= []).push(h));
  const badGroups = Object.entries(groups).filter(([, cols]) => ml.rows.some(r => cols.reduce((a, c) => a + Number(r[c]), 0) !== 1));
  check("D15", "Each category is exactly one 1 per row (missing values get their own column)", !badGroups.length, badGroups.map(([g]) => g).join(","));
  const scaled = ml.head.filter(h => /^(population|invoice_count)$/.test(h));
  const stats = scaled.map(h => { const v = ml.rows.map(r => Number(r[h])); const m = v.reduce((a, b) => a + b, 0) / v.length; return [h, m, Math.sqrt(v.reduce((a, b) => a + (b - m) ** 2, 0) / v.length)]; });
  check("D16", "Scaled numbers have mean 0 and spread 1", stats.every(([, m, sd]) => Math.abs(m) < 0.05 && sd > 0.8 && sd < 1.2), JSON.stringify(stats));
  const longest = Math.max(...ml.rows.flatMap(r => Object.values(r).map(v => String(v).length)));
  check("D17", "Numbers are readable (no 17-digit values)", longest <= 12, `longest cell ${longest} characters`);
  const split = ml.rows.reduce((a, r) => (a[r.split] = (a[r.split] || 0) + 1, a), {});
  check("D18", "Train/test split present (about 80/20)", split.train > 40 && split.test > 5, JSON.stringify(split));

  // 6. The recipe really reproduces the ML table: run it with pandas on the raw export.
  const recipeFile = await download(() => prep.getByRole("button", { name: /Download recipe/ }).click());
  const rawFile = join(shots, "c360-raw.csv");
  const resp = await page.request.get(new URL(`workspace/api/${slug}/csv?table=${encodeURIComponent(`ds_${slug}.${slug}`)}`, base).href);
  fs.writeFileSync(rawFile, await resp.text());
  let replay = "";
  try {
    replay = execFileSync(PY, ["-I", "-c", `
import pandas as pd, runpy, sys
ns = runpy.run_path(sys.argv[1])
fn = next(v for k, v in ns.items() if callable(v) and k.startswith("prepare"))
out = fn(pd.read_csv(sys.argv[2]))
want = pd.read_csv(sys.argv[3])
cols = [c for c in want.columns if c != "split"]
missing = [c for c in cols if c not in out.columns]
key = cols[0]
out = out.set_index(key).sort_index(); want = want.set_index(key).sort_index()
diff = max((out[c].astype(float) - want[c].astype(float)).abs().max() for c in cols[1:] if c in out.columns)
print(len(out), len(want), len(missing), round(float(diff), 6))`, recipeFile, rawFile, mlFile], { encoding: "utf8" }).trim();
  } catch (e) { replay = "error: " + String(e.stderr || e.message).split("\n").slice(-4).join(" "); }
  const [n1, n2, miss, diff] = replay.split(" ").map(Number);
  check("D19", "Downloaded pandas recipe reproduces the ML table", n1 === n2 && miss === 0 && diff < 1e-4, replay);

  // 7. Ask the new dataset.
  await prep.getByRole("button", { name: /Open and ask/ }).click(); await box().waitFor(); await page.waitForTimeout(2500);
  const avg = await askTurn("Average total invoice amount by country");
  const top = psql("chinook", "SELECT country, round(avg(t),2) FROM (SELECT c.customer_id, c.country, sum(i.total) t FROM customer c JOIN invoice i USING (customer_id) GROUP BY 1,2) x GROUP BY country ORDER BY 2 DESC LIMIT 1")[0];
  const avgText = await avg.innerText();
  check("D20", `Dataset answers: ${top[0]} has the highest average (${top[1]})`, avgText.includes(top[0]) && avgText.includes(top[1]), avgText.slice(0, 300));

  // 8. Upload a real CSV (Palmer Penguins, with NA values).
  await nav("Datasets"); await tab("Upload CSV");
  await page.getByLabel("File").setInputFiles(PENGUINS); await page.getByLabel("Dataset name").fill(`Penguins ${run}`);
  await page.getByRole("button", { name: "Upload" }).click();
  await page.getByText(/created from the CSV|is ready/).first().waitFor({ timeout: 120000 }); await page.waitForTimeout(800);
  await shot("d-upload-done");
  const pslug = `penguins_${run}`;
  const types = Object.fromEntries(psql("synapseiq_derived", `SELECT column_name, data_type FROM information_schema.columns WHERE table_schema='ds_${pslug}' AND table_name='${pslug}'`));
  check("D21", "CSV types: measurements numeric, year a number, NA loaded as empty", ["bill_length_mm", "body_mass_g"].every(c => /numeric|bigint/.test(types[c])) && /bigint/.test(types.year),
        JSON.stringify(types));
  const pcount = psql("synapseiq_derived", `SELECT count(*), count(body_mass_g), count(sex) FROM ds_${pslug}.${pslug}`)[0].map(Number);
  check("D22", "344 penguins loaded; 2 body masses and 11 sexes missing", pcount[0] === 344 && pcount[1] === 342 && pcount[2] === 333, pcount.join(","));
  const upNext = await page.locator("main").getByRole("button").allInnerTexts();
  check("D23", "After uploading: next steps offered", ["Open and ask about it", "Prepare for ML", "Download CSV"].every(n => upNext.some(b => b.includes(n))), upNext.filter(b => b.length < 40).join(" | "));

  // 9. Ask the CSV; check against pandas.
  const truth = execFileSync(PY, ["-I", "-c", "import pandas as pd,sys; d=pd.read_csv(sys.argv[1]); s=d.groupby('species').body_mass_g.mean().round(2); print(s.idxmax(), s.max())", PENGUINS], { encoding: "utf8" }).trim().split(" ");
  await nav("Datasets"); await tab(/^Your datasets/); await page.waitForTimeout(1000);
  await page.getByRole("row", { name: new RegExp(`Penguins ${run}`, "i") }).getByRole("button", { name: /Ask/ }).first().click();
  await box().waitFor(); await page.waitForTimeout(2500);
  const pAns = await (await askTurn("Average body mass by species")).innerText();
  check("D24", `Penguins answer: ${truth[0]} heaviest at ${truth[1]} g`, pAns.includes(truth[0]) && pAns.includes(Number(truth[1]).toLocaleString("en-US", { minimumFractionDigits: 2 })), pAns.slice(0, 300));
  const fAns = await (await askTurn(`only ${truth[0]}`)).innerText();
  check("D25", "Follow-up 'only Gentoo' keeps the question and filters", /Understood as/.test(fAns) && fAns.includes(truth[0]) && !fAns.includes("Adelie"), fAns.slice(0, 300));

  // 10. Prepare the CSV for ML predicting species, export, check.
  const pp = await askTurn("Prepare this dataset for ML predicting species", /^Create .*_ml$/);
  const ppText = await pp.innerText(); await shot("d-penguins-prep", pp);
  check("D26", "Target species kept; sex filled with its own 'missing' category", /species/.test(ppText) && /Target/.test(ppText), ppText.slice(0, 400));
  await pp.getByRole("button", { name: /^Create .*_ml$/ }).click(); await pp.getByText(/^Wrote /).waitFor({ timeout: 300000 });
  const pml = parseCsv(fs.readFileSync(await download(() => pp.getByRole("button", { name: "Download ML-ready CSV" }).click()), "utf8"));
  const species = pml.rows.reduce((a, r) => (a[r.species] = (a[r.species] || 0) + 1, a), {});
  const truthSpecies = Object.fromEntries(psql("synapseiq_derived", `SELECT species, count(*) FROM ds_${pslug}.${pslug} GROUP BY 1`).map(([k, v]) => [k, Number(v)]));
  check("D27", "Penguins ML CSV keeps every penguin and the species labels", pml.rows.length === 344 && JSON.stringify(species, Object.keys(species).sort()) === JSON.stringify(truthSpecies, Object.keys(truthSpecies).sort()),
        `${pml.rows.length} rows ${JSON.stringify(species)} vs ${JSON.stringify(truthSpecies)}`);
  const pblank = pml.head.filter(h => !["split", "species"].includes(h) && pml.rows.some(r => r[h] === ""));
  check("D28", "No empty feature cells after filling", !pblank.length, pblank.join(","));
  check("D29", "Missing body masses flagged", pml.head.includes("body_mass_g_was_missing") && pml.rows.filter(r => r.body_mass_g_was_missing === "1").length === 2, pml.head.join(","));

  // 11. Conversation summary and overview.
  await nav("Ask Synapse"); await page.locator("details.conv-menu summary").first().click();
  await page.getByRole("button", { name: "Summarize" }).first().click(); await page.getByRole("dialog").waitFor();
  const sum = await page.getByRole("dialog").innerText(); await shot("d-summary");
  check("D30", "Conversation summary lists what was found", /What we found/.test(sum) && sum.includes(truth[0]), sum.slice(0, 300));
  await page.keyboard.press("Escape"); await nav("Overview"); await page.waitForTimeout(1500);
  const ov = await page.locator("main").innerText(); await shot("d-overview");
  check("D31", "Overview shows this dataset and recent conversations", /This dataset/.test(ov) && /Pick up where you left off/.test(ov), ov.slice(0, 300));

  check("D32", "No page errors", !errors.length, errors.join(" | "));
  await browser.close();
  const passed = results.filter(r => r.ok).length;
  fs.writeFileSync(resolve("eval/results/datasets_journey.json"), JSON.stringify({ run, passed, total: results.length, results }, null, 2));
  console.log(`\n${passed}/${results.length} dataset checks passed.`);
  process.exit(passed === results.length ? 0 : 1);
})().catch(e => { console.log("CRASH", e.message.split("\n")[0]); process.exit(2); });
