// The product journey a new person takes, in a real browser against `make app`:
// sign up -> explore the sample -> connect a database from the web -> ask -> invite a teammate -> checklist ->
// the teammate signs up and lands in the shared workspace.
// usage: node tests/experience/product_journey.cjs [screenshot-dir|""] postgresql://reader@host/db
const { resolve } = require("path");
const { chromium } = require(resolve("ui/.state/browser/node_modules/playwright"));
const run = Date.now().toString(36);
const base = process.env.SYNAPSEIQ_CHAT_URL || "http://127.0.0.1:8402/", out = process.argv[2], db = process.argv[3];
(async () => {
  const b = await chromium.launch({ channel: "chrome", headless: true });
  const ctx = await b.newContext({ viewport: { width: 1440, height: 900 } });
  await ctx.addInitScript(() => localStorage.setItem("synapseiq:answerStyle", "table"));  // checks read the table
  await ctx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: base });
  const page = await ctx.newPage();
  page.on("pageerror", e => console.log("pageerror:", e.message));

  page.on("dialog", d => d.accept());
  const shot = n => out ? page.screenshot({ path: `${out}/${n}.png` }) : null;
  await page.goto(base);
  await page.getByRole("button", { name: "Create an account" }).click();
  await page.getByLabel("Name").fill("Maya Rao");
  await page.getByLabel("Work email").fill(`maya${run}@northwind.example`);
  await page.getByLabel("Password").fill("a long passphrase");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByRole("heading", { name: "Workspace overview" }).waitFor({ timeout: 30000 });
  await shot("1-sample");
  await page.getByRole("navigation").getByRole("button", { name: "Data & team" }).click();
  await page.getByRole("tab", { name: /^Databases/ }).click(); 
  await page.getByLabel("Data source name").fill("Billing "+run.slice(-3));
  await page.getByLabel("Connection URL").fill(db);
  await shot("2-connect");
  await page.getByRole("button", { name: "Connect database" }).click();
  await page.getByRole("textbox", { name: "Ask a question", exact: true }).waitFor({ timeout: 30000 });
  await shot("3-connected");
  await page.getByRole("textbox", { name: "Ask a question", exact: true }).fill("Monthly total amount");
  await page.getByRole("button", { name: "Send question" }).click();
  await page.locator(".turn").last().getByRole("table", { name: "Query results" }).waitFor({ timeout: 60000 });
  await shot("4-answer");
  await page.getByRole("navigation").getByRole("button", { name: "Data & team" }).click();
  await page.getByRole("tab", { name: /^Team/ }).click();
  await page.getByLabel("Invite email").fill(`lee${run}@northwind.example`);
  await page.getByRole("button", { name: "Invite", exact: true }).click();
  await page.getByRole("table", { name: "Members" }).getByText(`lee${run}@northwind.example`).waitFor();
  await shot("5-team");
  await page.getByRole("navigation").getByRole("button", { name: "Overview" }).click();
  await page.getByRole("region", { name: "Get started" }).or(page.getByLabel("Get started")).first().waitFor();
  await shot("6-checklist");
  // the invited teammate signs up and lands in the shared workspace
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByRole("button", { name: "Create an account" }).click();
  await page.getByLabel("Work email").fill(`lee${run}@northwind.example`);
  await page.getByLabel("Password").fill("another passphrase");
  await page.getByRole("button", { name: "Create account" }).click();
  await page.getByRole("heading", { name: "Workspace overview" }).waitFor({ timeout: 30000 });
  const options = await page.getByLabel("Workspace").locator("option").allTextContents();
  if (!options.some(o => /billing/i.test(o))) throw new Error("teammate lacks Billing: " + options);
  console.log("journey ok", options.join(" | "));
  await b.close();
})().catch(async e => { console.error(e.message.split("\n")[0]); process.exit(1); });
