const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const { resolve } = require("node:path");
const { chromium } = require(resolve(process.env.SYNAPSEIQ_PLAYWRIGHT_MODULE ||
  "ui/.state/browser/node_modules/playwright"));
const url = process.env.SYNAPSEIQ_CHAT_URL || "http://127.0.0.1:8002";
const password = process.env.SYNAPSEIQ_FIXTURE_UI_PASSWORD || "local-demo";

async function main() {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    await page.goto(url + "/chat/");
    await page.getByLabel("Email address").fill("reviewer");
    await page.getByLabel("Password", { exact: true }).fill(password);
    await page.getByRole("button", { name: "Sign In" }).click();
    const input = page.locator("#chat-input");
    await input.waitFor();
    await page.getByText(/Conversation recovery code/).first().waitFor();
    async function ask(message) {
      await input.fill(message);
      await input.press("Enter");
    }

    await ask("How many orders are there?");
    await page.getByRole("columnheader", { name: "order_count" }).waitFor();
    await page.getByRole("button", { name: "Helpful" }).last().click();
    await page.getByText("Feedback recorded.", { exact: true }).waitFor();
    await page.locator(".more-actions:not([open]) summary").last().click().catch(()=>{});
    await page.getByRole("button", { name: "Power BI project" }).last().click();
    await page.getByText("Open the project in Power BI Desktop and select Refresh.", { exact: true }).waitFor();

    await ask("Check drift for curated.order_facts");
    await page.getByText(/Estimated duration:.*seconds/).last().waitFor();
    await page.getByRole("button", { name: "Decline", exact: true }).last().click();
    await page.getByText("The action was declined.", { exact: true }).waitFor();

    if (process.env.SYNAPSEIQ_BROWSER_ADMIN === "1") {
      const headers = { Authorization: "Bearer dev-analyst" };
      const base = url + "/v1/chat/retail";
      for (const wording of ["Net income after refunds by region", "Regional net revenue after refunds"]) {
        const thread = randomUUID();
        const seeded = await page.request.post(base + "/ask", { headers, data: {
          thread_id: thread, request_id: randomUUID(), question: wording, curator_opt_in: true
        }});
        assert.ok(seeded.ok());
        const { question_id } = await seeded.json();
        const feedback = await page.request.post(base + "/feedback", { headers, data: {
          thread_id: thread, question_id, rating: -1, correction: "Use the net amount after refunds."
        }});
        assert.ok(feedback.ok());
      }
    }

    await ask("/admin retail");
    await page.getByText("Curator · retail", { exact: true }).waitFor();
    if (process.env.SYNAPSEIQ_BROWSER_ADMIN === "1") {
      await page.getByRole("button", { name: "Run Curator", exact: true }).last().click();
      await page.getByRole("button", { name: "Approve proposal", exact: true }).first().click();
      await page.getByText("Evaluation history", { exact: true }).last().waitFor({ timeout: 90000 });
      await page.getByText(/Candidate · [0-9]/).last().waitFor({ timeout: 90000 });
    }
    assert.deepEqual(errors, []);
    const reviewed = process.env.SYNAPSEIQ_BROWSER_ADMIN === "1" ? "Curator approval and evaluation" : "Curator panel";
    console.log("Browser passed: sign-in, governed table, feedback, PBIP action, drift decline, " + reviewed + ".");
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
